"""Voice activity detection: streaming Silero VAD + an utterance segmenter.

SileroVad runs the Silero VAD v6 ONNX model that ships with faster-whisper on the CPU (onnxruntime), one 32 ms
window at a time, carrying the LSTM state and the 64-sample context between calls. This gives exactly the same
probabilities as faster-whisper's batch VAD, without torch.

VadSegmenter turns per-window speech probabilities into utterances. It is pure Python/numpy (no model), so its
state transitions are unit-tested with scripted probabilities. faster-whisper's own vad_filter is NOT used on
segments produced here (see stt.py): segmentation is decided once, by this module.
"""

import math
import os
from collections import deque
from dataclasses import dataclass, field
from typing import Literal

import numpy as np

from .protocol import SAMPLE_RATE

WINDOW_SAMPLES = 512  # Silero VAD window at 16 kHz (32 ms)
WINDOW_MS = WINDOW_SAMPLES * 1000 // SAMPLE_RATE
CONTEXT_SAMPLES = 64
SOFT_SPLIT_MS = 2000  # within this distance of the max duration, end at the first non-speech window


class SileroVad:
    """Stateful streaming Silero VAD. One instance per audio stream (state must never be shared)."""

    def __init__(self, model_path: str | None = None):
        import onnxruntime

        if model_path is None:
            import faster_whisper

            model_path = os.path.join(os.path.dirname(faster_whisper.__file__), "assets", "silero_vad_v6.onnx")
        opts = onnxruntime.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        opts.log_severity_level = 4
        self._session = onnxruntime.InferenceSession(model_path, providers=["CPUExecutionProvider"], sess_options=opts)
        self.reset()

    def reset(self) -> None:
        self._h = np.zeros((1, 1, 128), dtype=np.float32)
        self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, CONTEXT_SAMPLES), dtype=np.float32)

    def __call__(self, window: np.ndarray) -> float:
        """window: float32, WINDOW_SAMPLES samples in [-1, 1]. Returns the speech probability."""
        frame = window.reshape(1, WINDOW_SAMPLES).astype(np.float32, copy=False)
        out, self._h, self._c = self._session.run(
            None, {"input": np.concatenate([self._context, frame], axis=1), "h": self._h, "c": self._c}
        )
        self._context = frame[:, -CONTEXT_SAMPLES:]
        return float(np.ravel(out)[0])


@dataclass
class VadConfig:
    threshold: float = 0.5
    min_speech_ms: int = 250
    min_silence_ms: int = 600
    speech_pad_ms: int = 300
    max_utterance_ms: int = 15000

    @property
    def neg_threshold(self) -> float:
        # Hysteresis as in Silero's reference implementation: once in speech, only clearly lower
        # probabilities count as silence.
        return max(self.threshold - 0.15, 0.01)


EndReason = Literal["silence", "max_duration", "stop"]


@dataclass
class SpeechStart:
    index: int  # utterance number within the stream (0, 1, 2, ...)
    start_sample: int


@dataclass
class SpeechEnd:
    index: int
    start_sample: int
    end_sample: int
    reason: EndReason
    decided_sample: int  # stream position when the end was decided (end_sample <= decided_sample)
    audio: np.ndarray = field(repr=False)  # float32, start_sample..end_sample


def _windows(ms: int) -> int:
    return max(1, math.ceil(ms / WINDOW_MS))


