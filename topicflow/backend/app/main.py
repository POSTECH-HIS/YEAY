"""FastAPI application: HTTP routes, limits, and error mapping."""

import hmac
import logging
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Path, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .config import Settings
from .conversation_service import ConversationService, InvalidTurn, NoPlannedSearch, TurnLimitReached, outcome_info
from .ollama_client import OllamaClient
from .profile_builder import ProfileBuilder
from .profile_routes import add_profile_routes
from .profile_service import ProfileService
from .profile_store import ProfileLibrary
from .recommender import TopicRecommendationService
from .schemas import (
    CompareItem,
    CompareOut,
    ErrorOut,
    HealthOut,
    Limits,
    ModeUpdate,
    RecommendationInfo,
    SessionOut,
    Suggestion,
    TurnCreate,
)
from .session_store import Session, SessionLimitReached, SessionNotFound, SessionStore
from .youtube_search import SearchGate, YouTubeClient, YouTubeSearchService

logger = logging.getLogger("topicflow")

SESSION_ID = Path(pattern=r"^[A-Za-z0-9_-]{8,64}$")

# Health check hook: returns the LLM status string for /api/health
LlmHealthCheck = Callable[[], Awaitable[str]]


class BodySizeLimitMiddleware:
    """Rejects request bodies larger than the limit (by header and by actual bytes read).
    `overrides` maps exact paths to a different limit (e.g. the profile upload)."""

    def __init__(self, app: ASGIApp, max_bytes: int, overrides: dict[str, int] | None = None):
        self.app = app
        self.default_max = max_bytes
        self.overrides = overrides or {}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        max_bytes = self.overrides.get(scope["path"], self.default_max)
        length = dict(scope["headers"]).get(b"content-length")
        if length is not None and (not length.isdigit() or int(length) > max_bytes):
            response = JSONResponse({"detail": "request_too_large"}, status_code=413)
            await response(scope, receive, send)
            return

        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > max_bytes:
                    raise HTTPException(status_code=413, detail="request_too_large")
            return message

        await self.app(scope, limited_receive, send)


class AccessTokenMiddleware:
    """When a token is configured, every /api route except /api/health requires `Authorization: Bearer <token>`."""

    def __init__(self, app: ASGIApp, token: str | None):
        self.app = app
        self.token = token.encode() if token else None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            self.token is None
            or scope["type"] != "http"
            or scope["method"] == "OPTIONS"
            or not scope["path"].startswith("/api/")
            or scope["path"] == "/api/health"
        ):
            await self.app(scope, receive, send)
            return
        header = dict(scope["headers"]).get(b"authorization", b"")
        scheme, _, supplied = header.partition(b" ")
        if scheme.lower() != b"bearer" or not hmac.compare_digest(supplied.strip(), self.token):
            response = JSONResponse({"detail": "unauthorized"}, status_code=401, headers={"WWW-Authenticate": "Bearer"})
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


def _public_suggestions(suggestions: list[Suggestion], debug: bool) -> list[Suggestion]:
    if debug:
        return list(suggestions)
    return [s.model_copy(update={"reason": None, "interest": None, "video_id": None}) for s in suggestions]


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
        mode=session.mode,
        profile_speaker=session.profile_speaker,
        search=session.search,
    )


