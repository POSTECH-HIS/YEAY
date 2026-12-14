"""/api/shared: the conversation session shared by the devices (the participants' phone + the operator dashboard),
with participants A/B each bound to their own interest data; /api/mobile + /api/devices: phones joining a session with
a QR code (chat/devices.py) and the dashboard managing them.

* Sessions are durable (chat/db.py). There is one *active* session for all devices; only an explicit
  `POST /api/shared` ("새 세션") creates one (the previous active session is ended and kept as history).
  Reloads, reconnects and restarts restore the same session; ended sessions are read-only history.
* `viewer`: `phone` (the shared phone in front of both people: private, non-shareable imported interests of either
  person are not named) or `operator` (the dashboard: everything).
* State changes are pushed over a streaming response (text/event-stream, read with fetch so the bearer token works);
  every snapshot carries the session's `version` (monotonic, also across restarts) so a client never goes back.
* Model reasons, scores and links are returned only in debug mode (TOPICFLOW_DEBUG), and only to the operator view.
* Roles: app/access.py limits a phone (mobile principal) to its own session's conversation routes and the phone view;
  the routes here are written for the operator and rely on that check.
"""

import asyncio
import json
from typing import Literal

from fastapi import FastAPI, Path, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from ..config import Settings
from ..errors import error, map_errors
from ..topics import rationale as twhy
from ..topics import flow
from ..usermodel.service import UserModelService
from .devices import OPERATOR_PRINCIPAL, DeviceRegistry, JoinError, Principal
from .participants import AVAILABILITY_NOTES, Participant, PairSource, SlotSource, slot_kind, split_id
from .schemas import ErrorOut, RecommendationInfo, SessionOut, Suggestion, TurnCreate
from . import study
from .service import ConversationService, InvalidTurn, SuggestionNotShown, TurnLimitReached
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


class BindIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["none", "profile", "imported"]  # "imported" = older name of "profile" (a profile slot)
    ref: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class VoiceAttachIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    voice_session_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class NewSessionIn(BaseModel):
    """The two people's profiles for a new session (slot ids). A side left out: the profile used last for that side;
    null: no profile (talk only). llm: the suggestion model for this session (llm_router CHOICES); left out: the one
    used last (user decision 2026-12-13: the model is chosen with the session, not switched while talking)."""
    model_config = ConfigDict(extra="forbid")

    A: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    B: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    llm: str | None = Field(default=None, max_length=32, pattern=r"^[a-z0-9-]+$")
    # how the phone shows suggestions (2026-12-14, midterm feedback); left out: the one used last
    display: Literal["cards", "keywords", "notify"] | None = None


class EnrollIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    participant: Literal["A", "B"]


class PersonalizationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    on: bool


class FeedbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: Literal["talked", "skip"] | None  # None clears the answer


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
    """The shared phone does not name a person's private (non-shareable) real interests."""
    if viewer == "operator" or participant is None:
        return False
    p, it = _interest(session, participant, raw_id)
    if p is None:
        return False
    return (it.visibility if it else None) != "shareable"


def _partner_hidden(session: Session, viewer: str, owner: str | None, name: str | None) -> bool:
    """Is the partner's interest a card links to (provenance partner_link, stored by name) private on this screen?"""
    if viewer == "operator" or not name:
        return False
    partner = {"A": "B", "B": "A"}.get(owner or "")
    p = (session.participants or {}).get(partner or "")
    model = p.source.model() if p is not None and p.source is not None else None
    if model is None:
        return True  # cannot check: do not name it
    it = next((i for i in model.interests if i.canonical_name == name), None)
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
    # the reason, rendered for this viewer (names of private interests / their records never reach the phone)
    s = s.model_copy(update={"rationale": twhy.render(s.rationale, lambda who, iid: _hidden(session, viewer, who, iid))})
    prov = s.provenance
    interest = (prov or {}).get("verified", {}).get("interest")
    if not interest:
        return s
    if not _hidden(session, viewer, interest.get("participant"), interest.get("interest_id") or ""):
        link = interest.get("partner_link")
        if not link or not _partner_hidden(session, viewer, interest.get("participant"), link.get("partner_interest")):
            return s
        # a shown interest linked to the partner's private one: nothing about that link (its name, a bridge label built
        # from it, or even its kind: "same" next to this interest's name would name the partner's)
        interest = {**interest, "partner_link": None}
        return s.model_copy(update={"provenance": {**prov, "verified": {**prov["verified"], "interest": interest}}})  # type: ignore[dict-item]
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
        # a row with a private interest on either side is left out on the phone: its kind ("same"), its bridge label
        # and the other side's name would each tell something about the private one
        if _hidden(session, viewer, "A", split_id(c["a"])[1]) or _hidden(session, viewer, "B", split_id(c["b"])[1]):
            continue
        connections.append(c)
    return out.model_copy(update={
        "suggestions": [_redact(session, viewer, s) for s in out.suggestions],
        "participants": {s: {**p.public(), "interests": _interests(session, viewer, s)} for s, p in (session.participants or {}).items()},
        "pair": connections, "version": session.version, "voice": voice, "status": session.status,
        "live_status": live_status(session, recording), "ended_at": session.ended_at,
        "active": active, "generating": session.round_running, "display": session.display, "progress": session.progress,
        "mobile": mobile if viewer == "operator" else None,  # connected phones: dashboard only
    })


