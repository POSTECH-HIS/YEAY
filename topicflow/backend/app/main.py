"""FastAPI application: builds the services, wires their routes, limits, error mapping and the built web app.

Each feature registers its own routes (chat/, profile/, usermodel/, voice/, cue/, explore/); this module only
assembles them, so the app factory reads top to bottom as "build services -> lifespan -> middleware -> routes".
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .chat.pair_routes import add_shared_routes
from .chat.phone_pass import PhonePasses
from .chat.voice_bridge import VoiceBridge
from .youtube.oauth import ClientConfig, OAuthError, OAuthService
from .youtube.routes import add_youtube_routes
from .chat.routes import add_chat_routes
from .chat.schemas import HealthOut, Limits
from .chat.service import ConversationService
from .chat.session_store import SessionStore
from .chat.youtube_search import SearchGate, YouTubeClient, YouTubeSearchService
from .config import Settings
from .cue.engine import CueEngine, CueTiming
from .cue.llm import CUE_NUM_CTX, CueLLM
from .cue.routes import add_cue_routes
from .explore.routes import add_explore_routes
from .explore.service import ExploreService
from .middleware import AccessTokenMiddleware, BodySizeLimitMiddleware
from .ollama_client import OllamaClient
from .profile.routes import add_profile_routes
from .profile.service import ProfileService
from .profile.store import ProfileLibrary
from .replay.routes import add_replay_routes
from .replay.service import ReplayService
from .topics.recommender import TopicRecommendationService
from .usermodel.pipeline import UserModelBuilder
from .usermodel.routes import IMPORT_PATH, add_usermodel_routes
from .usermodel.service import UserModelService
from .voice.routes import add_voice_routes
from .voice.service import LiveVoiceService, build_diarizer, build_engine

logger = logging.getLogger("topicflow")

# Health check hook: returns the LLM status string for /api/health
LlmHealthCheck = Callable[[], Awaitable[str]]


def _cue_endpoint(settings: Settings) -> tuple[str, str]:
    """The cue endpoint/model; empty settings fall back to the main Ollama endpoint/model."""
    return settings.cue_ollama_base_url or settings.ollama_base_url, settings.cue_model or settings.ollama_model


def _build_cue(settings: Settings, cue: CueEngine | None) -> tuple[CueEngine | None, OllamaClient | None, dict]:
    """Conversational Cue Engine: its own Ollama client (endpoint can be a separate instance on a free GPU), one
    request at a time, bounded wait -> no unbounded inference queue. Fed by the voice bus and the simulator.
    Returns (engine, client this app owns or None, status info for /api/cue/status)."""
    if cue is not None:
        return cue, None, {"model": cue.llm.model if cue.llm else None}
    if not settings.cue_enabled:
        return None, None, {}
    base, model = _cue_endpoint(settings)
    client = OllamaClient(base, model, settings.cue_timeout_s, max_concurrency=1, keep_alive=settings.cue_keep_alive)
    timing = CueTiming(
        min_utterances=settings.cue_min_utterances, cooldown_s=settings.cue_cooldown_s, display_s=settings.cue_display_s,
        duplicate_window_s=settings.cue_duplicate_window_s, categories=settings.cue_categories, allow_force=settings.debug,
    )
    engine = CueEngine(CueLLM(client), timing, window=settings.cue_context_utterances)
    info = {"model": model, "endpoint": base, "timeout_s": settings.cue_timeout_s, "health": client.health,
            "keep_alive": settings.cue_keep_alive, "warmup": {"state": "off"}}
    return engine, client, info


async def _warm_cue_llm(client: OllamaClient, info: dict) -> None:
    """Dedicated cue endpoint only: load the model now so the first decision does not pay the load
    (measured 3.3-4.7 s after an unload, ~1 min on the instance's very first start)."""
    info["state"] = "loading"
    try:
        info["ms"] = await client.load(options={"num_ctx": CUE_NUM_CTX})  # same context size as cue requests
        info["state"] = "ready"
        logger.info("cue llm warm (%s ms)", info["ms"])
    except Exception as exc:  # the engine still works; the first decision just pays the load
        info["state"], info["error"] = "failed", getattr(exc, "error_type", type(exc).__name__)
        logger.warning("cue llm warm-up failed: %s", info["error"])


def _build_explore(settings: Settings, explore: ExploreService | None) -> tuple[ExploreService | None, OllamaClient | None, dict]:
    """Social Cue Representation Explorer: separate client object (own semaphore) on the cue endpoint/model, so its
    requests use the same model residency and num_ctx (no Ollama reload) but never touch Cue Engine state."""
    if explore is not None:
        return explore, None, {"model": explore.client.model}
    if not (settings.explore_enabled and settings.cue_enabled):
        return None, None, {}
    base, model = _cue_endpoint(settings)
    client = OllamaClient(base, model, settings.explore_timeout_s, max_concurrency=1, keep_alive=settings.cue_keep_alive)
    service = ExploreService(client, settings.explore_trace_prompts, settings.explore_trace_limit)
    return service, client, {"model": model, "endpoint": base}


def _oauth_client(settings: Settings) -> ClientConfig | None:
    path = settings.youtube_oauth_client_file
    if path is None or not path.is_file():
        return None
    try:
        return ClientConfig.load(path)
    except (OAuthError, ValueError, OSError) as exc:
        logging.getLogger("topicflow").warning("YouTube OAuth client file unusable: %s", type(exc).__name__)
        return None


def create_app(
    settings: Settings | None = None,
    service: ConversationService | None = None,
    llm_health: LlmHealthCheck | None = None,
    voice: LiveVoiceService | None = None,
    cue: CueEngine | None = None,
    explore: ExploreService | None = None,
    profiles: ProfileService | None = None,
    usermodel: UserModelService | None = None,
    oauth: OAuthService | None = None,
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

    # Term app: committed utterances of a voice session attached to a shared session become turns with automatic
    # speaker attribution (chat/voice_bridge.py)
    bridge = VoiceBridge(service)
    voice.bus.subscribe(bridge.on_final)
    voice.bus.subscribe_revisions(bridge.on_revision)

    cue, cue_client, cue_info = _build_cue(settings, cue)
    if cue is not None:
        voice.cue = cue
        voice.bus.subscribe(cue.on_final_utterance)
        voice.bus.subscribe_revisions(cue.on_revision)
    explore, explore_client, explore_info = _build_explore(settings, explore)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await voice.start()
        warm = None
        if cue_client is not None and settings.cue_ollama_base_url and settings.cue_warmup:
            warm = asyncio.create_task(_warm_cue_llm(cue_client, cue_info["warmup"]))  # background: the server is usable meanwhile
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
    # phone passes: the 6-digit join code admits a phone to one shared session (D36, chat/phone_pass.py)
    app.state.phone_passes = PhonePasses(service.store.has)
    app.add_middleware(AccessTokenMiddleware, token=settings.access_token, phone_passes=app.state.phone_passes)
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

    add_chat_routes(app, service, usermodel, settings)
    add_shared_routes(app, service, usermodel, settings, bridge, voice)
    add_profile_routes(app, profiles)
    add_usermodel_routes(app, usermodel)
    if oauth is None:
        oauth = OAuthService(_oauth_client(settings), settings.youtube_oauth_redirect_uri)
    app.state.youtube_max_items = settings.youtube_oauth_max_items
    add_youtube_routes(app, oauth, usermodel)

    add_voice_routes(app, voice, settings)
    add_cue_routes(app, cue, settings, cue_info)
    add_explore_routes(app, explore, settings, explore_info)
    # Scenario Replay: same ConversationService (real pipeline); the user's own model only behind the access token
    add_replay_routes(app, ReplayService(service, usermodel if profiles.enabled else None, settings.debug))

    # Built web app (npm run build) on the same origin, so a single SSH tunnel to this port is enough.
    # Mounted last: /api routes always take precedence.
    if (settings.frontend_dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=settings.frontend_dist, html=True), name="web")
    return app
