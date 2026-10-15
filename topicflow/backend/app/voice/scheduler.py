"""Serializes speech recognition on one GPU worker thread, so inference never blocks the event loop and never
piles up.

* One worker thread owns the model: jobs run one at a time, in a dedicated executor.
* Finals have priority over partials and are never dropped (bounded by MAX_PENDING_FINALS).
* Partials are coalesced: each session has at most one pending partial; a newer request replaces the older
  one, and a partial whose utterance has already ended is skipped when its turn comes ("stale").
"""

import asyncio
import logging
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Literal

import numpy as np

from .stt import SttEngine, SttResult

log = logging.getLogger("topicflow.voice")

MAX_PENDING_FINALS = 64
SttState = Literal["disabled", "loading", "ready", "error"]


class SttUnavailable(Exception):
    pass


class SttOverloaded(Exception):
    pass


@dataclass
class SttOutcome:
    result: SttResult
    stt_ms: int  # inference time (monotonic)
    queue_ms: int  # time waiting for the GPU worker


@dataclass
class _Job:
    kind: Literal["final", "partial"]
    session_id: str
    audio: np.ndarray
    language: str | None
    is_stale: Callable[[], bool]
    future: asyncio.Future
    enqueued: float = field(default_factory=time.monotonic)


class SttScheduler:
    def __init__(self, engine: SttEngine | None, warmup: bool = True):
        self.engine = engine
        self.state: SttState = "disabled" if engine is None else "loading"
        self.error: str | None = None
        self.warmup_ms: int | None = None
        self._warmup = warmup
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="stt")
        self._finals: deque[_Job] = deque()
        self._partials: dict[str, _Job] = {}
        self._wakeup = asyncio.Event()
        self._worker: asyncio.Task | None = None
        self.busy = False
        self.completed = {"final": 0, "partial": 0}
        self.skipped_partials = 0
        self.last_stt_ms: dict[str, int | None] = {"final": None, "partial": None}

    # ---- lifecycle ----

    async def start(self) -> None:
        if self.engine is None:
            return
        self._worker = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
            await asyncio.gather(self._worker, return_exceptions=True)
        for job in [*self._finals, *self._partials.values()]:
            if not job.future.done():
                job.future.set_exception(SttUnavailable())
        self._finals.clear()
        self._partials.clear()
        self._executor.shutdown(wait=False, cancel_futures=True)

    async def _load(self) -> None:
        loop = asyncio.get_running_loop()
        try:
            await loop.run_in_executor(self._executor, self.engine.load)
            if self._warmup and hasattr(self.engine, "warmup"):
                self.warmup_ms = await loop.run_in_executor(self._executor, self.engine.warmup)
            self.state = "ready"
            log.info("stt ready: %s on %s (warmup %s ms)", self.engine.name, self.engine.device, self.warmup_ms)
        except Exception as exc:  # report, keep the rest of the server running
            self.state, self.error = "error", type(exc).__name__
            log.error("stt load failed: %s: %s", type(exc).__name__, str(exc)[:200])

    # ---- submit ----

    @property
    def pending(self) -> int:
        return len(self._finals) + len(self._partials)

    def submit(self, kind: Literal["final", "partial"], session_id: str, audio: np.ndarray, language: str | None, is_stale: Callable[[], bool] = lambda: False) -> asyncio.Future:
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        if self.state in ("disabled", "error"):
            future.set_exception(SttUnavailable())
            return future
        job = _Job(kind, session_id, audio, language, is_stale, future)
        if kind == "final":
            if len(self._finals) >= MAX_PENDING_FINALS:
                future.set_exception(SttOverloaded())
                return future
            self._finals.append(job)
        else:
            previous = self._partials.pop(session_id, None)
            if previous is not None and not previous.future.done():
                previous.future.set_result(None)  # superseded by a newer snapshot
                self.skipped_partials += 1
            self._partials[session_id] = job
        self._wakeup.set()
        return future

    def has_pending_partial(self, session_id: str) -> bool:
        return session_id in self._partials

    def drop_partials(self, session_id: str) -> None:
        job = self._partials.pop(session_id, None)
        if job is not None and not job.future.done():
            job.future.set_result(None)

    # ---- worker ----

    def _next(self) -> _Job | None:
        if self._finals:
            return self._finals.popleft()
        if self._partials:
            session_id = min(self._partials, key=lambda k: self._partials[k].enqueued)
            return self._partials.pop(session_id)
        return None

    async def _run(self) -> None:
        await self._load()
        loop = asyncio.get_running_loop()
        while True:
            job = self._next()
            if job is None:
                self._wakeup.clear()
                await self._wakeup.wait()
                continue
            if job.future.done():
                continue
            if self.state != "ready":
                job.future.set_exception(SttUnavailable())
                continue
            if job.kind == "partial" and job.is_stale():
                self.skipped_partials += 1
                job.future.set_result(None)
                continue
            started = time.monotonic()
            self.busy = True
            try:
                result = await loop.run_in_executor(self._executor, self.engine.transcribe, job.audio, job.language, job.kind == "final")
            except Exception as exc:
                log.warning("stt %s failed: %s", job.kind, type(exc).__name__)
                if not job.future.done():
                    job.future.set_exception(exc)
                continue
            finally:
                self.busy = False
            stt_ms = round((time.monotonic() - started) * 1000)
            self.completed[job.kind] += 1
            self.last_stt_ms[job.kind] = stt_ms
            if not job.future.done():
                job.future.set_result(SttOutcome(result, stt_ms, round((started - job.enqueued) * 1000)))
