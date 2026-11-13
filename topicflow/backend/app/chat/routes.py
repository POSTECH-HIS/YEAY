"""/api/sessions: the two-speaker text chat with topic recommendations.

The user view hides model reasons, scores and links; they are returned only in debug mode (TOPICFLOW_DEBUG).
"""

from fastapi import FastAPI, Path, Request, Response, status
from fastapi.responses import JSONResponse

from ..config import Settings
from ..topics import flow
from ..usermodel.service import UserModelService
from .schemas import (
    CompareItem,
    CompareOut,
    ConditionUpdate,
    ErrorOut,
    FeedbackIn,
    ModeUpdate,
    RecommendationInfo,
    SessionOut,
    Suggestion,
    TurnCreate,
)
from .service import ConversationService, InvalidTurn, NoPlannedSearch, SuggestionNotFound, TurnLimitReached, outcome_info
from .session_store import Session, SessionLimitReached, SessionNotFound

SESSION_ID = Path(pattern=r"^[A-Za-z0-9_-]{8,64}$")


DEBUG_SUGGESTION_FIELDS = {"reason": None, "interest": None, "video_id": None, "connection_type": None, "context_turns": [],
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


def to_session_out(session: Session, debug: bool, profile_name: str | None = None) -> SessionOut:
    return SessionOut(
        session_id=session.id,
        created_at=session.created_at,
        updated_at=session.updated_at,
        turns=list(session.turns),
        current_topic=session.current_topic,
        suggestions=_public_suggestions(session.suggestions, debug),
        recommendation=_public_info(session.recommendation, debug),
        mode=session.mode,
        profile_speaker=session.profile_speaker,
        search=session.search,
        condition=session.condition,
        profile_name=profile_name if session.condition != "context_only" else None,
        context=_public_context(session.context),
        flow=flow.assess(session.turns).as_dict(),
        traces=list(session.traces) if debug else None,
        feedback=list(session.feedback) if debug else None,
    )


def _public_context(ctx) -> dict | None:
    """Current / recent topics and the transition are shown to users; the rest only in the debug view."""
    if ctx is None:
        return None
    return ctx.model_dump()


def add_chat_routes(app: FastAPI, service: ConversationService, usermodel: UserModelService, settings: Settings) -> None:
    @app.exception_handler(SessionNotFound)
    async def _not_found(_: Request, __: SessionNotFound):
        return JSONResponse({"detail": "session_not_found"}, status_code=404)

    @app.exception_handler(SessionLimitReached)
    async def _too_many_sessions(_: Request, __: SessionLimitReached):
        return JSONResponse({"detail": "session_limit_reached"}, status_code=429)

    @app.exception_handler(TurnLimitReached)
    async def _too_many_turns(_: Request, __: TurnLimitReached):
        return JSONResponse({"detail": "turn_limit_reached"}, status_code=409)

    @app.exception_handler(NoPlannedSearch)
    async def _no_search(_: Request, __: NoPlannedSearch):
        return JSONResponse({"detail": "no_planned_search"}, status_code=409)

    @app.exception_handler(InvalidTurn)
    async def _invalid_turn(_: Request, exc: InvalidTurn):
        return JSONResponse({"detail": exc.reason}, status_code=422)

    errors = {404: {"model": ErrorOut}, 422: {"model": ErrorOut}}

    def out(session: Session) -> SessionOut:
        source = service.usermodel or usermodel
        return to_session_out(session, settings.debug, source.active_name())

    @app.exception_handler(SuggestionNotFound)
    async def _no_suggestion(_: Request, __: SuggestionNotFound):
        return JSONResponse({"detail": "suggestion_not_found"}, status_code=404)

    @app.post("/api/sessions", response_model=SessionOut, status_code=201, responses={429: {"model": ErrorOut}})
    async def create_session() -> SessionOut:
        return out(service.create_session())

    @app.get("/api/sessions/{session_id}", response_model=SessionOut, responses=errors)
    async def get_session(session_id: str = SESSION_ID) -> SessionOut:
        return out(service.get_session(session_id))

    @app.delete("/api/sessions/{session_id}", status_code=204, responses=errors)
    async def delete_session(session_id: str = SESSION_ID) -> Response:
        service.delete_session(session_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @app.post("/api/sessions/{session_id}/reset", response_model=SessionOut, responses=errors)
    async def reset_session(session_id: str = SESSION_ID) -> SessionOut:
        return out(service.reset_session(session_id))

    @app.post(
        "/api/sessions/{session_id}/turns",
        response_model=SessionOut,
        responses={**errors, 409: {"model": ErrorOut}},
    )
    async def add_turn(body: TurnCreate, session_id: str = SESSION_ID) -> SessionOut:
        session = await service.add_turn(session_id, body.speaker, body.text, body.source)
        return out(session)

    @app.post("/api/sessions/{session_id}/mode", response_model=SessionOut, responses=errors)
    async def set_mode(body: ModeUpdate, session_id: str = SESSION_ID) -> SessionOut:
        session = await service.set_mode(session_id, body.mode, body.profile_speaker)
        return out(session)

    @app.post("/api/sessions/{session_id}/search", response_model=SessionOut, responses={**errors, 409: {"model": ErrorOut}})
    async def run_search(session_id: str = SESSION_ID) -> SessionOut:
        """Executes the search the recommender planned for this session (never runs on its own)."""
        return out(await service.execute_search(session_id))

    @app.post("/api/sessions/{session_id}/condition", response_model=SessionOut, responses=errors)
    async def set_condition(body: ConditionUpdate, session_id: str = SESSION_ID) -> SessionOut:
        """Experimental condition: context_only | youtube_only | context_youtube (re-runs the round)."""
        return out(await service.set_condition(session_id, body.condition, body.profile_speaker))

    @app.post("/api/sessions/{session_id}/refresh", response_model=SessionOut, responses=errors)
    async def refresh(session_id: str = SESSION_ID) -> SessionOut:
        """Runs a recommendation round now, regardless of the trigger policy."""
        return out(await service.refresh(session_id))

    @app.post("/api/sessions/{session_id}/feedback", response_model=SessionOut, responses=errors)
    async def feedback(body: FeedbackIn, session_id: str = SESSION_ID) -> SessionOut:
        """Research signal: a suggestion was used / rated / dismissed (memory only)."""
        return out(service.add_feedback(session_id, body.suggestion_id, body.action))

    @app.post("/api/sessions/{session_id}/compare", response_model=CompareOut, responses=errors)
    async def compare(session_id: str = SESSION_ID) -> CompareOut:
        """All three conditions on the same conversation (same model and options); the session is not changed."""
        outcomes = await service.compare(session_id)
        turn_count = len(service.get_session(session_id).turns)
        items = {
            condition: CompareItem(
                current_topic=o.current_topic,
                suggestions=_public_suggestions(o.suggestions, settings.debug),
                recommendation=_public_info(outcome_info(o, turn_count), settings.debug),
            )
            for condition, o in outcomes.items()
        }
        return CompareOut(conversation=items.get("context_only"), personalized=items.get("context_youtube"), conditions=items)
