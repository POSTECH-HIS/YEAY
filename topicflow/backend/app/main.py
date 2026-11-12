"""FastAPI application: HTTP routes, limits, error mapping, Live Voice WebSocket and the built web app."""

import asyncio
import hmac
import logging
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Path, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .config import Settings
from .cue.engine import CueEngine, CueTiming
from .cue.llm import CUE_NUM_CTX, CueLLM
from .cue.routes import add_cue_routes
from .explore.routes import add_explore_routes
from .explore.service import ExploreService
from .conversation_service import ConversationService, InvalidTurn, NoPlannedSearch, SuggestionNotFound, TurnLimitReached, outcome_info
from .ollama_client import OllamaClient
from .profile_routes import add_profile_routes
from .profile_service import ProfileService
from .profile_store import ProfileLibrary
from .recommender import TopicRecommendationService
from .schemas import (
    CompareItem,
    CompareOut,
    ConditionUpdate,
    ErrorOut,
    FeedbackIn,
    HealthOut,
    Limits,
    ModeUpdate,
    RecommendationInfo,
    SessionOut,
    Suggestion,
    TurnCreate,
)
from .session_store import Session, SessionLimitReached, SessionNotFound, SessionStore
from .voice.routes import add_voice_routes
from .voice.service import LiveVoiceService, build_diarizer, build_engine
from .usermodel.pipeline import UserModelBuilder
from .usermodel.routes import IMPORT_PATH, add_usermodel_routes
from .usermodel.service import UserModelService
from .youtube_search import SearchGate, YouTubeClient, YouTubeSearchService

logger = logging.getLogger("topicflow")

SESSION_ID = Path(pattern=r"^[A-Za-z0-9_-]{8,64}$")

# Health check hook: returns the LLM status string for /api/health
LlmHealthCheck = Callable[[], Awaitable[str]]


class BodySizeLimitMiddleware:
    """Rejects request bodies larger than the limit (by header and by actual bytes read).
    `overrides` maps exact paths to a different limit (the explorer's script import, the profile upload)."""

    def __init__(self, app: ASGIApp, max_bytes: int, overrides: dict[str, int] | None = None):
        self.app = app
        self.default_max = max_bytes
        self.overrides = overrides or {}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        max_bytes = self.overrides.get(scope.get("path", ""), self.default_max)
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
        traces=list(session.traces) if debug else None,
        feedback=list(session.feedback) if debug else None,
    )


def _public_context(ctx) -> dict | None:
    """Current / recent topics and the transition are shown to users; the rest only in the debug view."""
    if ctx is None:
        return None
    return ctx.model_dump()


