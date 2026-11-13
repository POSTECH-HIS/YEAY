"""/api/shared: the conversation session shared by the devices (participant phone(s) + operator screen), with
participants A/B each bound to their own interest data.

* The operator creates a session; a phone joins with the 6-digit join code (chat/phone_pass.py).
* `viewer` (A | B | operator): a participant sees the other person's imported interests only when that interest is
  marked shareable (DEMO data is always shown). For a phone pass the viewer is enforced (its own participant only);
  there is no user authentication otherwise: the server binds to 127.0.0.1 and TOPICFLOW_ACCESS_TOKEN guards /api.
* State changes are pushed over a streaming response (text/event-stream, read with fetch so the bearer token works).
* The user view hides model reasons, scores and links; they are returned only in debug mode (TOPICFLOW_DEBUG), and
  only to the operator view.
"""

import asyncio
from typing import Literal

from fastapi import FastAPI, Path, Query, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from ..config import Settings
from ..topics import flow
from ..usermodel.demo import demo_personas
from ..usermodel.service import UserModelService
from .participants import AVAILABILITY_NOTES, Participant, PairSource, SlotSource, default_participants, slot_kind, split_id
from .schemas import ErrorOut, RecommendationInfo, SessionOut, Suggestion, TurnCreate
from .service import ConversationService, InvalidTurn, TurnLimitReached
from .session_store import Session, SessionLimitReached, SessionNotFound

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


Viewer = Literal["A", "B", "operator"]
STREAM_KEEPALIVE_S = 15.0
STREAM_MAX_S = 600.0  # a stream ends after this; the client reconnects with ?since=<version>
MAX_STREAMS = 16
MAX_EVIDENCE = 8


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


def _visibility(session: Session, participant: str | None, raw_id: str) -> tuple[str | None, str | None]:
    """(data source kind, visibility) of one participant's interest."""
    p = (session.participants or {}).get(participant or "")
    if p is None or p.source is None:
        return None, None
    model = p.source.model()
    it = next((i for i in (model.interests if model else []) if i.interest_id == raw_id), None)
    return p.kind, it.visibility if it else None


def _hidden(session: Session, viewer: str, participant: str | None, raw_id: str) -> bool:
    if viewer == "operator" or participant in (None, viewer):
        return False
    kind, vis = _visibility(session, participant, raw_id)
    return kind != "demo" and vis != "shareable"


def _interests(session: Session, viewer: str, speaker: str) -> list[dict]:
    """Active interests of one participant for the screens (no titles). The partner's private imported interests are
    left out of a participant's view (only their count is in `interest_count`)."""
    p = (session.participants or {}).get(speaker)
    model = p.source.model() if p is not None and p.source is not None else None
    out = []
    for i in sorted(model.interests if model else [], key=lambda i: -i.confidence):
        if i.status != "active" or _hidden(session, viewer, speaker, i.interest_id):
            continue
        out.append({"id": f"{speaker}:{i.interest_id}", "name": i.canonical_name, "categories": i.categories,
                    "confidence": i.confidence, "evidence_count": i.evidence_count, "engagement": i.engagement_type,
                    "related_topics": i.related_topics[:4], "confirmed": i.user_confirmed, "visibility": i.visibility})
    return out


