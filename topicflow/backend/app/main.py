"""FastAPI application: builds the services, wires their routes, limits, error mapping and the built web app.

Each feature registers its own routes (chat/ shared session, profile/ + usermodel/ interest profiles, youtube/ OAuth,
voice/ Live Voice); this module only assembles them: "build services -> lifespan -> middleware -> routes".
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict
from typing import Literal
from fastapi.staticfiles import StaticFiles

from .chat.db import SessionDB
from .chat.devices import OPERATOR, DeviceRegistry
from .chat.participants import forget_pairs, restore_bindings
from .chat.routes import add_shared_routes
from .chat.schemas import HealthOut, Limits, LoginIn
from .chat.service import ConversationService
from .chat.session_store import SessionStore
from .chat.voice_bridge import VoiceBridge
from .config import Settings
from .middleware import AccessTokenMiddleware, BodySizeLimitMiddleware
from .login import OperatorLogin
from .llm_router import CHOICES, ClaudeClient, ClaudeNotConfigured, RoutingClient
from .ollama_client import OllamaClient
from .profile.routes import add_profile_routes
from .profile.service import ProfileService
from .profile.store import ProfileLibrary
from .topics.recommender import TopicRecommendationService
from .topics import semantic
from .usermodel.routes import TAKEOUT_PATH, add_usermodel_routes
from .usermodel.service import ProfileEngine, UserModelService
from .voice.routes import add_voice_routes
from .voice.service import LiveVoiceService, build_diarizer, build_engine
from .youtube.oauth import ClientConfig, OAuthError, OAuthService, TokenStore
from .youtube.routes import add_youtube_routes

logger = logging.getLogger("topicflow")

# Health check hook: returns the LLM status string for /api/health
LlmHealthCheck = Callable[[], Awaitable[str]]


def _oauth_client(settings: Settings) -> ClientConfig | None:
    path = settings.youtube_oauth_client_file
    if path is None or not path.is_file():
        return None
    try:
        return ClientConfig.load(path)
    except (OAuthError, ValueError, OSError) as exc:
        logging.getLogger("topicflow").warning("YouTube OAuth client file unusable: %s", type(exc).__name__)
        return None


class LlmChoiceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    choice: Literal[tuple(CHOICES)] | None = None  # type: ignore[valid-type]  # suggestions and reasons
    profile_choice: Literal[tuple(CHOICES)] | None = None  # type: ignore[valid-type]  # the interest-profile build


def create_app(
    settings: Settings | None = None,
    service: ConversationService | None = None,
    llm_health: LlmHealthCheck | None = None,
    voice: LiveVoiceService | None = None,
    profiles: ProfileService | None = None,
    usermodel: UserModelService | None = None,
    oauth: OAuthService | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    ollama: OllamaClient | None = None
    if service is None:  # the recommender's model client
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
        # Same rule as the profile: personal data features only behind an access token. The interest profiler uses
        # its own local model (PROFILE_MODEL, PROFILE_OLLAMA_BASE_URL), separate from the recommender's.
        engine = ProfileEngine.from_settings(settings) if settings.access_token else None
        usermodel = UserModelService(profiles.library, engine)
    router: RoutingClient | None = None
    if service is None:
        db = SessionDB(settings.session_db_path) if settings.session_db_path else None
        store = SessionStore(settings.max_sessions, settings.session_ttl_s, db=db)
        # local model by default; Claude only when a key is set and the operator picks it (app/llm_router.py)
        claude = ClaudeClient(settings.claude_api_key, settings.claude_base_url, settings.claude_timeout_s,
                              settings.claude_max_tokens, settings.claude_effort) if settings.claude_api_key else None
        router = RoutingClient(ollama, claude, store.db, settings.claude_daily_budget_usd)
        recommender = TopicRecommendationService(router, settings.context_window_turns, settings.ollama_max_retries)
        service = ConversationService(store, settings, recommender)
        llm_health = llm_health or ollama.health

    # stored sessions get their participants' data sources back (profile slots)
    service.store.restore_participants = lambda spec: restore_bindings(spec, usermodel)
    devices = DeviceRegistry(service.store.db, settings.mobile_join_ttl_s, settings.mobile_access_ttl_s,
                             retention_s=settings.device_retention_days * 86400)
    devices.prune()
    login = OperatorLogin(settings.login_username, settings.login_password_hash)

    if voice is None:
        diar, diar_reason = build_diarizer(settings)
        voice = LiveVoiceService(settings, *build_engine(settings), diar=diar, diar_unavailable_reason=diar_reason)

    # Term app: committed utterances of a voice session attached to a shared session become turns with automatic
    # speaker attribution (chat/voice_bridge.py)
    bridge = VoiceBridge(service)
    voice.bus.subscribe(bridge.on_final)
    voice.bus.subscribe_revisions(bridge.on_revision)
    # profile builds never start while a microphone streams into a session (usermodel.service.LiveConversation)
    usermodel.live_conversation = lambda: any(bridge.recording(sid, voice.sessions) for sid in list(bridge.by_shared))

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await voice.start()
        yield
        await voice.stop()
        if router is not None:
            await router.aclose()
        elif ollama is not None:
            await ollama.aclose()

    app = FastAPI(
        title="TopicFlow API",
        lifespan=lifespan,
        docs_url="/api/docs" if settings.debug else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if settings.debug else None,
    )
    app.state.settings = settings
    semantic.configure(settings.semantic_links)  # the embedding model loads on the first recommendation round
    app.state.service = service
    app.state.voice = voice
    app.state.profiles = profiles
    app.state.usermodel = usermodel

    app.add_middleware(
        BodySizeLimitMiddleware,
        max_bytes=settings.max_request_bytes,
        overrides={TAKEOUT_PATH: settings.takeout_max_upload_bytes},
    )
    # roles: the access token = operator; a phone's session-bound device token = mobile (chat/devices.py, access.py)
    app.state.devices = devices
    app.add_middleware(AccessTokenMiddleware, token=settings.access_token, devices=devices)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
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
            login_enabled=settings.access_token is not None and login.enabled,
            profile_enabled=profiles.enabled,
            limits=Limits(
                max_turn_chars=settings.max_turn_chars,
                max_turns_per_session=settings.max_turns_per_session,
            ),
        )

    # ---- operator login: ID + password -> an operator session token (app/login.py, chat/devices.py) ----
    @app.post("/api/auth/login")
    async def auth_login(body: LoginIn) -> JSONResponse:
        """Public, rate-limited. The token is returned once; the browser sends it as its Bearer token."""
        if settings.access_token is None or not login.enabled:
            return JSONResponse({"detail": "login_disabled"}, status_code=404)
        attempt = devices.login_attempt()  # counted before the slow check: parallel guesses share the limit
        if attempt is None:
            return JSONResponse({"detail": "too_many_attempts"}, status_code=429)
        if not await asyncio.to_thread(login.check, body.username, body.password):
            logger.warning("operator login failed")
            return JSONResponse({"detail": "invalid_login"}, status_code=401)
        devices.login_succeeded(attempt)
        p, token = devices.operator_login(settings.login_ttl_s)
        logger.info("operator logged in (session %s)", p.device_id)
        return JSONResponse({"token": token, "expires_at": p.expires_at})

    @app.post("/api/auth/logout", status_code=204)
    async def auth_logout(request: Request) -> Response:
        """Ends this browser's operator login at once (the access token itself cannot be logged out)."""
        p = getattr(request.state, "principal", None)
        if p is not None and p.role == OPERATOR and p.device_id is not None:
            devices.revoke(p.device_id)
        return Response(status_code=204)

    # ---- which model answers suggestions and reasons (operator only; app/llm_router.py) ----
    routed = router or getattr(getattr(service, "recommender", None), "client", None)
    routed = routed if isinstance(routed, RoutingClient) else None
    app.state.llm = routed
    engine = getattr(usermodel, "engine", None)
    if routed is not None and routed.claude is not None and engine is not None and engine.llm_factory is None:
        # the profile build may use Claude too, by its own choice (profile_choice; profiler/claude_llm.py)
        import anthropic

        from .profiler.claude_llm import ClaudeInterestLLM

        sync_claude = anthropic.Anthropic(api_key=settings.claude_api_key, base_url=settings.claude_base_url,
                                          timeout=settings.profile_llm_timeout_s, max_retries=2)

        def external_factory(model: str, cancel, activity):
            return ClaudeInterestLLM(sync_claude, model, effort=settings.claude_effort, max_tokens=settings.claude_profile_max_tokens,
                                     charge=lambda usage: routed.charge_model(model, usage),
                                     over_budget=routed.over_budget, cancel=cancel, activity=activity,
                                     reserve=lambda chars, max_tokens: routed.reserve_model(model, chars, max_tokens),
                                     release=routed.ledger.release)

        engine.external_model = routed.profile_model
        engine.external_factory = external_factory

    @app.get("/api/llm")
    async def llm_status() -> dict:
        if routed is None:
            return {"choice": "local", "choices": [], "claude_configured": False, "routed": False}
        return {**routed.status(), "routed": True}

    @app.put("/api/llm")
    async def llm_choose(body: LlmChoiceIn) -> dict:
        if routed is None:
            return JSONResponse({"detail": "llm_not_routed"}, status_code=409)
        before = routed.choice()
        try:
            if body.choice is not None:
                routed.set_choice(body.choice)
            if body.profile_choice is not None:
                routed.set_profile_choice(body.profile_choice)
        except ClaudeNotConfigured:
            return JSONResponse({"detail": "claude_not_configured"}, status_code=409)
        logger.info("llm choice: suggestions=%s profile=%s", routed.choice(), routed.profile_choice())
        if routed.choice() != before:
            refresh_active_with_new_model()
        return {**routed.status(), "routed": True}

    def refresh_active_with_new_model() -> None:
        """A new suggestion model: the active conversation gets one round from it now (not only at the next turn)."""
        sid = service.store.active_id()
        if sid is None or not service.store.has(sid):
            return
        session = service.store.get(sid)
        if session.status != "active" or not session.turns:
            return
        task = asyncio.create_task(service.refresh(sid))
        model_change_rounds.add(task)
        task.add_done_callback(model_change_rounds.discard)

    model_change_rounds: set[asyncio.Task] = set()

    add_shared_routes(app, service, usermodel, settings, bridge, voice, devices)
    add_profile_routes(app, profiles)
    add_usermodel_routes(app, usermodel)
    if oauth is None:
        oauth = OAuthService(_oauth_client(settings), settings.youtube_oauth_redirect_uri)
    def forget_interest_caches() -> None:  # in-memory copies of interest names: gone with the profile's data
        forget_pairs()
        semantic.forget()

    usermodel.after_delete = forget_interest_caches
    if profiles.before_delete is None:
        async def before_delete(slot: str) -> str:  # a deleted slot: stop its build, revoke its YouTube token
            await usermodel.cancel_slot(slot)
            forget_interest_caches()
            result = await oauth.revoke(TokenStore(profiles.library.store(slot).dir))
            logger.info("profile deleted: google revocation=%s", result)
            return result

        profiles.before_delete = before_delete
    app.state.youtube_max_items = settings.youtube_oauth_max_items
    add_youtube_routes(app, oauth, usermodel)

    add_voice_routes(app, voice, settings, devices)

    # Built web app (npm run build) on the same origin, so a single SSH tunnel to this port is enough.
    # Mounted last: /api routes always take precedence.
    if (settings.frontend_dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=settings.frontend_dist, html=True), name="web")
    return app
