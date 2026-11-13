"""One Live Voice session = one WebSocket connection: audio frames -> VAD -> utterances -> STT -> events.

Concurrency model (per session):
  receiver (route)   reads WebSocket messages; binary frames go into a bounded inbound queue (never blocks)
  processor task     takes frames in order, runs VAD + segmentation in a worker thread (asyncio.to_thread),
                     turns segment events into protocol events and STT jobs
  status task        sends audio.status twice per second
  STT                shared SttScheduler (one GPU worker for all sessions); results come back as futures
  diarization        optional SessionDiarizer: the same accepted frames, in the same order, go to the shared
                     Sortformer worker, so speaker frames and VAD/STT use one sample timeline; finals wait (bounded)
                     for the speaker timeline to cover the utterance

All state below belongs to exactly one connection; nothing is shared between sessions except the scheduler,
the store and the bus. Memory is bounded: inbound queue <= MAX_QUEUED_MS of audio, the segmenter keeps at most
one utterance (<= max_utterance_ms) plus pre-roll.
"""

import asyncio
import logging
import secrets
import struct
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import numpy as np

from .bus import UtteranceBus
from .diarization import Attribution, SessionDiarizer
from .protocol import FRAME_HEADER_BYTES, MAX_FRAME_BYTES, PROTOCOL_VERSION, SAMPLE_RATE, SessionStart, SpeakerRevisionEvent, UtteranceEvent, VadParams, utc_now_iso
from .scheduler import SttOutcome, SttOverloaded, SttScheduler, SttUnavailable
from .store import VoiceStore
from .vad import WINDOW_SAMPLES, SpeechEnd, SpeechStart, VadConfig, VadSegmenter

log = logging.getLogger("topicflow.voice")

MAX_QUEUED_MS = 5000  # inbound audio waiting for VAD; beyond this, frames are dropped and counted as overruns
MIN_PARTIAL_MS = 500  # don't transcribe partials shorter than this
FINAL_WAIT_S = 60  # on stop, how long to wait for outstanding finals
STOP_WAIT_S = FINAL_WAIT_S + 30  # a second stop/abort waits at most this long for the first (diarizer close + finals)
STATUS_INTERVAL_S = 0.5

Send = Callable[[dict[str, Any]], Awaitable[None]]
VadModel = Callable[[np.ndarray], float]


def samples_to_ms(samples: int) -> int:
    return samples * 1000 // SAMPLE_RATE


def new_session_id() -> str:
    return "lv_" + secrets.token_urlsafe(9)


@dataclass
class _Utterance:
    id: str
    start_sample: int
    ended: bool = False
    committed: bool = False
    partial_revision: int = 0


@dataclass
class _Frame:
    seq: int
    pcm: bytes
    received: float  # monotonic


@dataclass
class _Mark:
    """Segment event plus the frame that produced it (for latency measurement)."""

    event: SpeechStart | SpeechEnd
    seq: int
    received: float


