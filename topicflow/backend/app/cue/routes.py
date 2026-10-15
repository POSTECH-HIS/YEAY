"""Cue Engine HTTP API: status, text-simulator sessions, and controls for any cue session (voice or text).

Voice sessions get their cue session automatically (one per Live Voice WebSocket) and are controlled over that
socket; these routes also accept a voice session id for inspection. Same access policy as the voice API:
loopback + SSH tunnel; state-changing requests must come from an allowed Origin.
"""

import json
import secrets
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi import Path as PathParam
from pydantic import BaseModel, ConfigDict, Field

from ..config import Settings
from ..conversation_service import normalize_text
from ..voice.protocol import UtteranceEvent
from ..voice.routes import origin_allowed
from .engine import CueEngine
from .schemas import CueConfig, CueConfigUpdate

SCENARIO_DIR = Path(__file__).parent / "scenarios"
IDS = {"pattern": r"^[A-Za-z0-9_-]{1,64}$"}


class SimSessionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    config: CueConfigUpdate | None = None


class SimUtterance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    speaker: Literal["A", "B", "unknown"]
    text: str = Field(min_length=1, max_length=2000)
    language: str | None = Field(default=None, max_length=8)
    wait: bool = True  # return after this utterance's evaluation (deterministic stepping)


class TriggerBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    force: bool = False
    wait: bool = True


def load_scenarios() -> list[dict]:
    out = []
    for path in sorted(SCENARIO_DIR.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        out.append({"id": path.stem, **data})
    return out


def add_cue_routes(app: FastAPI, engine: CueEngine | None, settings: Settings, llm_info: dict) -> None:
    def require_engine() -> CueEngine:
        if engine is None:
            raise HTTPException(status_code=409, detail="cue engine disabled (CUE_ENABLED)")
        return engine

    def session_or_404(sid: str):
        session = require_engine().get(sid)
        if session is None:
            raise HTTPException(status_code=404, detail="cue session not found")
        return session

    def check_origin(request: Request) -> None:
        if not origin_allowed(request, settings):
            raise HTTPException(status_code=403, detail="origin not allowed")

    @app.get("/api/cue/status")
    async def cue_status() -> dict:
        if engine is None:
            return {"available": False, "reason": "disabled"}
        health = await llm_info["health"]() if llm_info.get("health") else "unknown"
        t = engine.timing
        return {
            "available": engine.llm is not None, "llm": health, "model": llm_info.get("model"), "endpoint": llm_info.get("endpoint"),
            "timeout_s": llm_info.get("timeout_s"), "keep_alive": llm_info.get("keep_alive"), "warmup": llm_info.get("warmup"),
            "context_utterances": engine.window, "min_utterances": t.min_utterances,
            "cooldown_s": t.cooldown_s, "display_s": t.display_s, "duplicate_window_s": t.duplicate_window_s,
            "categories": list(t.categories), "allow_force": t.allow_force,
            "active_sessions": {"voice": sum(s.source == "voice" for s in engine.sessions.values()), "text": sum(s.source == "text" for s in engine.sessions.values())},
        }

    @app.get("/api/cue/scenarios")
    async def cue_scenarios() -> list[dict]:
        return load_scenarios()

    @app.post("/api/cue/sessions", status_code=201)
    async def create_sim_session(request: Request, body: SimSessionCreate) -> dict:
        check_origin(request)
        eng = require_engine()
        session = eng.open("sim_" + secrets.token_urlsafe(9), "text", None, CueConfig().model_copy(update=(body.config.model_dump(exclude_none=True) if body.config else {})))
        return session.snapshot()

    @app.get("/api/cue/sessions/{sid}")
    async def get_session(sid: str = PathParam(**IDS), since: int = 0) -> dict:
        session = session_or_404(sid)
        snap = session.snapshot()
        snap["events"] = [e for e in session.events if e["cue_seq"] > since]
        return snap

    @app.delete("/api/cue/sessions/{sid}", status_code=204)
    async def delete_session(request: Request, sid: str = PathParam(**IDS)) -> None:
        check_origin(request)
        session = session_or_404(sid)
        if session.source != "text":
            raise HTTPException(status_code=409, detail="voice cue sessions end with their WebSocket")
        require_engine().close(sid)

    @app.post("/api/cue/sessions/{sid}/utterances")
    async def add_utterance(request: Request, body: SimUtterance, sid: str = PathParam(**IDS)) -> dict:
        """Text simulator input: the same UtteranceEvent schema and the same engine path as live voice."""
        check_origin(request)
        session = session_or_404(sid)
        if session.source != "text":
            raise HTTPException(status_code=409, detail="voice sessions receive utterances from the microphone")
        text = normalize_text(body.text)
        if not text or len(text) > settings.max_turn_chars:
            raise HTTPException(status_code=422, detail="text_empty_or_too_long")
        ev = UtteranceEvent(session_id=sid, utterance_id=f"t{session.state.seq + 1}", text=text, language=body.language, source="text",
                            speaker=body.speaker, speaker_status=None if body.speaker == "unknown" else "confirmed")
        req = require_engine().ingest(ev)
        decision = await session.wait(req, settings.cue_timeout_s * 2 + 5) if (req is not None and body.wait) else None
        return {"utterance": session.state.utterance_view()[-1], "decision": None if decision is None else decision.model_dump(),
                "current_cue": None if session.current is None else session.current.model_dump(), "context_version": session.state.version}

    @app.post("/api/cue/sessions/{sid}/config")
    async def configure(request: Request, body: CueConfigUpdate, sid: str = PathParam(**IDS)) -> dict:
        check_origin(request)
        return session_or_404(sid).configure(body).model_dump()

    @app.post("/api/cue/sessions/{sid}/trigger")
    async def trigger(request: Request, body: TriggerBody, sid: str = PathParam(**IDS)) -> dict:
        """Manual Trigger: runs the normal pipeline now (may still decide that no cue is needed).
        force=true is the development-only Force Generate (skips the decision; needs TOPICFLOW_DEBUG)."""
        check_origin(request)
        session = session_or_404(sid)
        if body.force and not require_engine().timing.allow_force:
            raise HTTPException(status_code=403, detail="force generate is development-only (TOPICFLOW_DEBUG=true)")
        req = session.request("force" if body.force else "manual")
        decision = await session.wait(req, settings.cue_timeout_s * 2 + 5) if body.wait else None
        return {"decision": None if decision is None else decision.model_dump(), "current_cue": None if session.current is None else session.current.model_dump()}

    @app.post("/api/cue/sessions/{sid}/dismiss")
    async def dismiss(request: Request, sid: str = PathParam(**IDS)) -> dict:
        check_origin(request)
        return {"dismissed": session_or_404(sid).dismiss()}

    @app.post("/api/cue/sessions/{sid}/reset")
    async def reset(request: Request, sid: str = PathParam(**IDS)) -> dict:
        check_origin(request)
        session = session_or_404(sid)
        session.reset()
        return session.snapshot()
