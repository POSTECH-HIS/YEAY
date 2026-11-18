"""/api/shared: the conversation session shared by the devices (the participants' phone + the operator dashboard),
with participants A/B each bound to their own interest data; /api/mobile + /api/devices: phones joining a session with
a QR code (chat/devices.py) and the dashboard managing them.

* Sessions are durable (chat/db.py). There is one *active* session for all devices; only an explicit
  `POST /api/shared` ("새 세션") creates one (the previous active session is ended and kept as history).
  Reloads, reconnects and restarts restore the same session; ended sessions are read-only history.
* `viewer`: `phone` (the shared phone in front of both people: private, non-shareable imported interests of either
  person are not named; DEMO data is always shown) or `operator` (the dashboard: everything).
* State changes are pushed over a streaming response (text/event-stream, read with fetch so the bearer token works);
  every snapshot carries the session's `version` (monotonic, also across restarts) so a client never goes back.
* Model reasons, scores and links are returned only in debug mode (TOPICFLOW_DEBUG), and only to the operator view.
* Roles: app/access.py limits a phone (mobile principal) to its own session's conversation routes and the phone view;
  the routes here are written for the operator and rely on that check.
"""

import asyncio
import json
from typing import Literal

from fastapi import Body, FastAPI, Path, Query, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from ..config import Settings
from ..topics import flow
from ..usermodel.demo import demo_personas
from ..usermodel.service import UserModelService
from .devices import OPERATOR_PRINCIPAL, DeviceRegistry, JoinError, Principal
from .participants import AVAILABILITY_NOTES, Participant, PairSource, SlotSource, slot_kind, split_id
from .schemas import ErrorOut, RecommendationInfo, SessionOut, Suggestion, TurnCreate
from .service import ConversationService, InvalidTurn, TurnLimitReached
from .session_store import Session, SessionEnded, SessionNotFound

SESSION_ID = Path(pattern=r"^[A-Za-z0-9_-]{8,64}$")


DEBUG_SUGGESTION_FIELDS = {"reason": None, "interest": None, "connection_type": None, "context_turns": [],
                           "score": None, "factors": None, "engagement": None}


def _public_suggestions(suggestions: list[Suggestion], debug: bool) -> list[Suggestion]:
    """User view: topic, type, source, explanation (+ ids). Model reasons, scores and links are debug only."""
    if debug:
        return list(suggestions)
    return [s.model_copy(update=DEBUG_SUGGESTION_FIELDS) for s in suggestions]


def _public_info(info: RecommendationInfo | None, debug: bool) -> RecommendationInfo | None:
    if info is None or debug:
        return info
    hidden = {"request_id": None, "model": None, "latency_ms": None, "context_turn_count": None, "used_interests": None}
    return info.model_copy(update=hidden)


def to_session_out(session: Session, debug: bool) -> SessionOut:
    return SessionOut(
        session_id=session.id,
        created_at=session.created_at,
        updated_at=session.updated_at,
        turns=list(session.turns),
        current_topic=session.current_topic,
        suggestions=_public_suggestions(session.suggestions, debug),
        recommendation=_public_info(session.recommendation, debug),
        condition=session.condition,
        context=_public_context(session.context),
        flow=flow.assess(session.turns).as_dict(),
        traces=list(session.traces) if debug else None,
    )


def _public_context(ctx) -> dict | None:
    """Current / recent topics and the transition are shown to users; the rest only in the debug view."""
    if ctx is None:
        return None
    return ctx.model_dump()


Viewer = Literal["phone", "operator"]
STREAM_KEEPALIVE_S = 15.0
STREAM_MAX_S = 600.0  # a stream ends after this; the client reconnects with ?since=<version>
MAX_STREAMS = 16
MAX_EVIDENCE = 8
MAP_INTERESTS = 8  # per participant, besides the ones the suggestion used


class BindIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["none", "profile", "imported", "demo"]  # "imported" = older name of "profile" (a profile slot)
    ref: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class VoiceAttachIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    voice_session_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class EnrollIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    participant: Literal["A", "B"]


class PersonalizationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    on: bool


class ExplainIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    suggestion_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{10}$")  # None = stop explaining


