"""Live two-speaker diarization: Sortformer worker process + per-session speaker timeline and identity manager.

Pipeline (per session, all on the session's sample timeline: sample 0 = first accepted audio frame):

  accepted PCM  --(same frames, same order as VAD)-->  worker (Streaming Sortformer, backend/diar/)
  worker        --> speaker-activity probabilities, 4 model speakers x 80 ms frames (frame f = samples
                    [f*1280, (f+1)*1280)); emitted once per chunk, never revised by the model
  SpeakerTimeline   bounded store of those frames
  SpeakerManager    model speaker index -> application label (A, B); utterance attribution with uncertainty

How labels are kept (also in README):
  * Identity comes from the model's speaker cache (Arrival-Order Speaker Cache), which keeps per-speaker
    acoustic embeddings for the whole session, including across long silences. Nothing is inferred from turn
    order: an utterance gets the label of whoever the model hears in it.
  * A model speaker gets a label only after REGISTER_MIN_MS of clean (non-overlapped) speech: the first such
    voice becomes A, the second B. Further model speakers are never mapped; their speech is "unknown"
    (reason extra_speaker). Labels never change once given.
  * Utterances whose speaker is not registered yet are "unknown" (reason unconfirmed_speaker); when that
    speaker registers, they are re-attributed and a speaker.revised event is emitted (same utterance id).
  * An utterance with substantial speech from two speakers is "unknown" (reason multiple_speakers) with the
    per-speaker segments listed, instead of being given to one of them.
  * Manual corrections are stored separately (store.py) and never change this state.
  * A new WebSocket connection is a new session with a fresh speaker cache: labels restart (the first
    confident voice is A again). Embeddings are not persisted or shared between sessions.
"""

import asyncio
import json
import logging
import math
import os
import struct
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

import numpy as np

from .protocol import SAMPLE_RATE

log = logging.getLogger("topicflow.voice")

FRAME_MS = 80
FRAME_SAMPLES = SAMPLE_RATE * FRAME_MS // 1000  # 1280
MODEL_SPEAKERS = 4
LABELS = ("A", "B")

SpeakerStatus = Literal["confirmed", "provisional", "unknown"]
DiarState = Literal["disabled", "loading", "ready", "error"]


def frame_of(sample: int) -> int:
    return sample // FRAME_SAMPLES


def frame_ms(frame: int) -> int:
    return frame * FRAME_MS


@dataclass
class DiarConfig:
    activity_threshold: float = 0.5  # a model speaker is active in a frame at p >= this
    register_min_ms: int = 1200  # clean speech before a model speaker gets a label
    confirm_min_ms: int = 800  # speech of the attributed speaker needed for "confirmed"
    confirm_min_confidence: float = 0.6
    min_speech_ms: int = 160  # below this an utterance has no usable speaker evidence
    dominance: float = 0.75  # share of the utterance's speaker activity needed to attribute it to one speaker
    mixed_min_ms: int = 400  # a second speaker with at least this much speech (and > 1-dominance share) = mixed
    change_min_frames: int = 3  # live speaker-change detection: frames of one speaker alone before switching
    max_speakers: int = 2
    same_speaker_sim: float = 0.6  # TitaNet cosine above which two model speakers are treated as one voice


@dataclass
class Attribution:
    speaker_id: str  # "A" | "B" | "unknown"
    status: SpeakerStatus
    confidence: float | None
    reason: str | None  # why it is not confirmed (or None)
    overlap_ms: int
    segments: list[dict]  # speaker-homogeneous runs inside the utterance: {speaker, start_ms, end_ms}
    coverage: float  # fraction of the utterance's frames diarized so far
    speech_ms: dict[str, int] = field(default_factory=dict)  # per label/model speaker

    def key(self) -> tuple[str, str]:
        return (self.speaker_id, self.status)

    def fields(self) -> dict[str, Any]:
        """Protocol fields (transcript.final / partial / speaker.revised)."""
        return {
            "speaker_id": self.speaker_id,
            "speaker_status": self.status,
            "speaker_confidence": self.confidence,
            "speaker_reason": self.reason,
            "overlap_ms": self.overlap_ms,
            "speaker_segments": self.segments,
        }


