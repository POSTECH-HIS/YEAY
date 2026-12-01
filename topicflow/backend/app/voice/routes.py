"""Live Voice HTTP/WebSocket routes.

Access model: same as the rest of this branch's API — the server binds to loopback and is reached through an
SSH tunnel; there is no login. Because browsers do not apply CORS to WebSockets, the handshake additionally
requires a same-origin (or configured CORS origin) Origin header, so a random web page open in the same
browser cannot drive the endpoint. No credentials or audio ever appear in the URL or logs.

Roles: the operator's access token, or a phone's session-bound device token (chat/devices.py). A phone that joined
before roles existed (no session) is refused. Revoking a phone on the dashboard closes its open socket at once.
"""

import asyncio
import hmac
import json
import logging
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, WebSocket
from pydantic import ValidationError
from starlette.websockets import WebSocketDisconnect, WebSocketState

from ..chat.devices import OPERATOR, DeviceRegistry
from ..config import Settings
from .protocol import MAX_TEXT_MESSAGE_CHARS, PROTOCOL_VERSION, SessionConfig, SessionStart, SessionStop, utc_now_iso
from .service import LiveVoiceService, TooManySessions

log = logging.getLogger("topicflow.voice")

START_TIMEOUT_S = 10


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


def add_voice_routes(app: FastAPI, voice: LiveVoiceService, settings: Settings, devices: DeviceRegistry | None = None) -> None:
    sockets: dict[str, set[WebSocket]] = {}  # device id -> its open voice sockets (closed when the device is revoked)

    def close_device_sockets(device_id: str) -> None:
        for ws in list(sockets.pop(device_id, ())):
            asyncio.get_running_loop().create_task(_close_revoked(ws))

    async def _close_revoked(ws: WebSocket) -> None:
        if ws.application_state == WebSocketState.CONNECTED:
            try:
                await _reject(ws, "revoked", "이 휴대폰의 연결이 해제되었어요. QR 코드를 다시 스캔해 주세요.", 1008)
            except (RuntimeError, WebSocketDisconnect):
                pass

    if devices is not None:
        devices.on_revoke.append(close_device_sockets)

    @app.get("/api/voice/status")
    async def voice_status() -> dict:
        return voice.status()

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
        device_id = None
        if settings.access_token and not hmac.compare_digest((start.token or "").encode(), settings.access_token.encode()):
            # not the operator: a phone's device token, bound to a session (it can attach the stream only to that one)
            p = devices.verify(start.token or "") if devices is not None else None
            if p is None or (p.role != OPERATOR and p.session_id is None):
                log.warning("voice websocket rejected: missing or wrong token")
                await _reject(ws, "unauthorized", "접근 권한이 없어요. QR 코드를 다시 스캔해 주세요.", 1008)
                return
            device_id = p.device_id
        try:
            session = voice.open_session(start, ws.send_json)
        except TooManySessions:
            await _reject(ws, "too_many_sessions", "동시에 열 수 있는 음성 세션 수를 넘었어요.", 1013)
            return
        log.info("voice session opened (%d active)", len(voice.sessions))
        if device_id is not None:
            sockets.setdefault(device_id, set()).add(ws)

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
            if device_id is not None:
                sockets.get(device_id, set()).discard(ws)
            if session.stop_reason is None:  # handler cancelled: still release and commit
                voice.cleanup(session, "cancelled")
            voice.close_session(session)
            log.info("voice session closed: %s (%d active)", session.stop_reason, len(voice.sessions))
            if ws.application_state == WebSocketState.CONNECTED:
                try:
                    await ws.close(code=1000)
                except (RuntimeError, WebSocketDisconnect):  # client already closed its side after session.stopped
                    pass
