"""Runtime settings, read from environment variables (and backend/.env if present)."""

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


def _int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


def _path(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    if not value:
        return default
    path = Path(value).expanduser()
    return path if path.is_absolute() else (BACKEND_DIR / path).resolve()


def _bool(name: str, default: bool) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True, repr=False)  # repr=False: never print the API key / access token
class Settings:
    host: str = "127.0.0.1"
    port: int = 8000
    cors_origins: tuple[str, ...] = ("http://127.0.0.1:5173", "http://localhost:5173")

    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:7b-instruct"
    ollama_timeout_s: int = 60
    ollama_max_retries: int = 1
    ollama_max_concurrency: int = 2

    max_sessions: int = 100
    max_turns_per_session: int = 200
    max_turn_chars: int = 500
    session_ttl_s: int = 3600
    context_window_turns: int = 12
    max_request_bytes: int = 16 * 1024

    debug: bool = True

    # Personal profile: enabled only when an access token is configured
    access_token: str | None = None
    profile_dir: Path = BACKEND_DIR / "data"
    profile_max_upload_bytes: int = 5 * 1024 * 1024

    # YouTube search: needs both the flag and a key (kept server-side only)
    youtube_search_enabled: bool = False
    youtube_api_key: str | None = None
    youtube_min_interval_s: int = 30
    youtube_max_per_day: int = 50
    youtube_cache_ttl_s: int = 3600

    @property
    def search_enabled(self) -> bool:
        return self.youtube_search_enabled and bool(self.youtube_api_key)

    @classmethod
    def from_env(cls) -> "Settings":
        load_env_file()
        d = cls()
        origins = os.environ.get("TOPICFLOW_CORS_ORIGINS")
        return cls(
            host=os.environ.get("TOPICFLOW_HOST", d.host),
            port=_int("TOPICFLOW_PORT", d.port),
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
            max_sessions=_int("MAX_SESSIONS", d.max_sessions),
            max_turns_per_session=_int("MAX_TURNS_PER_SESSION", d.max_turns_per_session),
            max_turn_chars=_int("MAX_TURN_CHARS", d.max_turn_chars),
            session_ttl_s=_int("SESSION_TTL_S", d.session_ttl_s),
            context_window_turns=_int("CONTEXT_WINDOW_TURNS", d.context_window_turns),
            max_request_bytes=_int("MAX_REQUEST_BYTES", d.max_request_bytes),
            debug=_bool("TOPICFLOW_DEBUG", d.debug),
            access_token=os.environ.get("TOPICFLOW_ACCESS_TOKEN", "").strip() or None,
            profile_dir=_path("PROFILE_DIR", d.profile_dir),
            profile_max_upload_bytes=_int("PROFILE_MAX_UPLOAD_BYTES", d.profile_max_upload_bytes),
            youtube_search_enabled=_bool("YOUTUBE_SEARCH_ENABLED", d.youtube_search_enabled),
            youtube_api_key=os.environ.get("YOUTUBE_API_KEY", "").strip() or None,
            youtube_min_interval_s=_int("YOUTUBE_SEARCH_MIN_INTERVAL_S", d.youtube_min_interval_s),
            youtube_max_per_day=_int("YOUTUBE_SEARCH_MAX_PER_DAY", d.youtube_max_per_day),
            youtube_cache_ttl_s=_int("YOUTUBE_SEARCH_CACHE_TTL_S", d.youtube_cache_ttl_s),
        )
