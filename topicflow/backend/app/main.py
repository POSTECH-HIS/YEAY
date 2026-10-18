"""FastAPI application: HTTP routes, limits, error mapping, Live Voice WebSocket and the built web app."""

import asyncio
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
from .conversation_service import ConversationService, InvalidTurn, TurnLimitReached
from .ollama_client import OllamaClient
from .recommender import TopicRecommendationService
from .schemas import ErrorOut, HealthOut, Limits, SessionOut, TurnCreate
from .session_store import Session, SessionLimitReached, SessionNotFound, SessionStore
from .voice.routes import add_voice_routes
from .voice.service import LiveVoiceService, build_diarizer, build_engine

logger = logging.getLogger("topicflow")

SESSION_ID = Path(pattern=r"^[A-Za-z0-9_-]{8,64}$")

# Health check hook: returns the LLM status string for /api/health
LlmHealthCheck = Callable[[], Awaitable[str]]


class BodySizeLimitMiddleware:
    """Rejects request bodies larger than max_bytes (by header and by actual bytes read). `overrides` gives
    individual paths their own limit (the explorer's script import accepts whole conversation scripts)."""

    def __init__(self, app: ASGIApp, max_bytes: int, overrides: dict[str, int] | None = None):
        self.app = app
        self.max_bytes = max_bytes
        self.overrides = overrides or {}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        max_bytes = self.overrides.get(scope.get("path", ""), self.max_bytes)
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


def to_session_out(session: Session, debug: bool) -> SessionOut:
    out = SessionOut(
        session_id=session.id,
        created_at=session.created_at,
        updated_at=session.updated_at,
        turns=list(session.turns),
        current_topic=session.current_topic,
        suggestions=list(session.suggestions),
        recommendation=session.recommendation,
    )
    if not debug:
        out.suggestions = [s.model_copy(update={"reason": None}) for s in out.suggestions]
        if out.recommendation is not None:
            out.recommendation = out.recommendation.model_copy(
                update={"request_id": None, "model": None, "latency_ms": None, "context_turn_count": None}
            )
    return out


def create_app(
    settings: Settings | None = None,
    service: ConversationService | None = None,
    llm_health: LlmHealthCheck | None = None,
    voice: LiveVoiceService | None = None,
    cue: CueEngine | None = None,
    explore: ExploreService | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    ollama: OllamaClient | None = None
    if service is None:
        ollama = OllamaClient(
            settings.ollama_base_url,
            settings.ollama_model,
            settings.ollama_timeout_s,
            settings.ollama_max_concurrency,
        )
        recommender = TopicRecommendationService(ollama, settings.context_window_turns, settings.ollama_max_retries)
        store = SessionStore(settings.max_sessions, settings.session_ttl_s)
        service = ConversationService(store, settings, recommender)
        llm_health = llm_health or ollama.health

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

    # 64 KB of script text as JSON (escaped quotes/newlines) stays well under 160 KB
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_bytes, overrides={"/api/explore/parse": 160 * 1024})
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Content-Type"],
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

    add_voice_routes(app, voice, settings)
    add_cue_routes(app, cue, settings, cue_info)
    add_explore_routes(app, explore, settings, explore_info)

    # Built web app (npm run build) on the same origin, so a single SSH tunnel to this port is enough.
    # Mounted last: /api routes always take precedence.
    if (settings.frontend_dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=settings.frontend_dist, html=True), name="web")

    return app
