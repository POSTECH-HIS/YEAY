"""Process-wide Live Voice state: the STT engine/scheduler (one model instance), the diarization worker (one
process, one model instance), the store, the utterance bus and the set of open sessions."""

import asyncio
import importlib.util
import logging
from collections.abc import Callable
from typing import Any

import numpy as np

from ..config import BACKEND_DIR, Settings
from .bus import UtteranceBus
from .diarization import DiarBackend, DiarConfig, DiarWorker, SessionDiarizer
from .protocol import PROTOCOL_VERSION, SessionStart
from .scheduler import SttScheduler
from .session import LiveVoiceSession, Send, new_session_id
from .store import VoiceStore
from .stt import SttEngine
from .vad import VadConfig

log = logging.getLogger("topicflow.voice")

VadFactory = Callable[[], Callable[[np.ndarray], float]]


class TooManySessions(Exception):
    pass


def build_engine(settings: Settings) -> tuple[SttEngine | None, VadFactory | None, str | None]:
    """Returns (engine, vad_factory, reason_if_unavailable). Imports are optional so the rest of the app runs
    without the voice dependencies installed."""
    if not settings.voice_enabled:
        return None, None, "disabled"
    if importlib.util.find_spec("faster_whisper") is None or importlib.util.find_spec("onnxruntime") is None:
        return None, None, "faster_whisper_not_installed"
    from .stt import FasterWhisperEngine
    from .vad import SileroVad

    engine = FasterWhisperEngine(settings.stt_model, settings.stt_device, settings.stt_device_index, settings.stt_compute_type, settings.stt_beam_size)
    return engine, SileroVad, None


DIAR_SCRIPT = BACKEND_DIR / "diar" / "sortformer_worker.py"


def build_diarizer(settings: Settings) -> tuple[DiarBackend | None, str | None]:
    """Returns (worker, reason_if_unavailable). The worker runs in its own venv (settings.diar_python)."""
    if not settings.diar_enabled:
        return None, "disabled"
    if not settings.diar_python.is_file():
        return None, "diar_env_missing"
    return DiarWorker(settings.diar_python, DIAR_SCRIPT, settings.diar_model, settings.diar_device_index, settings.diar_chunk_frames, settings.diar_right_context_frames), None


def diar_config(settings: Settings) -> DiarConfig:
    s = settings
    return DiarConfig(
        activity_threshold=s.diar_activity_threshold, register_min_ms=s.diar_register_min_ms, confirm_min_ms=s.diar_confirm_min_ms,
        dominance=s.diar_dominance,
    )