def add_error_handlers(app: FastAPI) -> None:
    """Domain errors -> short machine-readable details (never internals or user input)."""
    map_errors(app, {
        SessionNotFound: ("session_not_found", 404),
        SessionEnded: ("session_ended", 409),
        TurnLimitReached: ("turn_limit_reached", 409),
        InvalidTurn: (lambda exc: exc.reason, 422),
        SuggestionNotShown: ("suggestion_not_shown", 404),
    })


def add_mobile_routes(app: FastAPI, service: ConversationService, settings: Settings, devices: DeviceRegistry,
                      errors: dict) -> None:
    """Mobile join (QR code) and connected phones: join tokens, /api/mobile/*, /api/devices*."""
    store = service.store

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
            return error("auth_not_configured", 409)  # type: ignore[return-value]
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
            return error("invalid_request", 422)  # type: ignore[return-value]
        if not devices.join_allowed():
            return error("too_many_attempts", 429)  # type: ignore[return-value]
        try:
            p, token = devices.join(token=body.token, code=body.code, label=body.label, session_open=session_open)
        except JoinError as exc:
            return error(f"join_{exc.reason}", JOIN_ERRORS[exc.reason])  # type: ignore[return-value]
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
            return error("device_not_found", 404)  # type: ignore[return-value]
        return Response(status_code=204)