class VadSegmenter:
    """Speech/silence state machine over fixed 32 ms windows.

    * Onset: min_speech_ms of consecutive windows >= threshold. The utterance then starts up to speech_pad_ms
      before the first speech window (pre-roll), so word onsets are not clipped.
    * Offset: min_silence_ms of consecutive windows < neg_threshold. The utterance keeps speech_pad_ms of audio
      after the last speech window; the rest of the silence becomes pre-roll for the next utterance.
    * Long speech: in the last SOFT_SPLIT_MS (at most a quarter) before max_utterance_ms, the utterance ends at
      the first window below threshold, like a normal end. At max_utterance_ms it is cut hard and speech
      continues in a new utterance without a gap (no audio dropped or duplicated).

    Memory is bounded: pre-roll is at most (speech_pad + min_speech) and an utterance at most max_utterance_ms.
    """

    def __init__(self, config: VadConfig | None = None):
        self.config = config or VadConfig()
        self.samples_seen = 0
        self.in_speech = False
        self._index = 0
        self._preroll: deque[np.ndarray] = deque()
        self._onset_run = 0
        self._utterance: list[np.ndarray] = []
        self._utt_start = 0
        self._last_voice_end = 0  # sample position just after the last window counted as speech
        self._silence_run = 0
        self._apply_config()

    def _apply_config(self) -> None:
        c = self.config
        self._min_speech_w = _windows(c.min_speech_ms)
        self._min_silence_w = _windows(c.min_silence_ms)
        self._pad_w = c.speech_pad_ms // WINDOW_MS
        self._max_w = max(1, c.max_utterance_ms // WINDOW_MS)  # never longer than the limit
        self._soft_w = max(self._min_speech_w, self._max_w - _windows(min(SOFT_SPLIT_MS, c.max_utterance_ms // 4)))
        self._preroll = deque(self._preroll, maxlen=self._pad_w + self._min_speech_w)

    def update_config(self, config: VadConfig) -> None:
        """Takes effect from the next window; an utterance in progress keeps its audio."""
        self.config = config
        self._apply_config()

    @property
    def utterance_samples(self) -> int:
        return sum(len(w) for w in self._utterance) if self.in_speech else 0

    def current_audio(self) -> tuple[int, np.ndarray] | None:
        """Start sample and audio of the utterance in progress (for partial transcripts)."""
        if not self.in_speech or not self._utterance:
            return None
        return self._utt_start, np.concatenate(self._utterance)

    def process(self, window: np.ndarray, prob: float) -> list[SpeechStart | SpeechEnd]:
        """Feed one WINDOW_SAMPLES float32 window and its speech probability."""
        c = self.config
        events: list[SpeechStart | SpeechEnd] = []
        self.samples_seen += len(window)

        if not self.in_speech:
            self._preroll.append(window)
            self._onset_run = self._onset_run + 1 if prob >= c.threshold else 0
            if self._onset_run >= self._min_speech_w:
                self._utterance = list(self._preroll)
                self._preroll.clear()
                self._start(self.samples_seen - sum(len(w) for w in self._utterance), events)
                self._last_voice_end = self.samples_seen
            return events

        self._utterance.append(window)
        if prob >= c.neg_threshold:
            self._silence_run = 0
            self._last_voice_end = self.samples_seen
        else:
            self._silence_run += 1

        n = len(self._utterance)
        if self._silence_run >= self._min_silence_w:
            events.append(self._end_at_silence("silence"))
        elif n >= self._soft_w and prob < c.threshold:
            events.append(self._end_at_silence("max_duration"))  # close to the limit: end at this pause
        elif n >= self._max_w:
            # Hard cut; the next utterance continues immediately (no audio is dropped).
            events.append(self._end_all("max_duration"))
            self.in_speech = True
            self._start(self.samples_seen, events)
            self._last_voice_end = self.samples_seen
        return events

    def flush(self) -> SpeechEnd | None:
        """End the utterance in progress (explicit stop / disconnect). Short pending onsets are discarded."""
        self._onset_run = 0
        if not self.in_speech:
            return None
        return self._end_at_silence("stop")

    # ---- internals ----

    def _start(self, start_sample: int, events: list) -> None:
        self.in_speech = True
        self._utt_start = start_sample
        self._silence_run = 0
        self._onset_run = 0
        events.append(SpeechStart(self._index, start_sample))

    def _end_at_silence(self, reason: EndReason) -> SpeechEnd:
        audio = np.concatenate(self._utterance) if self._utterance else np.zeros(0, np.float32)
        keep = min(len(audio), self._last_voice_end - self._utt_start + self._pad_w * WINDOW_SAMPLES)
        tail = audio[keep:]
        end = self._finish(audio[:keep], reason)
        # Trailing silence beyond the padding becomes pre-roll for the next utterance.
        for i in range(0, len(tail) - len(tail) % WINDOW_SAMPLES, WINDOW_SAMPLES):
            self._preroll.append(tail[i : i + WINDOW_SAMPLES])
        return end

    def _end_all(self, reason: EndReason) -> SpeechEnd:
        return self._finish(np.concatenate(self._utterance), reason)

    def _finish(self, audio: np.ndarray, reason: EndReason) -> SpeechEnd:
        end = SpeechEnd(self._index, self._utt_start, self._utt_start + len(audio), reason, self.samples_seen, audio)
        self._index += 1
        self.in_speech = False
        self._utterance = []
        self._silence_run = 0
        return end