def create_app(
    settings: Settings | None = None,
    service: ConversationService | None = None,
    llm_health: LlmHealthCheck | None = None,
    profiles: ProfileService | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    ollama: OllamaClient | None = None
    if service is None or profiles is None:
        ollama = OllamaClient(
            settings.ollama_base_url,
            settings.ollama_model,
            settings.ollama_timeout_s,
            settings.ollama_max_concurrency,
        )
    if profiles is None:
        # Personal data features are only available behind an access token.
        builder = ProfileBuilder(ollama, settings.ollama_max_retries) if settings.access_token else None
        profiles = ProfileService(ProfileLibrary(settings.profile_dir), builder)
    if service is None:
        recommender = TopicRecommendationService(ollama, settings.context_window_turns, settings.ollama_max_retries)
        store = SessionStore(settings.max_sessions, settings.session_ttl_s)
        search = YouTubeSearchService(
            YouTubeClient(settings.youtube_api_key) if settings.search_enabled and settings.youtube_api_key else None,
            SearchGate(settings.youtube_min_interval_s, settings.youtube_max_per_day, settings.youtube_cache_ttl_s),
        )
        service = ConversationService(store, settings, recommender, profiles.profile, search)
        llm_health = llm_health or ollama.health

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        if ollama is not None:
            await ollama.aclose()
        if service.search is not None:
            await service.search.aclose()

    app = FastAPI(
        title="TopicFlow API",
        lifespan=lifespan,
        docs_url="/api/docs" if settings.debug else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if settings.debug else None,
    )
    app.state.settings = settings
    app.state.service = service
    app.state.profiles = profiles

    app.add_middleware(
        BodySizeLimitMiddleware,
        max_bytes=settings.max_request_bytes,
        overrides={"/api/profile/import": settings.profile_max_upload_bytes},
    )
    app.add_middleware(AccessTokenMiddleware, token=settings.access_token)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "Authorization"],
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    # ---- error mapping (never leak internals or echo user input back) ----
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

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        fields = sorted({".".join(str(p) for p in e.get("loc", ()) if p != "body") for e in exc.errors()})
        return JSONResponse({"detail": "invalid_request", "fields": fields}, status_code=422)

    @app.exception_handler(Exception)
    async def _internal(_: Request, exc: Exception):
        logger.error("unhandled error: %s", type(exc).__name__)
        return JSONResponse({"detail": "internal_error"}, status_code=500)

    # ---- routes ----
    @app.get("/api/health", response_model=HealthOut)
    async def health() -> HealthOut:
        llm = await llm_health() if llm_health else "not_configured"
        return HealthOut(
            status="ok",
            llm=llm,
            model=settings.ollama_model,
            debug=settings.debug,
            auth_required=settings.access_token is not None,
            profile_enabled=profiles.enabled,
            search_enabled=service.search_enabled,
            limits=Limits(
                max_turn_chars=settings.max_turn_chars,
                max_turns_per_session=settings.max_turns_per_session,
            ),
        )

    errors = {404: {"model": ErrorOut}, 422: {"model": ErrorOut}}

    @app.post("/api/sessions", response_model=SessionOut, status_code=201, responses={429: {"model": ErrorOut}})
    async def create_session() -> SessionOut:
        return to_session_out(service.create_session(), settings.debug)

    @app.get("/api/sessions/{session_id}", response_model=SessionOut, responses=errors)
    async def get_session(session_id: str = SESSION_ID) -> SessionOut:
        return to_session_out(service.get_session(session_id), settings.debug)

    @app.delete("/api/sessions/{session_id}", status_code=204, responses=errors)
    async def delete_session(session_id: str = SESSION_ID) -> Response:
        service.delete_session(session_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @app.post("/api/sessions/{session_id}/reset", response_model=SessionOut, responses=errors)
    async def reset_session(session_id: str = SESSION_ID) -> SessionOut:
        return to_session_out(service.reset_session(session_id), settings.debug)

    @app.post(
        "/api/sessions/{session_id}/turns",
        response_model=SessionOut,
        responses={**errors, 409: {"model": ErrorOut}},
    )
    async def add_turn(body: TurnCreate, session_id: str = SESSION_ID) -> SessionOut:
        session = await service.add_turn(session_id, body.speaker, body.text, body.source)
        return to_session_out(session, settings.debug)

    @app.post("/api/sessions/{session_id}/mode", response_model=SessionOut, responses=errors)
    async def set_mode(body: ModeUpdate, session_id: str = SESSION_ID) -> SessionOut:
        session = await service.set_mode(session_id, body.mode, body.profile_speaker)
        return to_session_out(session, settings.debug)

    @app.post("/api/sessions/{session_id}/search", response_model=SessionOut, responses={**errors, 409: {"model": ErrorOut}})
    async def run_search(session_id: str = SESSION_ID) -> SessionOut:
        """Executes the search the recommender planned for this session (never runs on its own)."""
        return to_session_out(await service.execute_search(session_id), settings.debug)

    @app.post("/api/sessions/{session_id}/compare", response_model=CompareOut, responses=errors)
    async def compare(session_id: str = SESSION_ID) -> CompareOut:
        """Both modes on the same conversation; the session itself is not changed."""
        outcomes = await service.compare(session_id)
        turn_count = len(service.get_session(session_id).turns)
        items = {
            mode: CompareItem(
                current_topic=o.current_topic,
                suggestions=_public_suggestions(o.suggestions, settings.debug),
                recommendation=_public_info(outcome_info(o, turn_count), settings.debug),
            )
            for mode, o in outcomes.items()
        }
        return CompareOut(conversation=items.get("conversation"), personalized=items.get("personalized"))

    add_profile_routes(app, profiles)
    return app