def add_shared_routes(app: FastAPI, service: ConversationService, usermodel: UserModelService, settings: Settings,
                      bridge=None, voice=None, devices: DeviceRegistry | None = None, llm=None) -> None:
    """bridge: chat/voice_bridge.VoiceBridge (None when Live Voice is off); voice: LiveVoiceService;
    devices: chat/devices.DeviceRegistry; llm: the llm_router.RoutingClient (None when suggestions are not routed)."""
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

    LAST_PAIR = "last_pair"  # app_state: {"A": slot id | null, "B": ...}, the profiles bound most recently
    LAST_DISPLAY = "last_display"  # app_state: the card display style chosen last (cards | keywords | notify)
    DISPLAYS = ("cards", "keywords", "notify")

    def remembered_pair(known: set[str]) -> dict[str, str | None]:
        try:
            pair = json.loads(store.db.get_state(LAST_PAIR) or "{}")
        except ValueError:
            pair = {}
        pair = pair if isinstance(pair, dict) else {}
        return {s: pair.get(s) if pair.get(s) in known else None for s in ("A", "B")}

    def remember(speaker: str, ref: str | None) -> None:
        pair = remembered_pair({p["id"] for p in profiles()})
        store.db.set_state(LAST_PAIR, json.dumps({**pair, speaker: ref}))

    def participant(speaker: str, slot: dict) -> Participant:
        return Participant(speaker=speaker, kind=slot["kind"], ref=slot["id"], label=slot["name"],  # type: ignore[arg-type]
                           source=SlotSource(usermodel, slot["id"], slot["name"]))

    @app.get("/api/shared/options")
    async def options() -> dict:
        slots = profiles()
        return {
            "last_pair": remembered_pair({p["id"] for p in slots}),
            "last_display": store.db.get_state(LAST_DISPLAY) or "cards",
            "kinds": {k: {"available": k == "none" or (usermodel.enabled and any(p["kind"] == k for p in profiles())),
                          "note": n} for k, n in AVAILABILITY_NOTES.items()},
            "imported_disabled_reason": None if usermodel.enabled else "프로필 기능이 꺼져 있어요 (TOPICFLOW_ACCESS_TOKEN 미설정).",
            "profiles": slots,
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
    async def create(body: NewSessionIn | None = None) -> SessionOut:
        """The explicit "새 세션": ends (keeps) the previous active session, stops its microphone link, creates and
        activates a new one with the two people's profiles bound (the pair used last unless the body says otherwise;
        user decision 2026-12-12: profile first, then talk). Fewer than two profiles: the missing side is talk only."""
        slots = {p["id"]: p for p in profiles()}
        pair = remembered_pair(set(slots))
        chosen = body.llm if body is not None else None
        if chosen is not None:  # checked before anything changes
            if llm is None:
                return error("llm_not_routed", 409)  # type: ignore[return-value]
            problem = llm.choice_problem(chosen)
            if problem:
                return error(problem, 409 if problem == "claude_not_configured" else 422)  # type: ignore[return-value]
        for speaker in (body.model_fields_set - {"llm", "display"} if body is not None else ()):
            ref = getattr(body, speaker)
            if ref is not None and ref not in slots:
                return error("unknown_profile" if usermodel.enabled else "profiles_disabled", 404)  # type: ignore[return-value]
            pair[speaker] = ref
        previous = store.active_id()
        if previous is not None:
            stop_voice(previous)
        session = service.new_session()
        display = (body.display if body is not None else None) or store.db.get_state(LAST_DISPLAY) or "cards"
        session.display = display if display in DISPLAYS else "cards"
        store.db.set_state(LAST_DISPLAY, session.display)
        store.db.event(session.id, "display", session.display)
        for speaker, ref in pair.items():
            if ref is not None:
                session.participants[speaker] = participant(speaker, slots[ref])  # type: ignore[index]
                store.db.event(session.id, "participant", f"{speaker}={slots[ref]['kind']}")
        if slots:
            store.db.set_state(LAST_PAIR, json.dumps(pair))
        if llm is not None:
            if chosen is not None:
                llm.set_choice(chosen)
            store.db.event(session.id, "llm", llm.choice())  # resuming the session brings its model back
        session.touch()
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
        if llm is not None:  # the model this session was started with (if it can still be used)
            kept = [e["detail"] for e in store.db.events(session_id) if e["kind"] == "llm"]
            if kept and not llm.choice_problem(kept[-1]):
                llm.set_choice(kept[-1])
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
        else:
            slot = next((x for x in profiles() if x["id"] == body.ref), None)
            if slot is None:
                return error("unknown_profile" if usermodel.enabled else "profiles_disabled", 404)  # type: ignore[return-value]
            p = participant(speaker, slot)
        session.participants[speaker] = p  # type: ignore[index]
        if usermodel.enabled:
            remember(speaker, p.ref)  # the next "새 세션" starts with this pair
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
            return error("voice_session_not_found", 404)  # type: ignore[return-value]
        bridge.attach(session.id, body.voice_session_id, live.diarizer is not None)
        store.db.event(session_id, "recording", body.voice_session_id[:12])
        return sout(session, viewer)

    @app.post("/api/shared/{session_id}/enroll", response_model=SessionOut, responses=errors)
    async def enroll(body: EnrollIn, session_id: str = SESSION_ID, viewer: Viewer = Query("operator")) -> SessionOut:
        session = service.open(session_id)
        result = bridge.start_enrollment(session.id, body.participant) if bridge is not None else {"error": "voice_not_attached"}
        if "error" in result:
            return error(result["error"], 409)  # type: ignore[return-value]
        return sout(session, viewer)

    @app.post("/api/shared/{session_id}/voices/{voice}", response_model=SessionOut, responses=errors)
    async def assign_voice(body: EnrollIn, session_id: str = SESSION_ID, voice: Literal["1", "2"] = Path(),
                           viewer: Viewer = Query("operator")) -> SessionOut:
        """Later mapping instead of enrollment ("목소리 1은 AY예요"): the operator says which person a voice the
        microphone has heard is; that voice's unassigned turns so far take the person's letter."""
        session = service.open(session_id)
        result = bridge.assign_voice(session.id, voice, body.participant) if bridge is not None else {"error": "voice_not_attached"}
        if "error" in result:
            return error(result["error"], 409)  # type: ignore[return-value]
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
        """A typed turn with its speaker (tests and evaluation tools; no screen sends these). Live speech comes from the
        phone (voice bridge)."""
        session = await service.add_turn(session_id, body.speaker, body.text, body.source)
        return sout(session, viewer)

    @app.post("/api/shared/{session_id}/suggestions/{suggestion_id}/feedback", response_model=SessionOut, responses=errors)
    async def card_feedback(body: FeedbackIn, session_id: str = SESSION_ID,
                            suggestion_id: str = Path(pattern=r"^[a-f0-9]{10}$"), viewer: Viewer = Query("operator")) -> SessionOut:
        """Two-person study: the people answer on the phone whether they talked about a shown card ("talked") or not
        ("skip"). Only a card that is still shown; stored with the card and as a session event (no text)."""
        session = service.set_feedback(session_id, suggestion_id, body.value)
        store.db.event(session_id, "card_feedback", f"{suggestion_id}:{body.value or 'cleared'}")
        return sout(session, viewer)

    @app.get("/api/shared/{session_id}/study", responses=errors)
    async def study_summary(session_id: str = SESSION_ID) -> dict:
        """Operator: what the session gives a with / without interests comparison (chat/study.py). Counts only."""
        session = store.get(session_id)
        cards = [Suggestion.model_validate_json(r["doc"]) for r in store.recommendations(session_id)]
        return study.summary(session, cards, store.events(session_id))

    @app.post("/api/shared/{session_id}/refresh", response_model=SessionOut, responses=errors)
    async def refresh(session_id: str = SESSION_ID, viewer: Viewer = Query("operator")) -> SessionOut:
        return sout(await service.refresh(session_id), viewer)

    # ---- mobile join (QR code) and connected phones ----

    if devices is not None:
        add_mobile_routes(app, service, settings, devices, errors)

    # ---- event stream ----

    @app.get("/api/shared/{session_id}/events", responses=errors)
    async def events(request: Request, session_id: str = SESSION_ID, viewer: Viewer = Query("operator"),
                     since: int = Query(-1, ge=-1)):
        """Snapshots whenever the session changes (version > since), keepalives in between. A reconnect passes the
        last version it saw and gets the current state at once if anything changed meanwhile."""
        store.get(session_id)  # 404 before the stream starts
        if streams["open"] >= MAX_STREAMS:
            return error("too_many_streams", 429)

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