def create_app(
    settings: Settings | None = None,
    service: ConversationService | None = None,
    llm_health: LlmHealthCheck | None = None,
    voice: LiveVoiceService | None = None,
    cue: CueEngine | None = None,
    explore: ExploreService | None = None,
    profiles: ProfileService | None = None,
    usermodel: UserModelService | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    ollama: OllamaClient | None = None
    if service is None or profiles is None or usermodel is None:
        ollama = OllamaClient(
            settings.ollama_base_url,
            settings.ollama_model,
            settings.ollama_timeout_s,
            settings.ollama_max_concurrency,
        )
    if profiles is None:
        # Personal data features are only available behind an access token.
        profiles = ProfileService(ProfileLibrary(settings.profile_dir), enabled=settings.access_token is not None)
    if usermodel is None:
        # Same rule as the profile: personal data features only behind an access token.
        um_builder = UserModelBuilder(ollama, settings.ollama_max_retries) if settings.access_token else None
        usermodel = UserModelService(profiles.library, um_builder)
    if profiles.before_delete is None:
        profiles.before_delete = usermodel.cancel_slot
    if service is None:
        recommender = TopicRecommendationService(ollama, settings.context_window_turns, settings.ollama_max_retries)
        store = SessionStore(settings.max_sessions, settings.session_ttl_s)
        search = YouTubeSearchService(
            YouTubeClient(settings.youtube_api_key) if settings.search_enabled and settings.youtube_api_key else None,
            SearchGate(settings.youtube_min_interval_s, settings.youtube_max_per_day, settings.youtube_cache_ttl_s),
        )
        service = ConversationService(store, settings, recommender, usermodel, search)
        llm_health = llm_health or ollama.health
    if service.usermodel is None:
        service.usermodel = usermodel  # injected services (tests) still see the app's User Model

    if voice is None:
        diar, diar_reason = build_diarizer(settings)
        voice = LiveVoiceService(settings, *build_engine(settings), diar=diar, diar_unavailable_reason=diar_reason)

    # Conversational Cue Engine: its own Ollama client (endpoint can be a separate instance on a free GPU), one
    # request at a time, bounded wait -> no unbounded inference queue. Fed by the voice bus and the simulator.
    cue_client: OllamaClient | None = None
    cue_info: dict = {}
    if cue is None and settings.cue_enabled:
        base = settings.cue_ollama_base_url or settings.ollama_base_url
        model = settings.cue_model or settings.ollama_model
        cue_client = OllamaClient(base, model, settings.cue_timeout_s, max_concurrency=1, keep_alive=settings.cue_keep_alive)
        timing = CueTiming(
            min_utterances=settings.cue_min_utterances, cooldown_s=settings.cue_cooldown_s, display_s=settings.cue_display_s,
            duplicate_window_s=settings.cue_duplicate_window_s, categories=settings.cue_categories, allow_force=settings.debug,
        )
        cue = CueEngine(CueLLM(cue_client), timing, window=settings.cue_context_utterances)
        cue_info = {"model": model, "endpoint": base, "timeout_s": settings.cue_timeout_s, "health": cue_client.health,
                    "keep_alive": settings.cue_keep_alive, "warmup": {"state": "off"}}
    elif cue is not None:
        cue_info = {"model": cue.llm.model if cue.llm else None}
    if cue is not None:
        voice.cue = cue
        voice.bus.subscribe(cue.on_final_utterance)
        voice.bus.subscribe_revisions(cue.on_revision)

    async def warm_cue_llm() -> None:
        """Dedicated cue endpoint only: load the model now so the first decision does not pay the load
        (measured 3.3-4.7 s after an unload, ~1 min on the instance's very first start)."""
        info = cue_info["warmup"]
        info["state"] = "loading"
        try:
            info["ms"] = await cue_client.load(options={"num_ctx": CUE_NUM_CTX})  # same context size as cue requests
            info["state"] = "ready"
            logger.info("cue llm warm (%s ms)", info["ms"])
        except Exception as exc:  # the engine still works; the first decision just pays the load
            info["state"], info["error"] = "failed", getattr(exc, "error_type", type(exc).__name__)
            logger.warning("cue llm warm-up failed: %s", info["error"])

    # Social Cue Representation Explorer: separate client object (own semaphore) on the cue endpoint/model, so its
    # requests use the same model residency and num_ctx (no Ollama reload) but never touch Cue Engine state.
    explore_client: OllamaClient | None = None
    explore_info: dict = {}
    if explore is None and settings.explore_enabled and settings.cue_enabled:
        base = settings.cue_ollama_base_url or settings.ollama_base_url
        model = settings.cue_model or settings.ollama_model
        explore_client = OllamaClient(base, model, settings.explore_timeout_s, max_concurrency=1, keep_alive=settings.cue_keep_alive)
        explore = ExploreService(explore_client, settings.explore_trace_prompts, settings.explore_trace_limit)
        explore_info = {"model": model, "endpoint": base}
    elif explore is not None:
        explore_info = {"model": explore.client.model}

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await voice.start()
        warm = None
        if cue_client is not None and settings.cue_ollama_base_url and settings.cue_warmup:
            warm = asyncio.create_task(warm_cue_llm())  # background: the server is usable meanwhile
        yield
        if warm is not None:
            warm.cancel()
        await voice.stop()
        if cue_client is not None:
            await cue_client.aclose()
        if explore_client is not None:
            await explore_client.aclose()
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
    app.state.voice = voice
    app.state.profiles = profiles
    app.state.usermodel = usermodel

    app.add_middleware(
        BodySizeLimitMiddleware,
        max_bytes=settings.max_request_bytes,
        # 64 KB of script text as JSON (escaped quotes/newlines) stays well under 160 KB
        overrides={"/api/explore/parse": 160 * 1024, "/api/profile/import": settings.profile_max_upload_bytes,
                   IMPORT_PATH: settings.profile_max_upload_bytes},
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
            voice=voice.available,
            auth_required=settings.access_token is not None,
            profile_enabled=profiles.enabled,
            search_enabled=service.search_enabled,
            limits=Limits(
                max_turn_chars=settings.max_turn_chars,
                max_turns_per_session=settings.max_turns_per_session,
            ),
        )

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

    add_profile_routes(app, profiles)
    add_usermodel_routes(app, usermodel)

    add_voice_routes(app, voice, settings)
    add_cue_routes(app, cue, settings, cue_info)
    add_explore_routes(app, explore, settings, explore_info)

    # Built web app (npm run build) on the same origin, so a single SSH tunnel to this port is enough.
    # Mounted last: /api routes always take precedence.
    if (settings.frontend_dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=settings.frontend_dist, html=True), name="web")
    return app
