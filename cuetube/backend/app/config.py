"""Runtime settings, read from environment variables (and backend/.env if present)."""

import math
import os
from dataclasses import dataclass
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BACKEND_DIR / ".env"


def load_env_file(path: Path = ENV_FILE) -> None:
    """Minimal KEY=VALUE loader. Real environment variables take precedence."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


LEGACY_ENV_PREFIX = "TOPICFLOW_"  # the system was called TopicFlow until 2026-12-17


def apply_legacy_env_names() -> None:
    """An old name (TOPICFLOW_X, in the environment or backend/.env) still works as CUETUBE_X; the new name wins when
    both are set. So a server's existing .env keeps working after the rename."""
    for key, value in list(os.environ.items()):
        if key.startswith(LEGACY_ENV_PREFIX):
            os.environ.setdefault("CUETUBE_" + key[len(LEGACY_ENV_PREFIX):], value)


def default_session_db() -> Path:
    """backend/data/cuetube.db, or the database of before the rename (topicflow.db) while only that one exists: the
    session history is never left behind (and never moved by the server)."""
    data = BACKEND_DIR / "data"
    new, old = data / "cuetube.db", data / "topicflow.db"
    return old if old.is_file() and not new.exists() else new


def _oauth_client_file() -> Path | None:
    explicit = os.environ.get("YOUTUBE_OAUTH_CLIENT_FILE", "").strip()
    if explicit:
        return _path("YOUTUBE_OAUTH_CLIENT_FILE", Path(explicit))
    found = sorted((BACKEND_DIR.parent / "data").glob("client_secret_*.json"))
    return found[0] if len(found) == 1 else None


def _int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


def _bounded(name: str, default: int, low: int, high: int) -> int:
    value = _int(name, default)
    if not low <= value <= high:
        raise ValueError(f"{name} must be between {low} and {high}")
    return value


def _float(name: str, default: float) -> float:
    value = float(os.environ.get(name, default))
    if not math.isfinite(value):  # e.g. a "nan" budget would make every "spent >= budget" check false
        raise ValueError(f"{name} must be a finite number")
    return value


def _path(name: str, default: Path) -> Path:
    """Relative paths are resolved against backend/."""
    value = os.environ.get(name)
    if not value:
        return default
    path = Path(value).expanduser()
    # absolute() normalizes without following symlinks: a venv's bin/python is a symlink to the base interpreter,
    # and resolving it would start that interpreter without the venv (diarization worker: "No module named numpy").
    return path if path.is_absolute() else Path(os.path.normpath(BACKEND_DIR / path))


def _base_url(value: str) -> str | None:
    """MOBILE_BASE_URL: scheme://host[:port] (no path, query or fragment); empty = the dashboard's origin."""
    from urllib.parse import urlsplit

    value = value.strip().rstrip("/")
    if not value:
        return None
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.path or parts.query or parts.fragment:
        raise ValueError("MOBILE_BASE_URL must look like https://host[:port]")
    return value