class SpeakerTimeline:
    """Frame-level speaker probabilities for one session; keeps at most max_frames (oldest dropped)."""

    def __init__(self, max_frames: int = 30 * 60 * 1000 // FRAME_MS):
        self.max_frames = max_frames
        self._probs = np.zeros((0, MODEL_SPEAKERS), dtype=np.float32)
        self._first = 0  # absolute frame index of _probs[0]

    @property
    def frames_done(self) -> int:
        """Frames diarized so far (covers samples [0, frames_done * FRAME_SAMPLES))."""
        return self._first + len(self._probs)

    @property
    def covered_until_sample(self) -> int:
        return self.frames_done * FRAME_SAMPLES

    def append(self, frame_start: int, probs: np.ndarray) -> None:
        if frame_start != self.frames_done:  # worker emits contiguous chunks; anything else is a bug
            raise ValueError(f"non-contiguous diarization frames: got {frame_start}, expected {self.frames_done}")
        self._probs = np.concatenate([self._probs, probs.astype(np.float32, copy=False)])
        excess = len(self._probs) - self.max_frames
        if excess > 0:
            self._probs = self._probs[excess:]
            self._first += excess

    def window(self, f0: int, f1: int) -> tuple[int, np.ndarray]:
        """Frames [f0, f1) that exist (clipped to what is stored). Returns (first frame, probs)."""
        a, b = max(f0, self._first), min(f1, self.frames_done)
        if b <= a:
            return a, np.zeros((0, MODEL_SPEAKERS), dtype=np.float32)
        return a, self._probs[a - self._first : b - self._first]

    def latest(self, n: int) -> np.ndarray:
        return self._probs[-n:]


class SpeakerManager:
    """Maps model speakers to session labels and attributes utterances. Pure numpy; deterministic.

    Several model speakers can map to the same label ("alias"): Sortformer sometimes gives one voice a second
    index for a while. With voice similarities from the worker (TitaNet centroids per model speaker), a model
    speaker that reaches the evidence threshold is
      * aliased to an existing label if its voice matches that label (cosine >= same_speaker_sim), else
      * given the next free label (A, then B), else
      * left unmapped ("extra_speaker") - and re-checked whenever the similarities change.
    Without similarities (embeddings disabled) the first two model speakers with enough evidence become A, B.
    """

    def __init__(self, config: DiarConfig | None = None):
        self.config = config or DiarConfig()
        self.labels: dict[int, str] = {}  # model speaker index -> "A" | "B" (several indices may share a label)
        self.registered_at_ms: dict[str, int] = {}
        self.clean_ms = [0] * MODEL_SPEAKERS  # clean (only this speaker active) speech per model speaker
        self.model_speakers_seen: set[int] = set()
        self.use_embeddings = False
        self.emb_counts = [0] * MODEL_SPEAKERS
        self.sim: list[list[float | None]] | None = None
        self.current: str | None = None  # live: labelled speaker currently talking alone
        self._run_label: str | None = None
        self._run_frames = 0
        self._last_frame_ms = 0

    @property
    def n_labels(self) -> int:
        return len(set(self.labels.values()))

    def label_similarity(self, k: int, label: str) -> float | None:
        if self.sim is None:
            return None
        vals = [self.sim[k][j] for j, lab in self.labels.items() if lab == label and self.sim[k][j] is not None]
        return max(vals) if vals else None

    def _ready(self, k: int) -> bool:
        return self.clean_ms[k] >= self.config.register_min_ms and (not self.use_embeddings or self.emb_counts[k] >= 1)

    def _try_register(self, at_ms: int) -> list[dict]:
        c = self.config
        events: list[dict] = []
        for k in range(MODEL_SPEAKERS):  # arrival order of the model's speakers
            if k in self.labels or not self._ready(k):
                continue
            sims = {lab: self.label_similarity(k, lab) for lab in sorted(set(self.labels.values()))}
            best = max(((v, lab) for lab, v in sims.items() if v is not None), default=None)
            if self.use_embeddings and best is not None and best[0] >= c.same_speaker_sim:
                self.labels[k] = best[1]
                events.append({"type": "registered", "speaker_id": best[1], "model_speaker": k, "at_ms": at_ms, "alias": True, "similarity": best[0]})
            elif self.n_labels < c.max_speakers:
                label = LABELS[self.n_labels]
                self.labels[k] = label
                self.registered_at_ms[label] = at_ms
                events.append({"type": "registered", "speaker_id": label, "model_speaker": k, "at_ms": at_ms, "alias": False,
                               "similarity": None if best is None else best[0]})
            # else: a third voice; stays unmapped (its speech is "unknown"), re-checked on new similarities
        return events

    def update_similarity(self, counts: list[int], sim: list[list[float | None]]) -> list[dict]:
        self.use_embeddings = True
        self.emb_counts = list(counts)
        self.sim = sim
        return self._try_register(self._last_frame_ms)

    def update(self, frame_start: int, probs: np.ndarray) -> list[dict]:
        """Feed newly diarized frames. Returns events: {"type": "registered"|"change", ...}."""
        c = self.config
        events: list[dict] = []
        active = probs >= c.activity_threshold
        for i in range(len(probs)):
            act = np.flatnonzero(active[i])
            at = frame_ms(frame_start + i)
            for k in act:
                self.model_speakers_seen.add(int(k))
            if len(act) == 1:
                k = int(act[0])
                self.clean_ms[k] += FRAME_MS
                if k not in self.labels and self.clean_ms[k] == c.register_min_ms // FRAME_MS * FRAME_MS:
                    events += self._try_register(at)
            # live speaker-change detection (smoothed): one LABELLED speaker alone for change_min_frames. Voices
            # without a label yet (still collecting evidence, or a third voice) do not produce change events.
            frame_label = None
            if len(act) >= 1:
                groups = {self.labels.get(int(k), f"spk{int(k)}") for k in act}
                frame_label = "overlap" if len(groups) >= 2 else next(iter(groups))
            if frame_label is None or frame_label.startswith("spk"):
                continue  # silence / unlabelled voice keeps the current speaker
            if frame_label == self._run_label:
                self._run_frames += 1
            else:
                self._run_label, self._run_frames = frame_label, 1
            if frame_label != "overlap" and self._run_frames == c.change_min_frames and frame_label != self.current:
                events.append({"type": "change", "from": self.current, "to": frame_label, "at_ms": frame_ms(frame_start + i - c.change_min_frames + 1)})
                self.current = frame_label
        self._last_frame_ms = frame_ms(frame_start + len(probs))
        if not self.use_embeddings or any(k not in self.labels and self._ready(k) for k in range(MODEL_SPEAKERS)):
            events += self._try_register(self._last_frame_ms)
        return events

    def active_now(self, probs: np.ndarray) -> dict[str, float]:
        """Max probability per label (and unknown) over the latest frames, for the live activity meter."""
        if len(probs) == 0:
            return {}
        mean = probs.mean(axis=0)
        out: dict[str, float] = {}
        for k in range(MODEL_SPEAKERS):
            label = self.labels.get(k, "unknown")
            out[label] = max(out.get(label, 0.0), round(float(mean[k]), 3))
        return out

    def _groups(self, active: np.ndarray) -> tuple[list[str], np.ndarray]:
        """Merge model speakers that share a label: returns (group names, [frames, groups] activity)."""
        names: list[str] = []
        cols: list[np.ndarray] = []
        for k in range(MODEL_SPEAKERS):
            name = self.labels.get(k, f"spk{k}")
            if name in names:
                i = names.index(name)
                cols[i] = cols[i] | active[:, k]
            else:
                names.append(name)
                cols.append(active[:, k].copy())
        return names, np.stack(cols, axis=1) if cols else np.zeros((len(active), 0), bool)

    def attribute(self, timeline: SpeakerTimeline, start_sample: int, end_sample: int) -> Attribution:
        c = self.config
        f0, f1 = frame_of(start_sample), max(frame_of(start_sample) + 1, math.ceil(end_sample / FRAME_SAMPLES))
        first, probs = timeline.window(f0, f1)
        total = f1 - f0
        coverage = round(len(probs) / total, 3) if total else 1.0
        pending = coverage < 1.0
        active = probs >= c.activity_threshold
        names, gact = self._groups(active)
        per_g = gact.sum(axis=0) * FRAME_MS
        overlap_ms = int((gact.sum(axis=1) >= 2).sum()) * FRAME_MS
        speech_ms = int(gact.any(axis=1).sum()) * FRAME_MS
        segments = self._segments(first, names, gact, start_sample, end_sample)
        by_label = {names[g]: int(per_g[g]) for g in range(len(names)) if per_g[g] > 0}

        def unknown(reason: str, confidence: float | None = None) -> Attribution:
            return Attribution("unknown", "unknown", confidence, reason, overlap_ms, segments, coverage, by_label)

        if speech_ms < c.min_speech_ms:
            return unknown("pending" if pending else "no_speaker_activity")
        order = np.argsort(-per_g)
        top = int(order[0])
        ms_top = int(per_g[top])
        ms_second = int(per_g[order[1]]) if len(order) > 1 else 0
        if ms_second >= c.mixed_min_ms and ms_second > (1 - c.dominance) * (ms_top + ms_second):
            return unknown("multiple_speakers")
        idx = [k for k in range(MODEL_SPEAKERS) if self.labels.get(k, f"spk{k}") == names[top]]
        top_p = probs[:, idx].max(axis=1)
        mean_p = float(top_p[gact[:, top]].mean()) if ms_top else 0.0
        confidence = round(ms_top / float(per_g.sum()) * mean_p, 3)
        label = names[top]
        if label.startswith("spk"):
            extra = self.n_labels >= c.max_speakers
            return unknown("extra_speaker" if extra else "unconfirmed_speaker", confidence)
        if pending:
            return Attribution(label, "provisional", confidence, "pending", overlap_ms, segments, coverage, by_label)
        if ms_top < c.confirm_min_ms:
            return Attribution(label, "provisional", confidence, "short", overlap_ms, segments, coverage, by_label)
        if confidence < c.confirm_min_confidence:
            return Attribution(label, "provisional", confidence, "low_confidence", overlap_ms, segments, coverage, by_label)
        return Attribution(label, "confirmed", confidence, None, overlap_ms, segments, coverage, by_label)

    def _segments(self, first: int, names: list[str], gact: np.ndarray, start_sample: int, end_sample: int) -> list[dict]:
        """Speaker-homogeneous runs (A / B / unknown / overlap); short silences inside a run are bridged."""
        runs: list[list] = []  # [label, first_frame, last_frame]
        for i in range(len(gact)):
            act = np.flatnonzero(gact[i])
            if len(act) == 0:
                continue
            label = "overlap" if len(act) >= 2 else names[int(act[0])]
            if label.startswith("spk"):
                label = "unknown"
            f = first + i
            if runs and runs[-1][0] == label and f - runs[-1][2] <= 4:  # bridge gaps up to 3 frames (240 ms)
                runs[-1][2] = f
            else:
                runs.append([label, f, f])
        s_ms, e_ms = start_sample * 1000 // SAMPLE_RATE, end_sample * 1000 // SAMPLE_RATE
        return [
            {"speaker": label, "start_ms": max(s_ms, frame_ms(a)), "end_ms": min(e_ms, frame_ms(b + 1))}
            for label, a, b in runs
        ]


# ---------------------------------------------------------------- worker process


class DiarBackend(Protocol):
    """What a session needs from the diarization engine (the real worker or a test fake)."""

    state: DiarState

    def info(self) -> dict[str, Any]: ...

    async def open(self, sid: str, on_preds: Callable[[int, np.ndarray, float], None], on_failed: Callable[[str], None],
                   on_spk: Callable[[list[int], list[list[float | None]]], None] | None = None) -> None: ...

    def feed(self, sid: str, pcm: bytes) -> None: ...

    async def close(self, sid: str, flush: bool, timeout_s: float = 10) -> None: ...


class DiarWorker:
    """Runs backend/diar/sortformer_worker.py in the diarization venv; one process for all sessions.

    The process is pinned to one GPU with CUDA_VISIBLE_DEVICES. Messages: see the worker's docstring. Audio
    for all sessions goes through one ordered send queue; predictions are dispatched to the session's
    callback. If the process dies, every open session is told (its labels become unknown) and the next
    session start tries to restart it (at most MAX_RESTARTS times).
    """

    MAX_RESTARTS = 3

    def __init__(self, python: Path, script: Path, model: str, device_index: int, chunk_len: int, right_context: int, cache_dir: Path | None = None):
        self.python, self.script, self.model = python, script, model
        self.device_index, self.chunk_len, self.right_context = device_index, chunk_len, right_context
        self.state: DiarState = "loading"
        self.error: str | None = None
        self.ready_info: dict[str, Any] = {}
        self._proc: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task | None = None
        self._stderr: asyncio.Task | None = None
        self._writer: asyncio.Task | None = None
        self._outbox: asyncio.Queue[bytes | None] = asyncio.Queue()
        self._sessions: dict[str, tuple[Callable, Callable]] = {}
        self._closed: dict[str, asyncio.Future] = {}
        self._ready = asyncio.Event()
        self.restarts = 0
        self._stopping = False
        self.compute_ms_last: float | None = None
        self.compute_ms_avg: float | None = None
        self.chunks = 0

    def info(self) -> dict[str, Any]:
        return {
            "engine": "nemo-sortformer-streaming",
            "model": self.model,
            "device": f"cuda:{self.device_index}",
            "state": self.state,
            "error": self.error,
            "chunk_ms": self.chunk_len * FRAME_MS,
            "right_context_ms": self.right_context * FRAME_MS,
            "input_latency_ms": (self.chunk_len + self.right_context) * FRAME_MS,  # model card "latency"
            "load_ms": self.ready_info.get("load_ms"),
            "warmup_ms": self.ready_info.get("warmup_ms"),
            "gpu_mem_mb": self.ready_info.get("mem_mb"),
            "embed_model": self.ready_info.get("embed_model"),
            "compute_ms_avg": None if self.compute_ms_avg is None else round(self.compute_ms_avg, 1),
            "restarts": self.restarts,
        }

    async def start(self) -> None:
        self.state, self.error = "loading", None
        self._ready.clear()
        env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "LC_ALL", "HF_HOME", "HF_HUB_CACHE", "TMPDIR")}
        env["CUDA_VISIBLE_DEVICES"] = str(self.device_index)
        env["PYTHONUNBUFFERED"] = "1"
        try:
            self._proc = await asyncio.create_subprocess_exec(
                str(self.python), "-I", str(self.script), "--model", self.model, "--device", "cuda:0",
                "--chunk-len", str(self.chunk_len), "--right-context", str(self.right_context),
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env,
            )
        except OSError as exc:
            self.state, self.error = "error", type(exc).__name__
            log.error("diarization worker could not start: %s", type(exc).__name__)
            return
        self._outbox = asyncio.Queue()
        self._reader = asyncio.create_task(self._read())
        self._stderr = asyncio.create_task(self._drain_stderr())
        self._writer = asyncio.create_task(self._write())

    async def stop(self) -> None:
        proc = self._proc
        if proc is None:
            return
        self._stopping = True
        await self._outbox.put(None)
        if proc.stdin is not None:
            try:
                proc.stdin.close()
            except Exception:
                pass
        try:
            await asyncio.wait_for(proc.wait(), 5)
        except TimeoutError:
            proc.kill()
            await proc.wait()
        for task in (self._reader, self._stderr, self._writer):
            if task is not None:
                task.cancel()
        self._proc = None

    async def ensure_running(self) -> None:
        if self.state == "error" and self.restarts < self.MAX_RESTARTS and self._proc is None:
            self.restarts += 1
            log.warning("restarting diarization worker (%d/%d)", self.restarts, self.MAX_RESTARTS)
            await self.start()

    # ---- session API ----

    async def open(self, sid: str, on_preds, on_failed, on_spk=None) -> None:
        self._sessions[sid] = (on_preds, on_failed, on_spk)
        self._send({"op": "open", "sid": sid})

    def feed(self, sid: str, pcm: bytes) -> None:
        if sid in self._sessions:
            self._send({"op": "audio", "sid": sid}, pcm)

    async def close(self, sid: str, flush: bool, timeout_s: float = 10) -> None:
        if sid not in self._sessions:
            return
        fut = asyncio.get_running_loop().create_future()
        self._closed[sid] = fut
        self._send({"op": "close" if flush else "drop", "sid": sid})
        try:
            await asyncio.wait_for(asyncio.shield(fut), timeout_s)
        except TimeoutError:
            pass
        finally:
            self._closed.pop(sid, None)
            self._sessions.pop(sid, None)

    # ---- plumbing ----

    def _send(self, header: dict, payload: bytes = b"") -> None:
        if self.state != "ready" or self._proc is None:
            return
        data = json.dumps(header).encode()
        self._outbox.put_nowait(struct.pack("<I", len(data)) + data + struct.pack("<I", len(payload)) + payload)

    async def _write(self) -> None:
        assert self._proc is not None and self._proc.stdin is not None
        stdin = self._proc.stdin
        while True:
            msg = await self._outbox.get()
            if msg is None:
                return
            try:
                stdin.write(msg)
                await stdin.drain()
            except (ConnectionError, BrokenPipeError):
                return

    async def _read(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        out = self._proc.stdout
        try:
            while True:
                (hlen,) = struct.unpack("<I", await out.readexactly(4))
                header = json.loads(await out.readexactly(hlen))
                (plen,) = struct.unpack("<I", await out.readexactly(4))
                payload = await out.readexactly(plen) if plen else b""
                self._dispatch(header, payload)
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        except Exception as exc:
            log.error("diarization worker protocol error: %s", type(exc).__name__)
        # process ended
        code = await self._proc.wait() if self._proc is not None else None
        self._proc = None
        self._ready.set()
        if self._stopping:  # server shutdown
            self.state = "disabled"
            log.info("diarization worker stopped")
        else:
            if self.state != "error":
                self.state = "error"
                self.error = self.error or f"worker_exited({code})"
            log.error("diarization worker stopped: %s", self.error)
        for sid, cbs in list(self._sessions.items()):
            cbs[1]("diarization_failed")
        self._sessions.clear()
        for fut in self._closed.values():
            if not fut.done():
                fut.set_result(None)

    def _dispatch(self, header: dict, payload: bytes) -> None:
        op = header.get("op")
        if op == "preds":
            cb = self._sessions.get(header.get("sid"))
            compute = float(header.get("compute_ms") or 0)
            self.chunks += 1
            self.compute_ms_last = compute
            self.compute_ms_avg = compute if self.compute_ms_avg is None else 0.95 * self.compute_ms_avg + 0.05 * compute
            if cb is not None:
                probs = np.frombuffer(payload, dtype="<f4").reshape(int(header["frames"]), MODEL_SPEAKERS)
                cb[0](int(header["frame_start"]), probs, compute)
        elif op == "spk":
            cb = self._sessions.get(header.get("sid"))
            if cb is not None and cb[2] is not None:
                cb[2](header["counts"], header["sim"])
        elif op == "ready":
            self.ready_info = header
            self.state = "ready"
            self._ready.set()
            log.info("diarization ready: %s on cuda:%d (load %s ms, warm-up %s ms, %s MB)", self.model, self.device_index,
                     header.get("load_ms"), header.get("warmup_ms"), header.get("mem_mb"))
        elif op == "closed":
            fut = self._closed.get(header.get("sid"))
            if fut is not None and not fut.done():
                fut.set_result(None)
        elif op == "error":
            sid = header.get("sid")
            log.warning("diarization worker error: %s", header.get("code"))
            if sid is None:
                self.state, self.error = "error", header.get("code")
                self._ready.set()
            else:
                cb = self._sessions.pop(sid, None)
                if cb is not None:
                    cb[1]("diarization_failed")

    async def _drain_stderr(self) -> None:
        assert self._proc is not None and self._proc.stderr is not None
        async for raw in self._proc.stderr:
            line = raw.decode(errors="replace").rstrip()
            if line.startswith("[diar-worker]"):
                log.info("%s", line)
            else:
                log.debug("diar-worker: %s", line[:300])


# ---------------------------------------------------------------- per-session glue


REVISABLE = ("pending", "unconfirmed_speaker", "extra_speaker")  # reasons that later evidence can resolve


@dataclass
class _Tracked:
    """A committed (final) utterance whose attribution may still change (pending coverage / unregistered)."""

    utterance_id: str
    start_sample: int
    end_sample: int
    attribution: Attribution
    decided_mono: float  # VAD end decision (monotonic), for label stabilization latency
    stable: bool = False


class SessionDiarizer:
    """Diarization state of one live session. Created by LiveVoiceSession when diarization is on."""

    MAX_TRACKED = 64
    MAX_BACKLOG_MS = 8000

    def __init__(self, sid: str, backend: DiarBackend, config: DiarConfig, emit: Callable[[str, dict], None] | None = None):
        self.sid = sid
        self.backend = backend
        self.config = config
        self.timeline = SpeakerTimeline()
        self.manager = SpeakerManager(config)
        self.manager.use_embeddings = bool(backend.info().get("embed_model"))  # identity checks from the start
        self._emit: Callable[[str, dict], None] = emit or (lambda type_, fields: None)  # (event_type, fields) -> protocol event
        self.failed: str | None = None
        self.samples_fed = 0
        self._waiters: list[tuple[int, asyncio.Future]] = []  # (end sample, future) of finals waiting for coverage
        self._tracked: OrderedDict[str, _Tracked] = OrderedDict()
        # metrics (measured)
        self.chunks = 0
        self.compute_ms_last: float | None = None
        self.compute_ms_avg: float | None = None
        self.label_latencies: list[int] = []
        self.final_waits: list[int] = []
        self.revisions = 0
        self.changes = 0

    def attach(self, emit: Callable[[str, dict], None]) -> None:
        """Where speaker events go (the owning LiveVoiceSession sends them on its WebSocket, in order)."""
        self._emit = emit

    async def open(self) -> None:
        await self.backend.open(self.sid, self._on_preds, self._on_failed, self._on_spk)

    def feed(self, pcm: bytes) -> None:
        if self.failed is not None:
            return
        if self.lag_ms() > self.MAX_BACKLOG_MS:
            self._on_failed("diarization_overloaded")
            return
        self.samples_fed += len(pcm) // 2
        self.backend.feed(self.sid, pcm)

    async def close(self, flush: bool) -> None:
        await self.backend.close(self.sid, flush)

    def lag_ms(self) -> int:
        """Audio sent to the model but not diarized yet (includes the model's inherent chunk + right context)."""
        return max(0, self.samples_fed - self.timeline.covered_until_sample) * 1000 // SAMPLE_RATE

    # ---- worker callbacks (event loop thread) ----

    def _on_failed(self, reason: str) -> None:
        if self.failed is None:
            self.failed = reason
            self._emit("diarization.status", {"state": "failed", "reason": reason})
            self._wake(all_=True)

    def _on_spk(self, counts: list[int], sim: list[list[float | None]]) -> None:
        if self.failed is not None:
            return
        self._handle(self.manager.update_similarity(counts, sim))

    def _handle(self, events: list[dict]) -> None:
        registered = False
        for ev in events:
            if ev["type"] == "registered":
                registered = True
                self._emit("speaker.registered", {k: v for k, v in ev.items() if k != "type"} | {"speakers": self.manager.n_labels})
            else:
                self.changes += 1
                self._emit("speaker.change", {"from": ev["from"], "to": ev["to"], "at_ms": ev["at_ms"]})
        self._revise(registered)
        self._wake()

    def _on_preds(self, frame_start: int, probs: np.ndarray, compute_ms: float) -> None:
        if self.failed is not None:
            return
        self.timeline.append(frame_start, probs)
        self.chunks += 1
        self.compute_ms_last = compute_ms
        self.compute_ms_avg = compute_ms if self.compute_ms_avg is None else 0.9 * self.compute_ms_avg + 0.1 * compute_ms
        self._handle(self.manager.update(frame_start, probs))

    # ---- attribution ----

    def attribute(self, start_sample: int, end_sample: int) -> Attribution:
        if self.failed is not None:
            return Attribution("unknown", "unknown", None, self.failed, 0, [], 0.0)
        return self.manager.attribute(self.timeline, start_sample, end_sample)

    def _wake(self, all_: bool = False) -> None:
        covered = self.timeline.covered_until_sample
        keep = []
        for end, fut in self._waiters:
            if all_ or covered >= end:
                if not fut.done():
                    fut.set_result(None)
            else:
                keep.append((end, fut))
        self._waiters = keep

    async def wait_covered(self, end_sample: int, timeout_s: float) -> int:
        """Waits until diarization covers end_sample (or failure/timeout). Returns the wait in ms."""
        t0 = time.monotonic()
        if self.failed is None and self.timeline.covered_until_sample < end_sample:
            fut = asyncio.get_running_loop().create_future()
            self._waiters.append((end_sample, fut))
            try:
                await asyncio.wait_for(fut, timeout_s)
            except TimeoutError:
                pass
            finally:
                self._waiters = [(e, f) for e, f in self._waiters if f is not fut]
        waited = round((time.monotonic() - t0) * 1000)
        self.final_waits.append(waited)
        return waited

    def track(self, utterance_id: str, start_sample: int, end_sample: int, attribution: Attribution, decided_mono: float) -> None:
        """Remember a committed utterance whose attribution can still improve (and record label latency)."""
        stable = attribution.coverage >= 1.0 and attribution.reason not in REVISABLE
        if stable or self.failed:
            self.label_latencies.append(round((time.monotonic() - decided_mono) * 1000))
            return
        self._tracked[utterance_id] = _Tracked(utterance_id, start_sample, end_sample, attribution, decided_mono)
        while len(self._tracked) > self.MAX_TRACKED:
            self._tracked.popitem(last=False)

    def _revise(self, registered: bool) -> None:
        for uid, t in list(self._tracked.items()):
            if self.timeline.covered_until_sample < t.end_sample and not registered:
                continue
            new = self.manager.attribute(self.timeline, t.start_sample, t.end_sample)
            done = new.coverage >= 1.0 and new.reason not in REVISABLE
            if new.key() != t.attribution.key():
                self.revisions += 1
                self._emit("speaker.revised", {
                    "utterance_id": uid,
                    "previous": {"speaker_id": t.attribution.speaker_id, "speaker_status": t.attribution.status},
                    **new.fields(),
                    "label_latency_ms": round((time.monotonic() - t.decided_mono) * 1000),
                })
                t.attribution = new
            if done:
                self.label_latencies.append(round((time.monotonic() - t.decided_mono) * 1000))
                del self._tracked[uid]

    # ---- status ----

    def metrics(self) -> dict[str, Any]:
        latest = self.timeline.latest(4)
        return {
            "state": "failed" if self.failed else "running",
            "reason": self.failed,
            "speakers": self.manager.n_labels,
            "labels": {lab: [k for k, v in self.manager.labels.items() if v == lab] for lab in sorted(set(self.manager.labels.values()))},
            "model_speakers_seen": len(self.manager.model_speakers_seen),
            "current": self.manager.current,
            "activity": self.manager.active_now(latest),
            "covered_ms": self.timeline.covered_until_sample * 1000 // SAMPLE_RATE,
            "lag_ms": self.lag_ms(),
            "chunks": self.chunks,
            "compute_ms_last": self.compute_ms_last,
            "compute_ms_avg": None if self.compute_ms_avg is None else round(self.compute_ms_avg, 1),
            "final_wait_ms_avg": round(sum(self.final_waits) / len(self.final_waits)) if self.final_waits else None,
            "label_latency_ms_avg": round(sum(self.label_latencies) / len(self.label_latencies)) if self.label_latencies else None,
            "revisions": self.revisions,
            "changes": self.changes,
            "pending_revisions": len(self._tracked),
        }