class LiveVoiceService:
    def __init__(
        self,
        settings: Settings,
        engine: SttEngine | None,
        vad_factory: VadFactory | None,
        unavailable_reason: str | None = None,
        bus: UtteranceBus | None = None,
        diar: DiarBackend | None = None,
        diar_unavailable_reason: str | None = None,
    ):
        self.settings = settings
        self.engine = engine
        self.vad_factory = vad_factory
        self.unavailable_reason = unavailable_reason
        self.bus = bus or UtteranceBus()
        self.scheduler = SttScheduler(engine, warmup=settings.stt_warmup)
        self.store: VoiceStore | None = None
        self.sessions: dict[str, LiveVoiceSession] = {}
        self._cleanups: set[asyncio.Task] = set()
        self.diar = diar
        self.cue = None  # CueEngine (set by create_app); each voice session gets a cue session
        self.diar_unavailable_reason = diar_unavailable_reason if diar is None else None

    @property
    def available(self) -> bool:
        return self.engine is not None and self.vad_factory is not None

    async def start(self) -> None:
        if not self.available:
            return
        if self.settings.voice_store_transcripts:
            self.store = VoiceStore(self.settings.voice_db_path)
        await self.scheduler.start()  # model loads in the background; the server is usable meanwhile
        if isinstance(self.diar, DiarWorker):
            await self.diar.start()  # separate process; loads in the background as well

    def cleanup(self, session: LiveVoiceSession, reason: str) -> asyncio.Future:
        """Abort a session in a task of its own, so releasing resources and committing the utterance in progress
        completes even if the WebSocket handler that called this is cancelled. Await the result to wait for it."""
        task = asyncio.create_task(session.abort(reason))
        self._cleanups.add(task)
        task.add_done_callback(self._cleanups.discard)
        return asyncio.shield(task)

    async def stop(self) -> None:
        for session in list(self.sessions.values()):
            self.cleanup(session, "server_shutdown")
        if self._cleanups:
            await asyncio.gather(*self._cleanups, return_exceptions=True)
        await self.scheduler.stop()
        if isinstance(self.diar, DiarWorker):
            await self.diar.stop()
        await self.bus.drain()
        if self.store is not None:
            self.store.close()

    def default_vad(self) -> VadConfig:
        s = self.settings
        return VadConfig(s.vad_threshold, s.vad_min_speech_ms, s.vad_min_silence_ms, s.vad_speech_pad_ms, s.vad_max_utterance_ms)

    def stt_info(self) -> dict[str, Any]:
        s = self.settings
        return {
            "engine": "faster-whisper",
            "model": s.stt_model,
            "device": f"{s.stt_device}:{s.stt_device_index}" if s.stt_device == "cuda" else s.stt_device,
            "compute_type": s.stt_compute_type,
            "beam_size_final": s.stt_beam_size,
            "beam_size_partial": 1,
            "internal_vad_filter": False,
        }

    def diar_session_info(self, requested: bool | None) -> tuple[bool, dict[str, Any]]:
        """Whether a new session gets automatic speaker detection, and what session.ready reports about it."""
        want = self.settings.diar_enabled if requested is None else requested
        base = {"max_speakers": 2, "final_wait_ms": self.settings.diar_final_wait_ms}
        if not want:
            return False, {"enabled": False, "reason": "off", **base}
        if self.diar is None:
            return False, {"enabled": False, "reason": self.diar_unavailable_reason or "unavailable", **base}
        info = self.diar.info()
        if self.diar.state != "ready":
            if isinstance(self.diar, DiarWorker) and self.diar.state == "error":
                task = asyncio.create_task(self.diar.ensure_running())  # try again for the next session
                self._cleanups.add(task)
                task.add_done_callback(self._cleanups.discard)
            return False, {"enabled": False, "reason": f"diarization_{self.diar.state}", **base, **info}
        return True, {"enabled": True, "reason": None, **base, **info, "config": diar_config(self.settings).__dict__}

    def open_session(self, start: SessionStart, send: Send) -> LiveVoiceSession:
        if len(self.sessions) >= self.settings.voice_max_sessions:
            raise TooManySessions()
        assert self.vad_factory is not None
        sid = new_session_id()
        diar_on, diar_info = self.diar_session_info(start.diarization)
        diarizer = SessionDiarizer(sid, self.diar, diar_config(self.settings), lambda *_: None) if diar_on and self.diar else None
        session = LiveVoiceSession(
            sid,
            start,
            default_language=self.settings.stt_language,
            default_vad=self.default_vad(),
            vad_model=self.vad_factory(),  # fresh VAD state per session
            scheduler=self.scheduler,
            bus=self.bus,
            store=self.store,
            send=send,
            stt_info=self.stt_info(),
            partial_interval_ms=self.settings.stt_partial_interval_ms,
            max_session_s=self.settings.voice_max_session_s,
            diarizer=diarizer,
            diar_info=diar_info,
            diar_final_wait_ms=self.settings.diar_final_wait_ms,
        )
        self.sessions[session.id] = session
        if self.cue is not None:
            from ..cue.schemas import CueConfig

            config = CueConfig().model_copy(update=start.cue.model_dump(exclude_none=True)) if start.cue else None
            session.cue = self.cue.open(session.id, "voice", lambda type_, fields: session.send(type_, **fields), config)
        return session

    def close_session(self, session: LiveVoiceSession) -> None:
        self.sessions.pop(session.id, None)
        if self.cue is not None:
            self.cue.close(session.id)

    def status(self) -> dict[str, Any]:
        sch = self.scheduler
        load_ms = getattr(self.engine, "load_ms", None)
        return {
            "available": self.available,
            "reason": self.unavailable_reason,
            "protocol": PROTOCOL_VERSION,
            "stt": self.stt_info() | {"state": sch.state, "error": sch.error, "load_ms": load_ms, "warmup_ms": sch.warmup_ms},
            "language": self.settings.stt_language,
            "vad": self.default_vad().__dict__,
            "partial_interval_ms": self.settings.stt_partial_interval_ms,
            "active_sessions": len(self.sessions),
            "max_sessions": self.settings.voice_max_sessions,
            "store_transcripts": self.settings.voice_store_transcripts,
            "diarization": {
                "available": self.diar is not None and self.diar.state == "ready",
                "default_on": self.settings.diar_enabled,
                "reason": self.diar_unavailable_reason if self.diar is None else (None if self.diar.state == "ready" else f"diarization_{self.diar.state}"),
                "final_wait_ms": self.settings.diar_final_wait_ms,
                **({} if self.diar is None else self.diar.info()),
            },
        }
