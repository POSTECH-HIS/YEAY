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


def _oauth_client_file() -> Path | None:
    explicit = os.environ.get("YOUTUBE_OAUTH_CLIENT_FILE", "").strip()
    if explicit:
        return _path("YOUTUBE_OAUTH_CLIENT_FILE", Path(explicit))
    found = sorted((BACKEND_DIR.parent / "data").glob("client_secret_*.json"))
    return found[0] if len(found) == 1 else None


def _int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


def _float(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


def _path(name: str, default: Path) -> Path:
    """Relative paths are resolved against backend/."""
    value = os.environ.get(name)
    if not value:
        return default
    path = Path(value).expanduser()
    # absolute() normalizes without following symlinks: a venv's bin/python is a symlink to the base interpreter,
    # and resolving it would start that interpreter without the venv (diarization worker: "No module named numpy").
    return path if path.is_absolute() else Path(os.path.normpath(BACKEND_DIR / path))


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
    voice_store_transcripts: bool = True  # final transcripts + metrics to SQLite; raw audio is never stored
    voice_db_path: Path = BACKEND_DIR / "data" / "live_voice.db"

    # ---- Automatic speaker detection (Streaming Sortformer in a separate worker process / venv) ----
    diar_enabled: bool = True  # default for new sessions (the Live Voice Lab can turn it off per session)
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

    # ---- Conversational Cue Engine (local LLM; a separate Ollama endpoint can be pinned to a free GPU) ----
    cue_enabled: bool = True
    cue_ollama_base_url: str | None = None  # None = OLLAMA_BASE_URL
    cue_model: str | None = None  # None = OLLAMA_MODEL
    cue_timeout_s: float = 15.0  # per LLM call (also the longest wait for the LLM when another call runs)
    cue_keep_alive: str = "15m"  # Ollama model residency after each cue request; "-1" suits a dedicated instance
    cue_warmup: bool = True  # load the model at startup, only when a dedicated CUE_OLLAMA_BASE_URL is configured
    cue_context_utterances: int = 10  # utterances in the prompt window (older ones live on as state summary)
    cue_min_utterances: int = 3  # meaningful utterances before the first evaluation
    cue_cooldown_s: float = 20.0
    cue_display_s: float = 20.0
    cue_duplicate_window_s: float = 600.0
    # ---- Social Cue Representation Explorer (researcher tool; uses the cue LLM endpoint, isolated from the engine) ----
    explore_enabled: bool = True
    explore_script_dir: Path = BACKEND_DIR / "data"  # conversation scripts (*.txt); git-ignored
    explore_timeout_s: float = 60.0
    # Research inspector: keep the exact model requests and raw outputs in memory-only traces (bounded LRU, never on disk)
    explore_trace_prompts: bool = True
    explore_trace_limit: int = 600

    cue_categories: tuple[str, ...] = ("concept_connection", "analogy", "interest_alignment", "question_direction", "topic_transition")

    # Recommendation rounds: "policy" (topics/trigger.py) or "every_turn" (one LLM call per turn, the old behaviour)
    recommend_trigger: str = "policy"

    # Personal profile: enabled only when an access token is configured
    access_token: str | None = None
    profile_dir: Path = BACKEND_DIR / "data"
    profile_max_upload_bytes: int = 5 * 1024 * 1024

    # YouTube account connection (OAuth 2.0, youtube.readonly). The client JSON downloaded from Google Cloud stays on
    # the server; empty = look for exactly one ../data/client_secret_*.json next to backend/ (git-ignored).
    youtube_oauth_client_file: Path | None = None
    youtube_oauth_redirect_uri: str = "http://localhost:8000/api/oauth/youtube/callback"
    youtube_oauth_max_items: int = 1000  # per source (subscriptions, liked videos, playlist items)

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
            voice_store_transcripts=_bool("VOICE_STORE_TRANSCRIPTS", d.voice_store_transcripts),
            voice_db_path=_path("VOICE_DB_PATH", d.voice_db_path),
            diar_enabled=_bool("DIAR_ENABLED", d.diar_enabled),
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
            cue_enabled=_bool("CUE_ENABLED", d.cue_enabled),
            cue_ollama_base_url=os.environ.get("CUE_OLLAMA_BASE_URL") or None,
            cue_model=os.environ.get("CUE_MODEL") or None,
            cue_timeout_s=_float("CUE_TIMEOUT_S", d.cue_timeout_s),
            cue_keep_alive=os.environ.get("CUE_KEEP_ALIVE", d.cue_keep_alive),
            explore_enabled=_bool("EXPLORE_ENABLED", d.explore_enabled),
            explore_script_dir=_path("EXPLORE_SCRIPT_DIR", d.explore_script_dir),
            explore_timeout_s=_float("EXPLORE_TIMEOUT_S", d.explore_timeout_s),
            explore_trace_prompts=_bool("EXPLORE_TRACE_PROMPTS", d.explore_trace_prompts),
            explore_trace_limit=max(10, _int("EXPLORE_TRACE_LIMIT", d.explore_trace_limit)),
            cue_warmup=_bool("CUE_WARMUP", d.cue_warmup),
            cue_context_utterances=_int("CUE_CONTEXT_UTTERANCES", d.cue_context_utterances),
            cue_min_utterances=_int("CUE_MIN_UTTERANCES", d.cue_min_utterances),
            cue_cooldown_s=_float("CUE_COOLDOWN_S", d.cue_cooldown_s),
            cue_display_s=_float("CUE_DISPLAY_S", d.cue_display_s),
            cue_duplicate_window_s=_float("CUE_DUPLICATE_WINDOW_S", d.cue_duplicate_window_s),
            cue_categories=tuple(c.strip() for c in os.environ["CUE_CATEGORIES"].split(",") if c.strip())
            if os.environ.get("CUE_CATEGORIES") else d.cue_categories,
            recommend_trigger="every_turn" if os.environ.get("RECOMMEND_TRIGGER", "").strip() == "every_turn" else "policy",
            access_token=os.environ.get("TOPICFLOW_ACCESS_TOKEN", "").strip() or None,
            profile_dir=_path("PROFILE_DIR", d.profile_dir),
            profile_max_upload_bytes=_int("PROFILE_MAX_UPLOAD_BYTES", d.profile_max_upload_bytes),
            youtube_oauth_client_file=_oauth_client_file(),
            youtube_oauth_redirect_uri=os.environ.get("YOUTUBE_OAUTH_REDIRECT_URI", "").strip() or d.youtube_oauth_redirect_uri,
            youtube_oauth_max_items=_int("YOUTUBE_OAUTH_MAX_ITEMS", d.youtube_oauth_max_items),
            youtube_search_enabled=_bool("YOUTUBE_SEARCH_ENABLED", d.youtube_search_enabled),
            youtube_api_key=os.environ.get("YOUTUBE_API_KEY", "").strip() or None,
            youtube_min_interval_s=_int("YOUTUBE_SEARCH_MIN_INTERVAL_S", d.youtube_min_interval_s),
            youtube_max_per_day=_int("YOUTUBE_SEARCH_MAX_PER_DAY", d.youtube_max_per_day),
            youtube_cache_ttl_s=_int("YOUTUBE_SEARCH_CACHE_TTL_S", d.youtube_cache_ttl_s),
        )