def shared_out(session: Session, debug: bool, viewer: str, voice: dict | None = None) -> SessionOut:
    out = to_session_out(session, debug and viewer == "operator")
    pair = PairSource(session.participants) if session.participants is not None else None
    suggestions = []
    for s in out.suggestions:
        prov = s.provenance
        interest = (prov or {}).get("verified", {}).get("interest")
        if interest and _hidden(session, viewer, interest.get("participant"), interest.get("interest_id") or ""):
            redacted = {**interest, "name": None, "interest_id": None, "evidence_sources": {}, "engagement": None,
                        "partner_link": None, "redacted": True}
            prov = {**prov, "verified": {**prov["verified"], "interest": redacted},
                    "model_generated": {**prov["model_generated"], "cited_interest": None}}
            s = s.model_copy(update={"provenance": prov, "interest": None, "related_interest_ids": [],
                                     "explanation": f"상대({interest.get('participant')})의 관심사와 지금 대화의 연결 (상대가 공개하지 않은 관심사)"})
        suggestions.append(s)
    connections = []
    for c in (pair.connections() if pair else []):
        hide_a = _hidden(session, viewer, "A", split_id(c["a"])[1])
        hide_b = _hidden(session, viewer, "B", split_id(c["b"])[1])
        connections.append({**c, "a_name": None if hide_a else c["a_name"], "b_name": None if hide_b else c["b_name"],
                            "a": None if hide_a else c["a"], "b": None if hide_b else c["b"]})
    return out.model_copy(update={
        "suggestions": suggestions,
        "participants": {s: {**p.public(), "interests": _interests(session, viewer, s)} for s, p in (session.participants or {}).items()},
        "pair": connections, "join_code": session.join_code, "version": session.version, "voice": voice,
    })


def add_error_handlers(app: FastAPI) -> None:
    """Domain errors -> short machine-readable details (never internals or user input)."""
    @app.exception_handler(SessionNotFound)
    async def _not_found(_: Request, __: SessionNotFound):
        return JSONResponse({"detail": "session_not_found"}, status_code=404)

    @app.exception_handler(SessionLimitReached)
    async def _too_many_sessions(_: Request, __: SessionLimitReached):
        return JSONResponse({"detail": "session_limit_reached"}, status_code=429)

    @app.exception_handler(TurnLimitReached)
    async def _too_many_turns(_: Request, __: TurnLimitReached):
        return JSONResponse({"detail": "turn_limit_reached"}, status_code=409)

    @app.exception_handler(InvalidTurn)
    async def _invalid_turn(_: Request, exc: InvalidTurn):
        return JSONResponse({"detail": exc.reason}, status_code=422)