class LiveVoiceSession:
    def __init__(
        self,
        session_id: str,
        start: SessionStart,
        *,
        default_language: str,
        default_vad: VadConfig,
        vad_model: VadModel,
        scheduler: SttScheduler,
        bus: UtteranceBus,
        store: VoiceStore | None,
        send: Send,
        stt_info: dict[str, Any],
        partial_interval_ms: int,
        max_session_s: int,
        diarizer: SessionDiarizer | None = None,
        diar_info: dict[str, Any] | None = None,
        diar_final_wait_ms: int = 1500,
    ):
        self.id = session_id
        self.language = start.language or default_language
        self.vad_config = _merge_vad(default_vad, start.vad)
        self.client_info = start.client.model_dump()
        self._vad_model = vad_model
        self._segmenter = VadSegmenter(self.vad_config)
        self._pending_vad: VadConfig | None = None
        self._scheduler = scheduler
        self._bus = bus
        self._store = store
        self._send_raw = send
        self._stt_info = stt_info
        self._partial_interval = partial_interval_ms / 1000
        self._max_session_s = max_session_s
        self.diarizer = diarizer
        self.cue = None  # CueSession of this conversation (set by LiveVoiceService)
        self._diar_info = diar_info or {"enabled": False}
        self._diar_final_wait_s = diar_final_wait_ms / 1000
        self._diar_events: list[tuple[str, dict]] = []
        self._diar_sender: asyncio.Task | None = None
        if diarizer is not None:
            diarizer.attach(self._queue_diar_event)

        self.started_mono = time.monotonic()
        self.closed = False
        self.stop_reason: str | None = None
        self._stopped = asyncio.Event()  # set when the (first) stop/abort has finished flushing
        self._event_seq = 0
        self._inbound: asyncio.Queue[_Frame | None] = asyncio.Queue()
        self._queued_samples = 0
        self._leftover = np.zeros(0, dtype=np.float32)
        self._utterances: dict[int, _Utterance] = {}
        self._current: _Utterance | None = None
        self._final_tasks: set[asyncio.Task] = set()
        self._partial_task: asyncio.Task | None = None
        self._last_partial_at = 0.0
        self._processor: asyncio.Task | None = None
        self._status: asyncio.Task | None = None
        self._stop_task: asyncio.Task | None = None

        # metrics (all measured, nothing estimated)
        self.frames = 0
        self.samples_received = 0
        self.last_seq: int | None = None
        self.dropped_frames = 0  # sequence gaps: frames the client dropped before sending
        self.overruns = 0  # frames dropped here because the inbound queue was full
        self.invalid_frames = 0
        self._last_arrival: float | None = None
        self.frame_interval_ms: float | None = None  # EWMA of arrival intervals
        self.vad_ms_per_window: float | None = None  # EWMA
        self.vad_prob = 0.0
        self.finalized = 0
        self.empty_finals = 0
        self.final_latencies: list[int] = []
        self.stt_final_ms: list[int] = []

    # ---------------------------------------------------------------- lifecycle

    async def open(self) -> None:
        if self._store is not None:
            await asyncio.to_thread(
                self._store.start_session, self.id, utc_now_iso(), PROTOCOL_VERSION, self.language,
                self._stt_info, self.vad_config.__dict__, self.client_info, self._diar_info,
            )
        if self.diarizer is not None:
            await self.diarizer.open()
        await self.send(
            "session.ready",
            sample_rate=SAMPLE_RATE,
            encoding="pcm_s16le",
            frame_header="uint32le_seq",
            language=self.language,
            vad=self.vad_config.__dict__,
            stt=self._stt_info | {"state": self._scheduler.state},
            partial_interval_ms=round(self._partial_interval * 1000),
            limits={"max_frame_bytes": MAX_FRAME_BYTES, "max_queued_ms": MAX_QUEUED_MS, "max_session_s": self._max_session_s},
            diarization=self._diar_info,
            cue=None if self.cue is None else self.cue.snapshot() | {"available": self.cue.llm is not None},
        )
        self._processor = asyncio.create_task(self._run_processor())
        self._status = asyncio.create_task(self._run_status())

    async def stop(self, reason: str) -> None:
        """Explicit stop: process everything received, flush the open utterance, wait for its final, report."""
        if self.stop_reason is not None:
            await self._wait_stopped()
            return
        self.stop_reason = reason
        try:
            await self._inbound.put(None)
            if self._processor is not None:
                await asyncio.gather(self._processor, return_exceptions=True)
            await self._flush_and_close(notify=True)
        finally:
            self._stopped.set()

    async def abort(self, reason: str) -> None:
        """Connection lost: stop processing new audio, still commit the utterance in progress (not sent)."""
        if self.stop_reason is not None:
            await self._wait_stopped()
            return
        self.stop_reason = reason
        self.closed = True
        try:
            # Drop queued audio, then let the processor finish its current batch. (Cancelling it would not stop a
            # VAD batch already running in its worker thread, which would then race with the flush below.)
            while not self._inbound.empty():
                self._inbound.get_nowait()
            self._queued_samples = 0
            await self._inbound.put(None)
            if self._processor is not None:
                await asyncio.gather(self._processor, return_exceptions=True)
            await self._flush_and_close(notify=False)
        finally:
            self._stopped.set()

    async def _wait_stopped(self) -> None:
        """A stop is already running (e.g. the max-duration stop when the client disconnects): wait until its final
        utterance is committed and the session is recorded as ended, so callers never close the cue session or the
        store underneath it. Bounded by the flush's own waits."""
        try:
            await asyncio.wait_for(self._stopped.wait(), STOP_WAIT_S)
        except TimeoutError:
            log.warning("session %s: stop still running after %d s", self.id, STOP_WAIT_S)

    async def _flush_and_close(self, notify: bool) -> None:
        if self._status is not None:
            self._status.cancel()
        self._scheduler.drop_partials(self.id)
        end = await asyncio.to_thread(self._segmenter.flush)
        if end is not None:
            await self._handle_marks([_Mark(end, self.last_seq or 0, time.monotonic())])
        if self.diarizer is not None:  # end of stream: the worker diarizes the remaining audio, then frees the state
            await self.diarizer.close(flush=True)
        if self._final_tasks:
            await asyncio.wait(set(self._final_tasks), timeout=FINAL_WAIT_S)
        if self._diar_sender is not None:
            await asyncio.gather(self._diar_sender, return_exceptions=True)
        metrics = self.metrics()
        if notify:
            await self.send("session.stopped", reason=self.stop_reason, utterances=self.finalized, audio_ms=samples_to_ms(self.samples_received), metrics=metrics)
        self.closed = True
        if self._store is not None:
            await asyncio.to_thread(self._store.end_session, self.id, utc_now_iso(), self.stop_reason or "unknown", metrics)

    # ---------------------------------------------------------------- control + audio input (from the receiver)

    def configure(self, language: str | None, vad: VadParams | None) -> dict:
        if language is not None:
            self.language = language
        if vad is not None:
            self._pending_vad = _merge_vad(self.vad_config, vad)
            self.vad_config = self._pending_vad
        return {"language": self.language, "vad": self.vad_config.__dict__}

    def enqueue_frame(self, data: bytes) -> str | None:
        """Validates and queues one binary frame. Returns an error code for invalid frames. Never blocks."""
        now = time.monotonic()
        if self.stop_reason is not None:
            return None
        payload = len(data) - FRAME_HEADER_BYTES
        if len(data) > MAX_FRAME_BYTES or payload <= 0 or payload % 2:
            self.invalid_frames += 1
            return "invalid_frame"
        (seq,) = struct.unpack_from("<I", data)
        if self.last_seq is not None:
            if seq <= self.last_seq:
                self.invalid_frames += 1
                return "frame_out_of_order"
            self.dropped_frames += seq - self.last_seq - 1
        self.last_seq = seq
        if self._last_arrival is not None:
            interval = (now - self._last_arrival) * 1000
            self.frame_interval_ms = interval if self.frame_interval_ms is None else 0.9 * self.frame_interval_ms + 0.1 * interval
        self._last_arrival = now
        samples = payload // 2
        if samples_to_ms(self._queued_samples + samples) > MAX_QUEUED_MS:
            self.overruns += 1
            return None
        self._queued_samples += samples
        self.frames += 1
        self.samples_received += samples
        self._inbound.put_nowait(_Frame(seq, data[FRAME_HEADER_BYTES:], now))
        return None

    # ---------------------------------------------------------------- processing

    async def _run_processor(self) -> None:
        first = True
        while True:
            frame = await self._inbound.get()
            if frame is None:
                return
            batch = [frame]
            while not self._inbound.empty() and len(batch) < 50:
                nxt = self._inbound.get_nowait()
                if nxt is None:
                    self._inbound.put_nowait(None)  # keep the stop marker for the outer loop
                    break
                batch.append(nxt)
            self._queued_samples -= sum(len(f.pcm) // 2 for f in batch)
            if self.diarizer is not None:
                self.diarizer.feed(b"".join(f.pcm for f in batch))
            if first:
                first = False
                await self.send("audio.status", state="started")
            want_snapshot = self._partial_due()
            vad, self._pending_vad = self._pending_vad, None  # taken on the loop: a config sent meanwhile is never lost
            marks, snapshot = await asyncio.to_thread(self._process_batch, batch, want_snapshot, vad)
            await self._handle_marks(marks)
            if snapshot is not None and self._current is not None:
                self._start_partial(self._current, snapshot, batch[-1].seq)

    def _process_batch(self, batch: list[_Frame], want_snapshot: bool, vad: VadConfig | None = None) -> tuple[list[_Mark], np.ndarray | None]:
        """Worker thread: decode PCM, run VAD per 32 ms window, segment. Touches only this session's state."""
        if vad is not None:  # new VAD settings apply from this batch on
            self._segmenter.update_config(vad)
        marks: list[_Mark] = []
        started = time.perf_counter()
        windows = 0
        for frame in batch:
            pcm = np.frombuffer(frame.pcm, dtype="<i2").astype(np.float32) / 32768.0
            audio = np.concatenate([self._leftover, pcm]) if len(self._leftover) else pcm
            usable = len(audio) - len(audio) % WINDOW_SAMPLES
            for i in range(0, usable, WINDOW_SAMPLES):
                window = audio[i : i + WINDOW_SAMPLES]
                self.vad_prob = self._vad_model(window)
                for event in self._segmenter.process(window, self.vad_prob):
                    marks.append(_Mark(event, frame.seq, frame.received))
                windows += 1
            self._leftover = audio[usable:].copy()
        if windows:
            per_window = (time.perf_counter() - started) * 1000 / windows
            self.vad_ms_per_window = per_window if self.vad_ms_per_window is None else 0.8 * self.vad_ms_per_window + 0.2 * per_window
        snapshot = None
        if want_snapshot:
            current = self._segmenter.current_audio()
            if current is not None and samples_to_ms(len(current[1])) >= MIN_PARTIAL_MS:
                snapshot = current[1]
        return marks, snapshot

    async def _handle_marks(self, marks: list[_Mark]) -> None:
        for mark in marks:
            ev = mark.event
            if isinstance(ev, SpeechStart):
                utt = _Utterance(f"utt_{ev.index + 1:04d}", ev.start_sample)
                self._utterances[ev.index] = utt
                self._current = utt
                self._last_partial_at = time.monotonic()
                await self.send("vad.speech_start", utterance_id=utt.id, start_ms=samples_to_ms(ev.start_sample))
            else:
                utt = self._utterances.pop(ev.index)
                utt.ended = True
                if self._current is utt:
                    self._current = None
                await self.send(
                    "vad.speech_end",
                    utterance_id=utt.id,
                    start_ms=samples_to_ms(ev.start_sample),
                    end_ms=samples_to_ms(ev.end_sample),
                    reason=ev.reason,
                    decision_delay_ms=samples_to_ms(ev.decided_sample - ev.end_sample),
                    trigger_seq=mark.seq,
                )
                task = asyncio.create_task(self._finalize(utt, ev, mark))
                self._final_tasks.add(task)
                task.add_done_callback(self._final_tasks.discard)

    # ---------------------------------------------------------------- partial / final transcripts

    def _partial_due(self) -> bool:
        return (
            self._current is not None
            and time.monotonic() - self._last_partial_at >= self._partial_interval
            and (self._partial_task is None or self._partial_task.done())
        )

    def _start_partial(self, utt: _Utterance, audio: np.ndarray, audio_seq: int) -> None:
        self._last_partial_at = time.monotonic()
        self._partial_task = asyncio.create_task(self._partial(utt, audio, audio_seq))

    async def _partial(self, utt: _Utterance, audio: np.ndarray, audio_seq: int) -> None:
        submitted = time.monotonic()
        future = self._scheduler.submit("partial", self.id, audio, self._lang(), is_stale=lambda: utt.ended or self.closed)
        try:
            outcome: SttOutcome | None = await future
        except (SttUnavailable, SttOverloaded):
            return
        except Exception:
            return
        # Provisional only: never sent once the utterance has ended (its final supersedes it)
        if outcome is None or utt.ended or self.closed or not outcome.result.text:
            return
        utt.partial_revision += 1
        speaker = self._partial_speaker(utt.start_sample, utt.start_sample + len(audio))
        await self.send(
            "transcript.partial",
            **speaker,
            utterance_id=utt.id,
            revision=utt.partial_revision,
            text=outcome.result.text,
            language=outcome.result.language,
            start_ms=samples_to_ms(utt.start_sample),
            end_ms=samples_to_ms(utt.start_sample + len(audio)),
            audio_seq=audio_seq,
            stt_ms=outcome.stt_ms,
            queue_ms=outcome.queue_ms,
            latency_ms=round((time.monotonic() - submitted) * 1000),
        )

    async def _finalize(self, utt: _Utterance, end: SpeechEnd, mark: _Mark) -> None:
        future = self._scheduler.submit("final", self.id, end.audio, self._lang())
        try:
            outcome: SttOutcome = await future
        except (SttUnavailable, SttOverloaded) as exc:
            code = "stt_unavailable" if isinstance(exc, SttUnavailable) else "stt_overloaded"
            await self.error(code, "음성 인식을 할 수 없어 이 발화를 건너뛰었어요.", fatal=False)
            await self.send("transcript.empty", utterance_id=utt.id, reason=code)
            return
        except Exception as exc:
            await self.error("stt_failed", type(exc).__name__, fatal=False)
            await self.send("transcript.empty", utterance_id=utt.id, reason="stt_failed")
            return
        result = outcome.result
        if not result.text:
            self.empty_finals += 1
            await self.send("transcript.empty", utterance_id=utt.id, reason="no_speech", stt_ms=outcome.stt_ms)
            return
        if utt.committed:  # exactly once
            return
        utt.committed = True
        speaker: dict[str, Any] = {}
        attribution: Attribution | None = None
        if self.diarizer is not None:  # best available speaker evidence: wait (bounded) for the timeline to cover it
            waited = await self.diarizer.wait_covered(end.end_sample, self._diar_final_wait_s)
            attribution = self.diarizer.attribute(end.start_sample, end.end_sample)
            speaker = attribution.fields() | {"diar_wait_ms": waited}
        self.finalized += 1
        latency_ms = round((time.monotonic() - mark.received) * 1000)
        self.final_latencies.append(latency_ms)
        self.stt_final_ms.append(outcome.stt_ms)
        event = UtteranceEvent(
            session_id=self.id,
            utterance_id=utt.id,
            text=result.text,
            language=result.language,
            source="asr",
            audio_start_ms=samples_to_ms(end.start_sample),
            audio_end_ms=samples_to_ms(end.end_sample),
            speaker=attribution.speaker_id if attribution else None,
            speaker_status=attribution.status if attribution else None,
            speaker_confidence=attribution.confidence if attribution else None,
            speaker_reason=attribution.reason if attribution else None,
        )
        await self.send(
            "transcript.final",
            utterance_id=utt.id,
            text=result.text,
            language=result.language,
            language_probability=result.language_probability,
            start_ms=event.audio_start_ms,
            end_ms=event.audio_end_ms,
            audio_start_ms=event.audio_start_ms,
            audio_end_ms=event.audio_end_ms,
            **speaker,
            end_reason=end.reason,
            trigger_seq=mark.seq,
            stt_ms=outcome.stt_ms,
            queue_ms=outcome.queue_ms,
            latency_ms=latency_ms,
            event_time=event.event_time.isoformat(),
        )
        if self._store is not None:
            await asyncio.to_thread(
                self._store.add_utterance, event, language_probability=result.language_probability, end_reason=end.reason,
                stt_ms=outcome.stt_ms, queue_ms=outcome.queue_ms, latency_ms=latency_ms, model=self._stt_info.get("model"),
                speaker=speaker or None,
            )
        if self.diarizer is not None and attribution is not None:  # later evidence may still improve it -> speaker.revised
            self.diarizer.track(utt.id, end.start_sample, end.end_sample, attribution, mark.received)
        self._bus.publish(event)

    def _partial_speaker(self, start_sample: int, end_sample: int) -> dict[str, Any]:
        """Speaker evidence so far for a partial: never "confirmed" (the utterance is still open)."""
        if self.diarizer is None:
            return {}
        a = self.diarizer.attribute(start_sample, end_sample)
        status = "provisional" if a.status == "confirmed" else a.status
        return {"speaker_id": a.speaker_id, "speaker_status": status, "speaker_confidence": a.confidence, "speaker_reason": a.reason}

    # ---------------------------------------------------------------- diarization events (ordered)

    def _queue_diar_event(self, type_: str, fields: dict) -> None:
        """Called synchronously from worker callbacks; events are sent (and revisions stored) in order."""
        self._diar_events.append((type_, fields))
        if self._diar_sender is None or self._diar_sender.done():
            self._diar_sender = asyncio.create_task(self._send_diar_events())

    async def _send_diar_events(self) -> None:
        while self._diar_events:
            type_, fields = self._diar_events.pop(0)
            if type_ == "speaker.revised":
                prev = fields["previous"]
                if self._store is not None:
                    await asyncio.to_thread(
                        self._store.revise_speaker, self.id, fields["utterance_id"], utc_now_iso(), fields["speaker_id"],
                        fields["speaker_status"], fields.get("speaker_reason"), fields.get("label_latency_ms"),
                    )
                self._bus.publish_revision(SpeakerRevisionEvent(
                    session_id=self.id, utterance_id=fields["utterance_id"], kind="model", previous_speaker=prev["speaker_id"],
                    previous_status=prev["speaker_status"], speaker=fields["speaker_id"], status=fields["speaker_status"],
                ))
            elif type_ == "diarization.status":
                await self.error(fields.get("reason") or "diarization_failed", "자동 화자 구분을 계속할 수 없어 이후 화자는 '미확인'으로 표시돼요.", fatal=False)
            await self.send(type_, **fields)

    def _lang(self) -> str | None:
        return None if self.language == "auto" else self.language

    # ---------------------------------------------------------------- status + events

    async def _run_status(self) -> None:
        while True:
            await asyncio.sleep(STATUS_INTERVAL_S)
            if time.monotonic() - self.started_mono > self._max_session_s:
                await self.error("max_session_duration", "최대 세션 시간에 도달해 녹음을 멈췄어요.", fatal=False)
                self._stop_task = asyncio.create_task(self.stop("max_session_duration"))
                return
            await self.send("audio.status", state="streaming" if self.frames else "waiting", **self.metrics())

    def metrics(self) -> dict[str, Any]:
        queued_ms = samples_to_ms(max(self._queued_samples, 0))
        utterance_ms = samples_to_ms(self._segmenter.utterance_samples)
        s = self._scheduler
        return {
            "frames": self.frames,
            "audio_ms": samples_to_ms(self.samples_received),
            "dropped_frames": self.dropped_frames,
            "overruns": self.overruns,
            "invalid_frames": self.invalid_frames,
            "frame_interval_ms": None if self.frame_interval_ms is None else round(self.frame_interval_ms, 1),
            "queue_frames": self._inbound.qsize(),
            "queue_ms": queued_ms,
            "buffer_ms": queued_ms + utterance_ms + samples_to_ms(len(self._leftover)),
            "utterance_ms": utterance_ms,
            "vad_state": "speech" if self._segmenter.in_speech else "silence",
            "vad_prob": round(self.vad_prob, 3),
            "vad_ms_per_window": None if self.vad_ms_per_window is None else round(self.vad_ms_per_window, 3),
            "finalized": self.finalized,
            "empty_finals": self.empty_finals,
            "final_latency_ms_avg": round(sum(self.final_latencies) / len(self.final_latencies)) if self.final_latencies else None,
            "stt_final_ms_avg": round(sum(self.stt_final_ms) / len(self.stt_final_ms)) if self.stt_final_ms else None,
            "stt_state": s.state,
            "stt_pending": s.pending,
            "stt_busy": s.busy,
            "stt_last_final_ms": s.last_stt_ms["final"],
            "stt_last_partial_ms": s.last_stt_ms["partial"],
            "stt_skipped_partials": s.skipped_partials,
            "diar": None if self.diarizer is None else self.diarizer.metrics(),
        }

    async def error(self, code: str, message: str, fatal: bool) -> None:
        """Errors carry a code and a fixed user-facing message only: never audio, transcripts or secrets."""
        log.warning("voice session error: %s", code)
        if self._store is not None:
            await asyncio.to_thread(self._store.add_error, self.id, utc_now_iso(), code, None)
        await self.send("session.error", code=code, message=message, fatal=fatal)

    async def send(self, type_: str, **fields: Any) -> None:
        if self.closed:
            return
        self._event_seq += 1
        try:
            await self._send_raw(
                {"type": type_, "protocol": PROTOCOL_VERSION, "session_id": self.id, "event_seq": self._event_seq, "server_time": utc_now_iso(), **fields}
            )
        except Exception:  # connection gone; the receiver will notice and abort
            self.closed = True


def _merge_vad(base: VadConfig, params: VadParams) -> VadConfig:
    values = {k: v for k, v in params.model_dump().items() if v is not None}
    return VadConfig(**{**base.__dict__, **values})