def _bool(name: str, default: bool) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True, repr=False)  # repr=False: never print the API key / access token
class Settings:
    host: str = "127.0.0.1"
    port: int = 8000
    cors_origins: tuple[str, ...] = ("http://127.0.0.1:5173", "http://localhost:5173")

    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3:8b"  # 2026-11-20: chosen over qwen2.5:7b-instruct after a same-conversation comparison (TESTING.md)
    ollama_timeout_s: int = 60
    ollama_max_retries: int = 1
    ollama_max_concurrency: int = 2

    # Optional Claude (Anthropic API) for topic suggestions and their reasons (2026-11-30, user decision; app/llm_router.py).
    # Off unless a key is set AND the operator picks a Claude model on the dashboard; the profile build always stays local.
    # Key: CUETUBE_CLAUDE_API_KEY (or `claude_api` in backend/.env). The base URL is explicit so an ANTHROPIC_BASE_URL in the
    # shell (e.g. a developer tool's proxy) is never used.
    claude_api_key: str | None = None
    claude_base_url: str = "https://api.anthropic.com"
    claude_daily_budget_usd: float = 1.0  # spent today (server's local date) >= this: Claude is skipped, local is used
    claude_effort: str = "low"  # thinking depth / output spend for the Claude models
    claude_max_tokens: int = 4000  # per call, thinking included
    # per profile-build call (profiler/claude_llm.py). The longest answers are whole-track interest lists: 25 interests of
    # Korean JSON measured ~7.2k characters / ~4.1k qwen tokens (TESTING §3); 8192 leaves room for thinking. An answer
    # that hits the cap fails as OutputCapped: the build splits that call into halves, or stops and keeps the last profile.
    claude_profile_max_tokens: int = 8192
    claude_timeout_s: int = 60

    max_sessions: int = 100  # sessions kept in memory (all of them stay in the database)
    max_turns_per_session: int = 200
    max_turn_chars: int = 500
    session_ttl_s: int = 3600  # idle sessions leave the memory cache after this (reloaded from the database on use)
    # Durable sessions, transcripts, recommendations, paired devices (chat/db.py). None = in-memory (tests only).
    session_db_path: Path | None = None
    context_window_turns: int = 12
    max_request_bytes: int = 16 * 1024

    debug: bool = False  # traces, latency and /api/docs on the operator screen: only for evaluation runs (CUETUBE_DEBUG=true)

    # Serve the built web app (frontend/dist) from this server, so one SSH tunnel to :8000 is enough
    frontend_dist: Path = BACKEND_DIR.parent / "frontend" / "dist"

    # ---- Live Voice (browser mic -> WebSocket -> VAD -> local faster-whisper) ----
    voice_enabled: bool = True
    stt_model: str = "large-v3-turbo"  # faster-whisper size (small, medium, large-v3, ...) or a local model dir
    stt_device: str = "cuda"
    stt_device_index: int = 0
    stt_compute_type: str = "float16"
    stt_language: str = "auto"  # default for new sessions: auto | ko | en
    stt_beam_size: int = 5  # finals; partials always use greedy decoding
    stt_partial_interval_ms: int = 700
    stt_warmup: bool = True
    vad_threshold: float = 0.5
    vad_min_speech_ms: int = 250
    vad_min_silence_ms: int = 600
    vad_speech_pad_ms: int = 300
    vad_max_utterance_ms: int = 15000
    voice_max_sessions: int = 4
    voice_max_session_s: int = 2 * 3600

    # ---- Automatic speaker detection (Streaming Sortformer in a separate worker process / venv) ----
    diar_enabled: bool = True  # automatic speaker detection for new voice sessions
    semantic_links: bool = True  # meaning-based talk <-> interest links (topics/semantic.py; needs scripts/fetch_embedder.py)
    diar_python: Path = BACKEND_DIR / ".venv-diar" / "bin" / "python"
    diar_model: str = "nvidia/diar_streaming_sortformer_4spk-v2.1"
    diar_device_index: int = 0
    diar_chunk_frames: int = 6  # x 80 ms; with the right context below = model card "low latency" (1.04 s)
    diar_right_context_frames: int = 7
    diar_final_wait_ms: int = 1500  # how long a final waits for the speaker timeline to cover the utterance
    diar_activity_threshold: float = 0.5
    diar_register_min_ms: int = 1200  # clean speech before a voice becomes A / B
    diar_confirm_min_ms: int = 800
    diar_dominance: float = 0.75

    # Personal profile: enabled only when an access token is configured
    access_token: str | None = None
    # Operator login with an ID and password (app/login.py). Works only when access_token is set (auth on).
    login_username: str | None = None
    login_password_hash: str | None = None
    login_ttl_s: int = 12 * 3600  # one login lasts this long (then log in again); logging out ends it at once
    profile_dir: Path = BACKEND_DIR / "data"

    # ---- Interest profiler (app/profiler: Takeout watch history [+ account records] -> interests, local LLM only) ----
    takeout_max_upload_bytes: int = 256 * 1024 * 1024  # streamed to a private temp file, deleted after parsing
    profile_model: str = "qwen3:8b"  # what the profiler prompts were tuned on
    profile_ollama_base_url: str | None = None  # None = OLLAMA_BASE_URL (e.g. the private instance of run_llm.sh)
    profile_llm_timeout_s: int = 900  # per call; a whole build makes ~100 calls
    # independent model calls a build keeps in flight (chunks, clusters, alias / culture questions); results keep
    # their order. Pays off only if the Ollama instance runs requests in parallel (OLLAMA_NUM_PARALLEL, run_llm.sh)
    profile_llm_concurrency: int = 1
    profile_period_start: str = "2026-07-13"  # analysis period of the watch history (team agreement), Asia/Seoul
    profile_period_end: str = "2026-10-13"  # inclusive

    # YouTube account connection (OAuth 2.0, youtube.readonly). The client JSON downloaded from Google Cloud stays on
    # the server; empty = look for exactly one ../data/client_secret_*.json next to backend/ (git-ignored).
    youtube_oauth_client_file: Path | None = None
    youtube_oauth_redirect_uri: str = "http://localhost:8000/api/oauth/youtube/callback"
    youtube_oauth_max_items: int = 1000  # per source (subscriptions, liked videos, playlist items)

    # ---- Mobile join (QR code; chat/devices.py) ----
    # Base URL the phone opens from the QR code. None = the dashboard's own origin (http://localhost:8000 through the
    # SSH tunnel, which is also what the phone reaches with `adb reverse`). Microphones need a secure context:
    # https://... or http://localhost.
    mobile_base_url: str | None = None
    mobile_join_ttl_s: int = 300  # a QR code / fallback code is valid this long, once
    mobile_access_ttl_s: int = 12 * 3600  # a phone's session-bound access lasts this long (then scan again)
    device_retention_days: int = 30  # expired / revoked phone and login rows (hashes, labels, times) are deleted after this

    @classmethod
    def from_env(cls) -> "Settings":
        load_env_file()
        apply_legacy_env_names()
        d = cls()
        origins = os.environ.get("CUETUBE_CORS_ORIGINS")
        return cls(
            host=os.environ.get("CUETUBE_HOST", d.host),
            port=_int("CUETUBE_PORT", d.port),
            cors_origins=(
                tuple(o.strip() for o in origins.split(",") if o.strip() and o.strip() != "*")
                if origins is not None
                else d.cors_origins
            ),
            ollama_base_url=os.environ.get("OLLAMA_BASE_URL", d.ollama_base_url),
            ollama_model=os.environ.get("OLLAMA_MODEL", d.ollama_model),
            ollama_timeout_s=_int("OLLAMA_TIMEOUT_S", d.ollama_timeout_s),
            ollama_max_retries=_int("OLLAMA_MAX_RETRIES", d.ollama_max_retries),
            ollama_max_concurrency=_int("OLLAMA_MAX_CONCURRENCY", d.ollama_max_concurrency),
            claude_api_key=(os.environ.get("CUETUBE_CLAUDE_API_KEY") or os.environ.get("claude_api") or "").strip() or None,
            claude_base_url=os.environ.get("CUETUBE_CLAUDE_BASE_URL", d.claude_base_url),
            claude_daily_budget_usd=_float("CUETUBE_CLAUDE_DAILY_BUDGET_USD", d.claude_daily_budget_usd),
            claude_effort=os.environ.get("CUETUBE_CLAUDE_EFFORT", d.claude_effort),
            claude_max_tokens=_int("CUETUBE_CLAUDE_MAX_TOKENS", d.claude_max_tokens),
            claude_profile_max_tokens=_bounded("CUETUBE_CLAUDE_PROFILE_MAX_TOKENS", d.claude_profile_max_tokens, 1024, 64000),
            claude_timeout_s=_int("CUETUBE_CLAUDE_TIMEOUT_S", d.claude_timeout_s),
            max_sessions=_int("MAX_SESSIONS", d.max_sessions),
            max_turns_per_session=_int("MAX_TURNS_PER_SESSION", d.max_turns_per_session),
            max_turn_chars=_int("MAX_TURN_CHARS", d.max_turn_chars),
            session_ttl_s=_int("SESSION_TTL_S", d.session_ttl_s),
            context_window_turns=_int("CONTEXT_WINDOW_TURNS", d.context_window_turns),
            max_request_bytes=_int("MAX_REQUEST_BYTES", d.max_request_bytes),
            debug=_bool("CUETUBE_DEBUG", d.debug),
            frontend_dist=_path("FRONTEND_DIST", d.frontend_dist),
            voice_enabled=_bool("VOICE_ENABLED", d.voice_enabled),
            stt_model=os.environ.get("STT_MODEL", d.stt_model),
            stt_device=os.environ.get("STT_DEVICE", d.stt_device),
            stt_device_index=_int("STT_DEVICE_INDEX", d.stt_device_index),
            stt_compute_type=os.environ.get("STT_COMPUTE_TYPE", d.stt_compute_type),
            stt_language=os.environ.get("STT_LANGUAGE", d.stt_language),
            stt_beam_size=_int("STT_BEAM_SIZE", d.stt_beam_size),
            stt_partial_interval_ms=_int("STT_PARTIAL_INTERVAL_MS", d.stt_partial_interval_ms),
            stt_warmup=_bool("STT_WARMUP", d.stt_warmup),
            vad_threshold=_float("VAD_THRESHOLD", d.vad_threshold),
            vad_min_speech_ms=_int("MIN_SPEECH_DURATION_MS", d.vad_min_speech_ms),
            vad_min_silence_ms=_int("MIN_SILENCE_DURATION_MS", d.vad_min_silence_ms),
            vad_speech_pad_ms=_int("SPEECH_PADDING_MS", d.vad_speech_pad_ms),
            vad_max_utterance_ms=_int("MAX_UTTERANCE_DURATION_MS", d.vad_max_utterance_ms),
            voice_max_sessions=_int("VOICE_MAX_SESSIONS", d.voice_max_sessions),
            voice_max_session_s=_int("VOICE_MAX_SESSION_S", d.voice_max_session_s),
            diar_enabled=_bool("DIAR_ENABLED", d.diar_enabled),
            semantic_links=_bool("SEMANTIC_LINKS", d.semantic_links),
            diar_python=_path("DIAR_PYTHON", d.diar_python),
            diar_model=os.environ.get("DIAR_MODEL", d.diar_model),
            diar_device_index=_int("DIAR_DEVICE_INDEX", d.diar_device_index),
            diar_chunk_frames=_int("DIAR_CHUNK_FRAMES", d.diar_chunk_frames),
            diar_right_context_frames=_int("DIAR_RIGHT_CONTEXT_FRAMES", d.diar_right_context_frames),
            diar_final_wait_ms=_int("DIAR_FINAL_WAIT_MS", d.diar_final_wait_ms),
            diar_activity_threshold=_float("DIAR_ACTIVITY_THRESHOLD", d.diar_activity_threshold),
            diar_register_min_ms=_int("DIAR_REGISTER_MIN_MS", d.diar_register_min_ms),
            diar_confirm_min_ms=_int("DIAR_CONFIRM_MIN_MS", d.diar_confirm_min_ms),
            diar_dominance=_float("DIAR_DOMINANCE", d.diar_dominance),
            access_token=os.environ.get("CUETUBE_ACCESS_TOKEN", "").strip() or None,
            login_username=os.environ.get("CUETUBE_LOGIN_USERNAME", "").strip() or None,
            login_password_hash=os.environ.get("CUETUBE_LOGIN_PASSWORD_HASH", "").strip() or None,
            login_ttl_s=int(_float("CUETUBE_LOGIN_TTL_H", d.login_ttl_s / 3600) * 3600),
            profile_dir=_path("PROFILE_DIR", d.profile_dir),
            session_db_path=_path("SESSION_DB_PATH", default_session_db()),
            takeout_max_upload_bytes=_int("TAKEOUT_MAX_UPLOAD_BYTES", d.takeout_max_upload_bytes),
            profile_model=os.environ.get("PROFILE_MODEL", "").strip() or d.profile_model,
            profile_ollama_base_url=os.environ.get("PROFILE_OLLAMA_BASE_URL", "").strip() or None,
            profile_llm_timeout_s=_int("PROFILE_LLM_TIMEOUT_S", d.profile_llm_timeout_s),
            profile_llm_concurrency=max(1, min(4, _int("PROFILE_LLM_CONCURRENCY", d.profile_llm_concurrency))),
            profile_period_start=os.environ.get("PROFILE_PERIOD_START", "").strip() or d.profile_period_start,
            profile_period_end=os.environ.get("PROFILE_PERIOD_END", "").strip() or d.profile_period_end,
            youtube_oauth_client_file=_oauth_client_file(),
            youtube_oauth_redirect_uri=os.environ.get("YOUTUBE_OAUTH_REDIRECT_URI", "").strip() or d.youtube_oauth_redirect_uri,
            youtube_oauth_max_items=_int("YOUTUBE_OAUTH_MAX_ITEMS", d.youtube_oauth_max_items),
            mobile_base_url=_base_url(os.environ.get("MOBILE_BASE_URL", "")),
            mobile_join_ttl_s=_int("MOBILE_JOIN_TTL_S", d.mobile_join_ttl_s),
            mobile_access_ttl_s=_int("MOBILE_ACCESS_TTL_S", d.mobile_access_ttl_s),
            device_retention_days=_bounded("DEVICE_RETENTION_DAYS", d.device_retention_days, 1, 3650),
        )


def startup_refusal(settings: Settings) -> str | None:
    """Why the server must not start with these settings, or None.

    A Claude key without the access token would let anyone who reaches the port spend the Claude budget and, with the
    profile build on Claude, send watch history to Anthropic: the key needs authentication on (the access token; the
    ID + password login works only on top of it)."""
    if settings.claude_api_key and not settings.access_token:
        return ("A Claude API key is set but CUETUBE_ACCESS_TOKEN is not: set an access token "
                "(and optionally the ID + password login) or remove the key.")
    return None