def add_shared_routes(app: FastAPI, service: ConversationService, usermodel: UserModelService, settings: Settings,
                      bridge=None, voice=None) -> None:
    """bridge: chat/voice_bridge.VoiceBridge (None when Live Voice is off); voice: LiveVoiceService."""
    store = service.store
    add_error_handlers(app)

    def vstate(session_id: str) -> dict | None:
        return bridge.state(session_id) if bridge is not None else None

    def sout(session: Session, viewer: str) -> SessionOut:
        return shared_out(session, settings.debug, viewer, vstate(session.id))
    streams = {"open": 0}
    errors = {404: {"model": ErrorOut}, 422: {"model": ErrorOut}}

    def shared(session_id: str) -> Session:
        session = store.get(session_id)
        if session.participants is None:
            session.participants = default_participants()
        return session

    def profiles() -> list[dict]:
        if not usermodel.enabled:
            return []
        out = []
        for slot in usermodel.library.slots():
            model = usermodel.model(slot["id"])
            kind, via = slot_kind(usermodel, slot["id"])
            out.append({"id": slot["id"], "name": slot["name"], "kind": kind, "collected_via": via, "has_model": model is not None,
                        "interest_count": len(model.interests) if model else 0})
        return out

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

    @app.post("/api/shared", response_model=SessionOut, status_code=201, responses={429: {"model": ErrorOut}})
    async def create() -> SessionOut:
        session = service.create_session()
        store.join_code(session)
        session.touch()
        return sout(session, "operator")

    @app.delete("/api/shared/{session_id}", status_code=204, responses=errors)
    async def end(session_id: str = SESSION_ID) -> Response:
        """Ends the session for every device: streams send `ended`, phone passes stop working, the voice link is
        dropped with it (memory only; nothing to clean up on disk)."""
        service.delete_session(session_id)
        return Response(status_code=204)

    @app.get("/api/shared/join/{code}", responses=errors)
    async def join(code: str = Path(pattern=r"^[0-9]{6}$"),
                   as_: Literal["A", "B"] | None = Query(None, alias="as")) -> dict:
        """Public when the server has an access token (the phone cannot type it): a valid code + participant returns a
        pass scoped to this session and participant (chat/phone_pass.py). Failed codes are rate-limited."""
        passes = app.state.phone_passes
        if not passes.join_allowed():
            return JSONResponse({"detail": "too_many_attempts"}, status_code=429)  # type: ignore[return-value]
        try:
            session = store.by_code(code)
        except SessionNotFound:
            passes.join_failed()
            raise
        out: dict = {"session_id": session.id}
        if settings.access_token and as_ is not None:
            out["phone_token"] = passes.issue(session.id, as_)
        return out

    @app.get("/api/shared/{session_id}", response_model=SessionOut, responses=errors)
    async def get(session_id: str = SESSION_ID, viewer: Viewer = Query("operator")) -> SessionOut:
        return sout(shared(session_id), viewer)

    @app.put("/api/shared/{session_id}/participants/{speaker}", response_model=SessionOut, responses=errors)
    async def bind(body: BindIn, session_id: str = SESSION_ID, speaker: Literal["A", "B"] = Path(),
                   viewer: Viewer = Query("operator")) -> SessionOut:
        session = shared(session_id)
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
        session.touch()
        if session.turns:
            await service.refresh(session_id)  # recommendations follow the new data now, not at the next turn
        return sout(session, viewer)

    @app.post("/api/shared/{session_id}/voice", response_model=SessionOut, responses=errors)
    async def attach_voice(body: VoiceAttachIn, session_id: str = SESSION_ID, viewer: Viewer = Query("operator")) -> SessionOut:
        """Links a running Live Voice session (this phone's microphone) to the shared session: its committed
        utterances become turns with automatic speaker attribution. No per-turn speaker choice anywhere."""
        session = shared(session_id)
        live = voice.sessions.get(body.voice_session_id) if voice is not None else None
        if bridge is None or live is None:
            return JSONResponse({"detail": "voice_session_not_found"}, status_code=404)  # type: ignore[return-value]
        bridge.attach(session.id, body.voice_session_id, live.diarizer is not None)
        return sout(session, viewer)

    @app.post("/api/shared/{session_id}/enroll", response_model=SessionOut, responses=errors)
    async def enroll(body: EnrollIn, session_id: str = SESSION_ID, viewer: Viewer = Query("operator")) -> SessionOut:
        session = shared(session_id)
        result = bridge.start_enrollment(session.id, body.participant) if bridge is not None else {"error": "voice_not_attached"}
        if "error" in result:
            return JSONResponse({"detail": result["error"]}, status_code=409)  # type: ignore[return-value]
        return sout(session, viewer)

    @app.delete("/api/shared/{session_id}/enroll", response_model=SessionOut, responses=errors)
    async def reset_enroll(session_id: str = SESSION_ID, viewer: Viewer = Query("operator")) -> SessionOut:
        session = shared(session_id)
        if bridge is not None:
            bridge.reset_enrollment(session.id)
        return sout(session, viewer)

    @app.post("/api/shared/{session_id}/personalization", response_model=SessionOut, responses=errors)
    async def personalization(body: PersonalizationIn, session_id: str = SESSION_ID, viewer: Viewer = Query("operator")) -> SessionOut:
        session = shared(session_id)
        if not body.on:  # interest-based cards are no longer backed by the inputs: never keep them on screen
            session.suggestions = [s for s in session.suggestions if not (s.provenance or {}).get("verified", {}).get("interest")]
        session = await service.set_condition(session_id, "context_youtube" if body.on else "context_only")
        return sout(session, viewer)

    @app.post("/api/shared/{session_id}/turns", response_model=SessionOut, responses=errors)
    async def add_turn(body: TurnCreate, session_id: str = SESSION_ID, viewer: Viewer = Query("operator")) -> SessionOut:
        shared(session_id)
        session = await service.add_turn(session_id, body.speaker, body.text, body.source)
        return sout(session, viewer)

    @app.post("/api/shared/{session_id}/refresh", response_model=SessionOut, responses=errors)
    async def refresh(session_id: str = SESSION_ID, viewer: Viewer = Query("operator")) -> SessionOut:
        shared(session_id)
        return sout(await service.refresh(session_id), viewer)

    @app.post("/api/shared/{session_id}/reset", response_model=SessionOut, responses=errors)
    async def reset(session_id: str = SESSION_ID, viewer: Viewer = Query("operator")) -> SessionOut:
        shared(session_id)
        return sout(service.reset_session(session_id), viewer)

    @app.get("/api/shared/{session_id}/evidence/{suggestion_id}", responses=errors)
    async def evidence(session_id: str = SESSION_ID, suggestion_id: str = Path(pattern=r"^[a-f0-9]{10}$"),
                       viewer: Viewer = Query("operator")) -> dict:
        """Source records behind a suggestion's interest: Source Video → Interest → Recommendation."""
        session = shared(session_id)
        s = next((x for x in session.suggestions if x.id == suggestion_id), None)
        if s is None:
            return JSONResponse({"detail": "suggestion_not_found"}, status_code=404)  # type: ignore[return-value]
        interest = (s.provenance or {}).get("verified", {}).get("interest")
        if not interest:
            return {"suggestion_id": suggestion_id, "interest": None, "records": [], "note": "대화만으로 만든 추천이에요."}
        owner, raw = interest["participant"], interest["interest_id"]
        if _hidden(session, viewer, owner, raw):
            return {"suggestion_id": suggestion_id, "interest": None, "records": [], "redacted": True,
                    "note": "상대가 공개하지 않은 관심사라 근거를 보여 줄 수 없어요."}
        p = session.participants[owner]  # type: ignore[index]
        model = p.source.model() if p.source else None
        it = next((i for i in (model.interests if model else []) if i.interest_id == raw), None)
        records = p.source.evidence_by_ids(it.evidence_ids[:MAX_EVIDENCE]) if (p.source and it) else []
        return {
            "suggestion_id": suggestion_id, "participant": owner, "data_source": p.kind, "interest": interest["name"],
            "confidence": it.confidence if it else None, "evidence_total": it.evidence_count if it else 0,
            "records": [{"source_type": e.source_type, "title": e.title, "channel": e.channel_title,
                         "timestamp": e.timestamp.isoformat() if e.timestamp else None,
                         "signals": {"tags": e.tags[:5], "topic_categories": e.topic_categories[:3]}} for e in records],
            "note": AVAILABILITY_NOTES[p.kind],
        }

    @app.get("/api/shared/{session_id}/events", responses=errors)
    async def events(request: Request, session_id: str = SESSION_ID, viewer: Viewer = Query("operator"),
                     since: int = Query(-1, ge=-1)):
        session = shared(session_id)
        if streams["open"] >= MAX_STREAMS:
            return JSONResponse({"detail": "too_many_streams"}, status_code=429)

        async def gen():
            streams["open"] += 1
            last = since
            deadline = asyncio.get_running_loop().time() + STREAM_MAX_S
            try:
                while asyncio.get_running_loop().time() < deadline:
                    if await request.is_disconnected():
                        return
                    if not store.contains(session):
                        yield "event: ended\ndata: {}\n\n"
                        return
                    if session.version > last:
                        last = session.version
                        payload = sout(session, viewer).model_dump_json()
                        yield f"event: session\ndata: {payload}\n\n"
                        continue
                    changed = await session.wait_change(last, STREAM_KEEPALIVE_S)
                    if not changed:
                        store.keep_alive(session)  # an open screen keeps the session alive
                        yield ": keepalive\n\n"
            except asyncio.CancelledError:
                return
            finally:
                streams["open"] -= 1

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