class JoinIn(BaseModel):
    """A QR join token (from the URL fragment) or the 6-digit fallback code — exactly one."""
    model_config = ConfigDict(extra="forbid")

    token: str | None = Field(default=None, min_length=20, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    code: str | None = Field(default=None, pattern=r"^[0-9]{6}$")
    label: str = Field(default="휴대폰", max_length=40)


JOIN_ERRORS = {"invalid": 404, "expired": 410, "used": 409, "session_ended": 409}


def principal(request: Request) -> Principal:
    return getattr(request.state, "principal", None) or OPERATOR_PRINCIPAL


def _interest(session: Session, participant: str | None, raw_id: str):
    p = (session.participants or {}).get(participant or "")
    model = p.source.model() if p is not None and p.source is not None else None
    return p, next((i for i in (model.interests if model else []) if i.interest_id == raw_id), None)


def _hidden(session: Session, viewer: str, participant: str | None, raw_id: str) -> bool:
    """The shared phone does not name a person's private (non-shareable) real interests; DEMO data is always shown."""
    if viewer == "operator" or participant is None:
        return False
    p, it = _interest(session, participant, raw_id)
    if p is None or p.kind == "demo":
        return False
    return (it.visibility if it else None) != "shareable"


def _interests(session: Session, viewer: str, speaker: str) -> list[dict]:
    """Interests of one participant for the screens (no titles): the validated model — rejected ones are left out
    (they are never used), the person's answers are included."""
    p = (session.participants or {}).get(speaker)
    model = p.source.model() if p is not None and p.source is not None else None
    out = []
    for i in sorted(model.interests if model else [], key=lambda i: -i.confidence):
        if i.status != "active" or i.validation == "rejected" or _hidden(session, viewer, speaker, i.interest_id):
            continue
        out.append({"id": f"{speaker}:{i.interest_id}", "name": i.canonical_name, "categories": i.categories,
                    "confidence": i.confidence, "evidence_count": i.evidence_count, "engagement": i.engagement_type,
                    "related_topics": i.related_topics[:4], "confirmed": i.user_confirmed, "validation": i.validation,
                    "visibility": i.visibility})
    return out


def _redact(session: Session, viewer: str, s: Suggestion) -> Suggestion:
    prov = s.provenance
    interest = (prov or {}).get("verified", {}).get("interest")
    if not interest or not _hidden(session, viewer, interest.get("participant"), interest.get("interest_id") or ""):
        return s
    redacted = {**interest, "name": None, "interest_id": None, "evidence_sources": {}, "engagement": None,
                "partner_link": None, "redacted": True}
    prov = {**prov, "verified": {**prov["verified"], "interest": redacted},  # type: ignore[dict-item]
            "model_generated": {**prov["model_generated"], "cited_interest": None}}  # type: ignore[index]
    return s.model_copy(update={"provenance": prov, "interest": None, "related_interest_ids": [],
                                "explanation": f"{interest.get('participant')}님의 관심사와 지금 대화의 연결 (공개하지 않은 관심사)"})


def live_status(session: Session, recording: bool) -> str:
    """created -> ready -> recording <-> paused -> ended -> archived. Only ended / archived are stored; the rest is
    derived from facts, so "recording" is never shown after the microphone stream is gone (reload, restart)."""
    if session.status in ("ended", "archived"):
        return session.status
    if recording:
        return "recording"
    if session.turns:
        return "paused"
    if any(p.kind != "none" for p in (session.participants or {}).values()):
        return "ready"
    return "created"


def shared_out(session: Session, debug: bool, viewer: str, voice: dict | None = None, recording: bool = False,
               active: bool = False, mobile: list[dict] | None = None) -> SessionOut:
    out = to_session_out(session, debug and viewer == "operator")
    pair = PairSource(session.participants) if session.participants is not None else None
    connections = []
    for c in (pair.connections() if pair else []):
        hide_a = _hidden(session, viewer, "A", split_id(c["a"])[1])
        hide_b = _hidden(session, viewer, "B", split_id(c["b"])[1])
        connections.append({**c, "a_name": None if hide_a else c["a_name"], "b_name": None if hide_b else c["b_name"],
                            "a": None if hide_a else c["a"], "b": None if hide_b else c["b"]})
    return out.model_copy(update={
        "suggestions": [_redact(session, viewer, s) for s in out.suggestions],
        "participants": {s: {**p.public(), "interests": _interests(session, viewer, s)} for s, p in (session.participants or {}).items()},
        "pair": connections, "version": session.version, "voice": voice, "status": session.status,
        "live_status": live_status(session, recording), "ended_at": session.ended_at, "explain_focus": session.explain_focus,
        "active": active, "generating": session.round_running,
        "mobile": mobile if viewer == "operator" else None,  # connected phones: dashboard only
    })


def add_error_handlers(app: FastAPI) -> None:
    """Domain errors -> short machine-readable details (never internals or user input)."""
    @app.exception_handler(SessionNotFound)
    async def _not_found(_: Request, __: SessionNotFound):
        return JSONResponse({"detail": "session_not_found"}, status_code=404)

    @app.exception_handler(SessionEnded)
    async def _ended(_: Request, __: SessionEnded):
        return JSONResponse({"detail": "session_ended"}, status_code=409)

    @app.exception_handler(TurnLimitReached)
    async def _too_many_turns(_: Request, __: TurnLimitReached):
        return JSONResponse({"detail": "turn_limit_reached"}, status_code=409)

    @app.exception_handler(InvalidTurn)
    async def _invalid_turn(_: Request, exc: InvalidTurn):
        return JSONResponse({"detail": exc.reason}, status_code=422)


def add_shared_routes(app: FastAPI, service: ConversationService, usermodel: UserModelService, settings: Settings,
                      bridge=None, voice=None, devices: DeviceRegistry | None = None) -> None:
    """bridge: chat/voice_bridge.VoiceBridge (None when Live Voice is off); voice: LiveVoiceService;
    devices: chat/devices.DeviceRegistry."""
    store = service.store
    add_error_handlers(app)
    streams = {"open": 0}
    errors = {404: {"model": ErrorOut}, 409: {"model": ErrorOut}, 422: {"model": ErrorOut}}

    def recording(session_id: str) -> bool:
        return bridge is not None and voice is not None and bridge.recording(session_id, voice.sessions)

    def sout(session: Session, viewer: str) -> SessionOut:
        mobile = devices.for_session(session.id) if devices is not None and viewer == "operator" else None
        return shared_out(session, settings.debug, viewer, bridge.state(session.id) if bridge is not None else None,
                          recording(session.id), store.active_id() == session.id, mobile)

    def device_changed(session_id: str | None, _device_id: str) -> None:
        """A phone joined, left, was revoked, came online or went offline: every screen of that session updates now
        (the dashboard's connection state; a revoked phone's stream ends)."""
        if session_id is None:
            return
        try:
            store.get(session_id).touch()
        except SessionNotFound:
            pass

    if devices is not None:
        devices.on_change.append(device_changed)

    def stop_voice(session_id: str) -> None:
        """Ending a session stops listening for it: its voice link is dropped (the phone stops its microphone when it
        sees the session ended)."""
        if bridge is not None:
            bridge.detach_shared(session_id)

    def profiles() -> list[dict]:
        if not usermodel.enabled:
            return []
        out = []
        for slot in usermodel.library.slots():
            model = usermodel.model(slot["id"])
            kind, via = slot_kind(usermodel, slot["id"])
            validated = sum(1 for i in (model.interests if model else []) if i.validation)
            out.append({"id": slot["id"], "name": slot["name"], "kind": kind, "collected_via": via, "has_model": model is not None,
                        # which inference built it: "profiler-v1", or None = the retired pipeline (shown as 예전 방식)
                        "engine": model.build.engine if model else None, "legacy": model is not None and model.build.engine is None,
                        "building": usermodel.job.status == "running" and usermodel.job.slot == slot["id"],
                        "interest_count": len(model.interests) if model else 0, "validated_count": validated,
                        "revision": model.revision if model else None})
        return out

    # ---- options, history, active session ----

    @app.get("/api/shared/options")
    async def options() -> dict:
        demo = demo_personas()
        return {
            "kinds": {k: {"available": k in ("demo", "none") or (usermodel.enabled and any(p["kind"] == k for p in profiles())),
                          "note": n} for k, n in AVAILABILITY_NOTES.items()},
            "imported_disabled_reason": None if usermodel.enabled else "프로필 기능이 꺼져 있어요 (TOPICFLOW_ACCESS_TOKEN 미설정).",
            "profiles": profiles(),
            "demo": [{"key": k, "label": s.label, "description": s.description, "interest_count": len(s.model().interests)}
                     for k, s in demo.items() if k.startswith("demo_")],
        }

    @app.get("/api/shared")
    async def history(include_archived: bool = Query(False), limit: int = Query(50, ge=1, le=200)) -> dict:
        active = store.active_id()
        rows = store.history(limit, include_archived)
        return {"active_session_id": active, "sessions": [
            {**{k: v for k, v in r.items() if k != "participants"}, "participants": json.loads(r["participants"]), "active": r["id"] == active}
            for r in rows]}

    @app.get("/api/shared/active")
    async def active_session() -> dict:
        """The session every device should show. Never creates one: no active session -> null (the screens offer
        "새 세션" / the history)."""
        sid = store.active_id()
        if sid is not None and not store.has(sid):
            store.set_active(None)  # erased meanwhile
            sid = None
        return {"session_id": sid}

    @app.post("/api/shared", response_model=SessionOut, status_code=201)
    async def create() -> SessionOut:
        """The explicit "새 세션": ends (keeps) the previous active session, stops its microphone link, creates and
        activates a new one."""
        previous = store.active_id()
        if previous is not None:
            stop_voice(previous)
        session = service.new_session()
        return sout(session, "operator")

    @app.post("/api/shared/{session_id}/resume", response_model=SessionOut, responses=errors)
    async def resume(session_id: str = SESSION_ID) -> SessionOut:
        """Makes an open (not ended) session the active one again ("이어가기")."""
        session = service.open(session_id)
        current = store.active_id()
        if current not in (None, session_id):
            stop_voice(current)
        store.set_active(session_id)
        store.db.event(session_id, "resumed")
        session.touch()
        return sout(session, "operator")

    @app.post("/api/shared/{session_id}/end", response_model=SessionOut, responses=errors)
    async def end(session_id: str = SESSION_ID) -> SessionOut:
        """Ends the session for every device. Transcript and recommendations stay as history."""
        stop_voice(session_id)
        return sout(store.end(session_id, "operator"), "operator")

    @app.post("/api/shared/{session_id}/archive", response_model=SessionOut, responses=errors)
    async def archive(session_id: str = SESSION_ID) -> SessionOut:
        stop_voice(session_id)
        return sout(store.archive(session_id), "operator")

    @app.delete("/api/shared/{session_id}", status_code=204, responses=errors)
    async def erase(session_id: str = SESSION_ID, confirm: Literal["erase"] = Query()) -> Response:
        """Deletes a session and everything recorded for it (explicit, confirmed user action)."""
        stop_voice(session_id)
        phones = [d["id"] for d in devices.for_session(session_id)] if devices is not None else []
        store.erase(session_id)  # also revokes the phones bound to it (chat/db.py)
        if devices is not None:
            devices.forget()
            for device_id in phones:
                for fn in list(devices.on_revoke):
                    fn(device_id)  # close their microphones
        return Response(status_code=204)

    @app.get("/api/shared/{session_id}", response_model=SessionOut, responses=errors)
    async def get(session_id: str = SESSION_ID, viewer: Viewer = Query("operator")) -> SessionOut:
        return sout(store.get(session_id), viewer)

    @app.get("/api/shared/{session_id}/history", responses=errors)
    async def session_history(session_id: str = SESSION_ID, viewer: Viewer = Query("operator")) -> dict:
        """Everything recorded for a session: transcript, every recommendation shown (with its status and the model
        revisions it used) and the lifecycle events."""
        session = store.get(session_id)
        recs = []
        for r in store.recommendations(session_id):
            s = _redact(session, viewer, Suggestion.model_validate_json(r["doc"]))
            recs.append({"id": r["id"], "created_at": r["created_at"], "based_on_turn_count": r["based_on_turn_count"],
                         "status": r["status"], "model_versions": json.loads(r["model_versions"]),
                         "suggestion": _public_suggestions([s], settings.debug and viewer == "operator")[0].model_dump(mode="json")})
        return {"session_id": session_id, "status": session.status, "turns": [t.model_dump(mode="json") for t in session.turns],
                "recommendations": recs, "events": store.events(session_id)}

    # ---- changes (refused with 409 once the session has ended) ----

    @app.put("/api/shared/{session_id}/participants/{speaker}", response_model=SessionOut, responses=errors)
    async def bind(body: BindIn, session_id: str = SESSION_ID, speaker: Literal["A", "B"] = Path(),
                   viewer: Viewer = Query("operator")) -> SessionOut:
        session = service.open(session_id)
        if body.kind == "none":
            p = Participant(speaker=speaker)
        elif body.kind == "demo":
            demo = demo_personas().get(body.ref or "")
            if demo is None or not (body.ref or "").startswith("demo_"):
                return JSONResponse({"detail": "unknown_demo"}, status_code=404)  # type: ignore[return-value]
            p = Participant(speaker=speaker, kind="demo", ref=body.ref, label=demo.label, source=demo)
        else:
            slot = next((x for x in profiles() if x["id"] == body.ref), None)
            if slot is None:
                return JSONResponse({"detail": "unknown_profile" if usermodel.enabled else "profiles_disabled"}, status_code=404)  # type: ignore[return-value]
            p = Participant(speaker=speaker, kind=slot["kind"], ref=slot["id"], label=slot["name"],
                            source=SlotSource(usermodel, slot["id"], slot["name"]))
        session.participants[speaker] = p  # type: ignore[index]
        session.last_link_signature = None
        # cards built on this person's previous data are no longer backed by it: remove them now (a "repeat" round
        # would otherwise keep showing them)
        session.suggestions = [s for s in session.suggestions
                               if ((s.provenance or {}).get("verified", {}).get("interest") or {}).get("participant") != speaker]
        store.db.event(session_id, "participant", f"{speaker}={p.kind}")
        session.touch()
        if session.turns:
            await service.refresh(session_id)  # recommendations follow the new data now, not at the next turn
        return sout(session, viewer)

    @app.post("/api/shared/{session_id}/voice", response_model=SessionOut, responses=errors)
    async def attach_voice(body: VoiceAttachIn, session_id: str = SESSION_ID, viewer: Viewer = Query("operator")) -> SessionOut:
        """Links a running Live Voice session (the phone's microphone) to the session: its committed utterances become
        turns with automatic speaker attribution. No per-turn speaker choice anywhere."""
        session = service.open(session_id)
        live = voice.sessions.get(body.voice_session_id) if voice is not None else None
        if bridge is None or live is None:
            return JSONResponse({"detail": "voice_session_not_found"}, status_code=404)  # type: ignore[return-value]
        bridge.attach(session.id, body.voice_session_id, live.diarizer is not None)
        store.db.event(session_id, "recording", body.voice_session_id[:12])
        return sout(session, viewer)

    @app.post("/api/shared/{session_id}/enroll", response_model=SessionOut, responses=errors)
    async def enroll(body: EnrollIn, session_id: str = SESSION_ID, viewer: Viewer = Query("operator")) -> SessionOut:
        session = service.open(session_id)
        result = bridge.start_enrollment(session.id, body.participant) if bridge is not None else {"error": "voice_not_attached"}
        if "error" in result:
            return JSONResponse({"detail": result["error"]}, status_code=409)  # type: ignore[return-value]
        return sout(session, viewer)

    @app.delete("/api/shared/{session_id}/enroll", response_model=SessionOut, responses=errors)
    async def reset_enroll(session_id: str = SESSION_ID, viewer: Viewer = Query("operator")) -> SessionOut:
        session = service.open(session_id)
        if bridge is not None:
            bridge.reset_enrollment(session.id)
        return sout(session, viewer)

    @app.post("/api/shared/{session_id}/personalization", response_model=SessionOut, responses=errors)
    async def personalization(body: PersonalizationIn, session_id: str = SESSION_ID, viewer: Viewer = Query("operator")) -> SessionOut:
        session = service.open(session_id)
        if not body.on:  # interest-based cards are no longer backed by the inputs: never keep them on screen
            session.suggestions = [s for s in session.suggestions if not (s.provenance or {}).get("verified", {}).get("interest")]
        session = await service.set_condition(session_id, "context_youtube" if body.on else "context_only")
        return sout(session, viewer)

    @app.post("/api/shared/{session_id}/turns", response_model=SessionOut, responses=errors)
    async def add_turn(body: TurnCreate, session_id: str = SESSION_ID, viewer: Viewer = Query("operator")) -> SessionOut:
        """The operator's DEMO script (typed input with the script's speaker); live speech comes from the phone."""
        session = await service.add_turn(session_id, body.speaker, body.text, body.source)
        return sout(session, viewer)

    @app.post("/api/shared/{session_id}/refresh", response_model=SessionOut, responses=errors)
    async def refresh(session_id: str = SESSION_ID, viewer: Viewer = Query("operator")) -> SessionOut:
        return sout(await service.refresh(session_id), viewer)

    @app.post("/api/shared/{session_id}/explain", response_model=SessionOut, responses=errors)
    async def explain(body: ExplainIn = Body(), session_id: str = SESSION_ID, viewer: Viewer = Query("operator")) -> SessionOut:
        """"왜 이 주제?": asks every screen (the dashboard in particular) to explain this suggestion. Works on history too."""
        session = store.get(session_id)
        if body.suggestion_id is not None and _find_suggestion(session, body.suggestion_id) is None:
            return JSONResponse({"detail": "suggestion_not_found"}, status_code=404)  # type: ignore[return-value]
        session.explain_focus = body.suggestion_id
        session.touch()
        return sout(session, viewer)

    # ---- evidence and explanation (current and past suggestions) ----

    def _find_suggestion(session: Session, suggestion_id: str) -> Suggestion | None:
        s = next((x for x in session.suggestions if x.id == suggestion_id), None)
        if s is None:
            row = store.db.recommendation(suggestion_id)
            if row is not None and row["session_id"] == session.id:
                s = Suggestion.model_validate_json(row["doc"])
        return s

    def _records(session: Session, owner: str, raw: str, limit: int = MAX_EVIDENCE) -> tuple[list[dict], object]:
        p, it = _interest(session, owner, raw)
        evidence = p.source.evidence_by_ids(it.evidence_ids[:limit]) if (p is not None and p.source and it) else []
        return [{"source_type": e.source_type, "title": e.title, "channel": e.channel_title,
                 "timestamp": e.timestamp.isoformat() if e.timestamp else None,
                 "collected_via": e.collected_via,
                 "signals": {"tags": e.tags[:5], "topic_categories": e.topic_categories[:3]},
                 # interest-profiler aggregates: what kind of record and how often it was seen (absent on older data)
                 **({"kind": e.kind, "active_days": e.active_days, "plays": e.plays} if e.kind else {})}
                for e in evidence], it

    @app.get("/api/shared/{session_id}/evidence/{suggestion_id}", responses=errors)
    async def evidence(session_id: str = SESSION_ID, suggestion_id: str = Path(pattern=r"^[a-f0-9]{10}$"),
                       viewer: Viewer = Query("operator")) -> dict:
        """Source records behind a suggestion's interest: Source Video → Interest → Recommendation."""
        session = store.get(session_id)
        s = _find_suggestion(session, suggestion_id)
        if s is None:
            return JSONResponse({"detail": "suggestion_not_found"}, status_code=404)  # type: ignore[return-value]
        interest = (s.provenance or {}).get("verified", {}).get("interest")
        if not interest:
            return {"suggestion_id": suggestion_id, "interest": None, "records": [], "note": "대화만으로 만든 추천이에요."}
        owner, raw = interest["participant"], interest["interest_id"]
        if _hidden(session, viewer, owner, raw):
            return {"suggestion_id": suggestion_id, "interest": None, "records": [], "redacted": True,
                    "note": "공개하지 않은 관심사라 이 화면에서는 근거를 보여 줄 수 없어요."}
        records, it = _records(session, owner, raw)
        p = session.participants[owner]  # type: ignore[index]
        return {
            "suggestion_id": suggestion_id, "participant": owner, "data_source": p.kind, "interest": interest["name"],
            "confidence": it.confidence if it else None, "evidence_total": it.evidence_count if it else 0,
            "records": records, "note": AVAILABILITY_NOTES[p.kind],
        }

    @app.get("/api/shared/{session_id}/explanation/{suggestion_id}", responses=errors)
    async def explanation(session_id: str = SESSION_ID, suggestion_id: str = Path(pattern=r"^[a-f0-9]{10}$")) -> dict:
        """The Interest Map for one suggestion, built only from stored data (dashboard): the suggestion, the
        conversation turns it was verified against, the interest it used (owner, the person's answer, data source,
        YouTube records), the partner's connected interest, each person's other long-term interests (context, not
        used), and the interests each person rejected (never used). Edges are verified relations only; claims the
        model made that did not check out are listed separately, never drawn."""
        session = store.get(session_id)
        s = _find_suggestion(session, suggestion_id)
        if s is None:
            return JSONResponse({"detail": "suggestion_not_found"}, status_code=404)  # type: ignore[return-value]
        prov = s.provenance or {}
        verified = prov.get("verified", {})
        used = verified.get("interest")
        row = store.db.recommendation(suggestion_id)
        versions = json.loads(row["model_versions"]) if row else ((session.recommendation.model_versions or {}) if session.recommendation else {})
        people: dict[str, dict] = {}
        for sp, p in (session.participants or {}).items():
            model = p.source.model() if p.source is not None else None
            interests = [i for i in (model.interests if model else []) if i.status == "active"]
            people[sp] = {
                "label": p.label, "kind": p.kind, "revision_now": model.revision if model else None,
                "revision_used": (versions.get(sp) or {}).get("revision"),
                "long_term": [{"id": f"{sp}:{i.interest_id}", "name": i.canonical_name, "confidence": i.confidence,
                               "validation": i.validation, "categories": i.categories, "evidence_count": i.evidence_count}
                              for i in sorted((i for i in interests if i.validation != "rejected"), key=lambda i: -i.confidence)[:MAP_INTERESTS]],
                "rejected": [i.canonical_name for i in interests if i.validation == "rejected"],
            }
        used_node = None
        if used:
            records, it = _records(session, used["participant"], used["interest_id"], 5)
            used_node = {**used, "id": f"{used['participant']}:{used['interest_id']}",
                         "validation_now": it.validation if it else None, "records": records}
        return {
            "suggestion": {"id": s.id, "topic": s.topic, "type": s.type, "explanation": s.explanation,
                           "created_at": row["created_at"] if row else None, "status": row["status"] if row else "shown"},
            "conversation": verified.get("conversation", []),
            "used_interest": used_node,
            "partner_link": (used or {}).get("partner_link"),
            "people": people,
            "model_versions": versions,
            "unverified_claims": prov.get("unverified_claims", []),
            "basis": prov.get("basis"),
        }

    # ---- mobile join (QR code) and connected phones ----

    if devices is not None:
        def session_open(session_id: str) -> bool:
            try:
                return store.get(session_id).status == "active"
            except SessionNotFound:
                return False

        @app.post("/api/shared/{session_id}/join-token", responses=errors)
        async def join_token(session_id: str = SESSION_ID) -> dict:
            """Operator: a QR join token (+ fallback code) for this open session. Does not change the active session or
            create one; a new token cancels the session's previous unused one."""
            if settings.access_token is None:
                return JSONResponse({"detail": "auth_not_configured"}, status_code=409)  # type: ignore[return-value]
            service.open(session_id)  # 404 / 409 for unknown or ended sessions
            token, code, expires_at = devices.issue_join(session_id)
            store.db.event(session_id, "join_token")
            return {"session_id": session_id, "join_token": token, "code": code, "expires_at": expires_at,
                    "expires_in_s": devices.join_ttl_s, "join_path": f"/#join={token}", "base_url": settings.mobile_base_url}

        @app.delete("/api/shared/{session_id}/join-token", status_code=204, responses=errors)
        async def cancel_join_token(session_id: str = SESSION_ID) -> Response:
            """Operator: the QR code on screen stops working (modal closed)."""
            store.get(session_id)
            devices.cancel_joins(session_id)
            return Response(status_code=204)

        @app.post("/api/mobile/join")
        async def mobile_join(body: JoinIn) -> dict:
            """Public: QR join token (or fallback code) -> a device token for that session only (returned once; the
            phone keeps it). Single use, short-lived; wrong attempts are rate-limited. Never creates or switches a
            session."""
            if (body.token is None) == (body.code is None):
                return JSONResponse({"detail": "invalid_request"}, status_code=422)  # type: ignore[return-value]
            if not devices.join_allowed():
                return JSONResponse({"detail": "too_many_attempts"}, status_code=429)  # type: ignore[return-value]
            try:
                p, token = devices.join(token=body.token, code=body.code, label=body.label, session_open=session_open)
            except JoinError as exc:
                return JSONResponse({"detail": f"join_{exc.reason}"}, status_code=JOIN_ERRORS[exc.reason])  # type: ignore[return-value]
            store.db.event(p.session_id or "", "mobile_joined", p.device_id)
            return {"device_id": p.device_id, "device_token": token, "label": p.label, "session_id": p.session_id,
                    "role": p.role, "expires_at": p.expires_at}

        @app.get("/api/mobile/me")
        async def mobile_me(request: Request) -> dict:
            """Who this browser is: the operator, or a phone and the one session it joined (the phone app opens that
            session; it never asks for the active session or the session list)."""
            p = principal(request)
            status = None
            if p.session_id is not None:
                try:
                    status = store.get(p.session_id).status
                except SessionNotFound:
                    status = "gone"
            return {"role": p.role, "device_id": p.device_id, "label": p.label, "session_id": p.session_id,
                    "session_status": status, "expires_at": p.expires_at}

        @app.post("/api/mobile/leave", status_code=204)
        async def mobile_leave(request: Request) -> Response:
            """A phone ends its own connection (it has to scan a QR code again to come back)."""
            p = principal(request)
            if p.device_id is not None:
                devices.revoke(p.device_id)
            return Response(status_code=204)

        @app.get("/api/devices")
        async def list_devices() -> dict:
            return {"devices": devices.listing()}

        @app.delete("/api/devices/{device_id}", status_code=204)
        async def revoke_device(device_id: str = Path(pattern=r"^[a-f0-9]{12}$")) -> Response:
            """Operator: disconnect a phone. Its token stops working at once; its event stream and microphone end."""
            if not devices.revoke(device_id):
                return JSONResponse({"detail": "device_not_found"}, status_code=404)  # type: ignore[return-value]
            return Response(status_code=204)

    # ---- event stream ----

    @app.get("/api/shared/{session_id}/events", responses=errors)
    async def events(request: Request, session_id: str = SESSION_ID, viewer: Viewer = Query("operator"),
                     since: int = Query(-1, ge=-1)):
        """Snapshots whenever the session changes (version > since), keepalives in between. A reconnect passes the
        last version it saw and gets the current state at once if anything changed meanwhile."""
        store.get(session_id)  # 404 before the stream starts
        if streams["open"] >= MAX_STREAMS:
            return JSONResponse({"detail": "too_many_streams"}, status_code=429)

        who = principal(request)

        async def gen():
            streams["open"] += 1
            if devices is not None:
                devices.stream_opened(who)
            last = since
            deadline = asyncio.get_running_loop().time() + STREAM_MAX_S
            try:
                while asyncio.get_running_loop().time() < deadline:
                    if await request.is_disconnected():
                        return
                    if devices is not None and not devices.still_valid(who):
                        yield "event: revoked\ndata: {}\n\n"  # disconnected on the dashboard or expired
                        return
                    try:
                        session = store.get(session_id)  # the cached object (reloaded if it was evicted)
                    except SessionNotFound:
                        yield "event: gone\ndata: {}\n\n"  # erased
                        return
                    if session.version > last:
                        last = session.version
                        yield f"event: session\ndata: {sout(session, viewer).model_dump_json()}\n\n"
                        continue
                    if not await session.wait_change(last, STREAM_KEEPALIVE_S):
                        store.keep_alive(session)  # an open screen keeps the session cached
                        yield ": keepalive\n\n"
            except asyncio.CancelledError:
                return
            finally:
                streams["open"] -= 1
                if devices is not None:
                    devices.stream_closed(who)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
