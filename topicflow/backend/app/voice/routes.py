"""Live Voice HTTP/WebSocket routes.

Access model: same as the rest of this branch's API — the server binds to loopback and is reached through an
SSH tunnel; there is no login. Because browsers do not apply CORS to WebSockets, the handshake additionally
requires a same-origin (or configured CORS origin) Origin header, so a random web page open in the same
browser cannot drive the endpoint. No credentials or audio ever appear in the URL or logs.
"""

import asyncio
import hmac
import json
import logging
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi import Path as PathParam
from pydantic import BaseModel, ConfigDict, ValidationError
from starlette.websockets import WebSocketDisconnect, WebSocketState

from ..config import Settings
from ..cue.schemas import CueConfigUpdate
from .protocol import MAX_TEXT_MESSAGE_CHARS, PROTOCOL_VERSION, SessionConfig, SessionStart, SessionStop, utc_now_iso
from .protocol import SpeakerRevisionEvent
from .service import LiveVoiceService, TooManySessions
from .store import UtteranceNotFound

log = logging.getLogger("topicflow.voice")

START_TIMEOUT_S = 10


class SpeakerCorrection(BaseModel):
    """Researcher's label for one committed utterance; null removes the correction."""

    model_config = ConfigDict(extra="forbid")

    speaker: Literal["A", "B", "unknown"] | None


def origin_allowed(ws: WebSocket | Request, settings: Settings) -> bool:
    origin = ws.headers.get("origin")
    if origin is None:  # non-browser client (tests, diagnostics); the server is loopback-only
        return True
    if origin in settings.cors_origins:
        return True
    host = ws.headers.get("host", "")
    return urlsplit(origin).netloc == host and urlsplit(origin).scheme in ("http", "https")


async def _reject(ws: WebSocket, code: str, message: str, close_code: int) -> None:
    await ws.send_json({"type": "session.error", "protocol": PROTOCOL_VERSION, "session_id": None, "server_time": utc_now_iso(), "code": code, "message": message, "fatal": True})
    await ws.close(code=close_code)


async def handle_cue_message(session, kind: str, msg: dict) -> None:
    """cue.config / cue.trigger / cue.force / cue.dismiss / cue.reset for this connection's cue session."""
    cue = session.cue
    if cue is None:
        await session.error("cue_unavailable", "대화 단서 엔진이 꺼져 있어요.", fatal=False)
        return
    if kind == "cue.config":
        cue.configure(CueConfigUpdate.model_validate({k: v for k, v in msg.items() if k != "type"}))
    elif kind == "cue.trigger":
        cue.request("manual")
    elif kind == "cue.force":
        if not cue.timing.allow_force:
            await session.error("cue_force_disabled", "Force Generate는 개발 모드(TOPICFLOW_DEBUG)에서만 쓸 수 있어요.", fatal=False)
            return
        cue.request("force")
    elif kind == "cue.dismiss":
        cue.dismiss()
    elif kind == "cue.reset":
        cue.reset()
    else:
        raise ValueError


def add_voice_routes(app: FastAPI, voice: LiveVoiceService, settings: Settings) -> None:
    @app.get("/api/voice/status")
    async def voice_status() -> dict:
        return voice.status()

    ids = {"pattern": r"^[A-Za-z0-9_-]{1,64}$"}

    def store_or_409():
        if voice.store is None:
            raise HTTPException(status_code=409, detail="transcript storage is off (VOICE_STORE_TRANSCRIPTS)")
        return voice.store

    @app.get("/api/voice/sessions/{session_id}/utterances")
    async def voice_utterances(session_id: str = PathParam(**ids)) -> dict:
        """Research export: committed utterances with predicted / revised / corrected speaker, and all revisions."""
        store = store_or_409()
        utterances = await asyncio.to_thread(store.utterances, session_id)
        revisions = await asyncio.to_thread(store.revisions, session_id)
        return {"session_id": session_id, "utterances": utterances, "revisions": revisions}

    @app.post("/api/voice/sessions/{session_id}/utterances/{utterance_id}/speaker")
    async def correct_speaker(request: Request, body: SpeakerCorrection, session_id: str = PathParam(**ids), utterance_id: str = PathParam(**ids)) -> dict:
        """Manual speaker correction (research debugging). Stored next to the model's prediction; it does not
        change the live session's speaker identities."""
        if not origin_allowed(request, settings):
            raise HTTPException(status_code=403, detail="origin not allowed")
        store = store_or_409()
        try:
            before = await asyncio.to_thread(store.utterance, session_id, utterance_id)
            row = await asyncio.to_thread(store.correct_speaker, session_id, utterance_id, utc_now_iso(), body.speaker)
        except UtteranceNotFound:
            raise HTTPException(status_code=404, detail="utterance not found") from None
        voice.bus.publish_revision(SpeakerRevisionEvent(
            session_id=session_id, utterance_id=utterance_id, kind="manual",
            previous_speaker=before.get("corrected_speaker") or before.get("speaker_current"), previous_status=None,
            speaker=body.speaker, status="corrected" if body.speaker else None,
        ))
        return {k: row.get(k) for k in ("session_id", "utterance_id", "speaker_id", "speaker_status", "speaker_current", "speaker_current_status", "corrected_speaker", "corrected_at")}

    @app.websocket("/api/voice/ws")
    async def voice_ws(ws: WebSocket) -> None:
        if not origin_allowed(ws, settings):
            log.warning("voice websocket rejected: origin not allowed")
            await ws.close(code=1008)
            return
        await ws.accept()
        if not voice.available:
            await _reject(ws, "voice_unavailable", "서버에서 음성 인식을 사용할 수 없어요.", 1011)
            return

        # 1) handshake: the first message must be session.start
        try:
            first = await asyncio.wait_for(ws.receive(), START_TIMEOUT_S)
            text = first.get("text")
            if text is None or len(text) > MAX_TEXT_MESSAGE_CHARS:
                raise ValueError
            start = SessionStart.model_validate_json(text)
        except (TimeoutError, ValueError, ValidationError):
            await _reject(ws, "invalid_handshake", "session.start 메시지(protocol 1)가 필요해요.", 1008)
            return
        except WebSocketDisconnect:
            return
        passes = getattr(ws.app.state, "phone_passes", None)  # a phone's join-code pass also opens the microphone (D36)
        if settings.access_token and not (hmac.compare_digest((start.token or "").encode(), settings.access_token.encode())
                                          or (passes is not None and passes.get(start.token or "") is not None)):
            log.warning("voice websocket rejected: missing or wrong access token")
            await _reject(ws, "unauthorized", "접근 토큰이 필요해요.", 1008)
            return
        try:
            session = voice.open_session(start, ws.send_json)
        except TooManySessions:
            await _reject(ws, "too_many_sessions", "동시에 열 수 있는 음성 세션 수를 넘었어요.", 1013)
            return
        log.info("voice session opened (%d active)", len(voice.sessions))

        # 2) stream
        try:
            await session.open()
            while True:
                message = await ws.receive()
                if message["type"] == "websocket.disconnect":
                    raise WebSocketDisconnect(message.get("code", 1000))
                if message.get("bytes") is not None:
                    error = session.enqueue_frame(message["bytes"])
                    if error is not None and session.invalid_frames <= 3:  # report, don't flood
                        await session.error(error, "잘못된 오디오 프레임을 버렸어요.", fatal=False)
                    continue
                text = message.get("text") or ""
                try:
                    if len(text) > MAX_TEXT_MESSAGE_CHARS:
                        raise ValueError
                    kind = json.loads(text).get("type")
                    if kind == "session.stop":
                        SessionStop.model_validate_json(text)
                        await session.stop("client_stop")
                        break
                    if kind is not None and kind.startswith("cue."):
                        await handle_cue_message(session, kind, json.loads(text))
                        continue
                    if kind == "session.config":
                        cfg = SessionConfig.model_validate_json(text)
                        applied = session.configure(cfg.language, cfg.vad)
                        await session.send("session.configured", **applied)
                        continue
                    raise ValueError
                except (ValueError, ValidationError, AttributeError):
                    await session.error("invalid_message", "알 수 없는 제어 메시지예요.", fatal=False)
        except WebSocketDisconnect:
            await voice.cleanup(session, "disconnect")
        except Exception as exc:  # keep the server alive; never log message contents
            log.error("voice session failed: %s", type(exc).__name__)
            await voice.cleanup(session, "server_error")
        finally:
            if session.stop_reason is None:  # handler cancelled: still release and commit
                voice.cleanup(session, "cancelled")
            voice.close_session(session)
            log.info("voice session closed: %s (%d active)", session.stop_reason, len(voice.sessions))
            if ws.application_state == WebSocketState.CONNECTED:
                try:
                    await ws.close(code=1000)
                except (RuntimeError, WebSocketDisconnect):  # client already closed its side after session.stopped
                    pass
