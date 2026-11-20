"""Local speech recognition with faster-whisper (CTranslate2), loaded once and reused for every request.

faster-whisper decodes a whole audio buffer per call; it has no native streaming decoder. "Live" output is
produced by the caller (session.py) re-transcribing the growing utterance buffer at a controlled interval
(provisional partials) and once more when VAD closes the utterance (committed final).

Segmentation is done by our own Silero VAD (vad.py), so faster-whisper's internal vad_filter is disabled here:
running both would cut already-segmented speech a second time with different parameters.
"""

import ctypes
import glob
import logging
import os
import re
import sys
import time
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from .protocol import SAMPLE_RATE

log = logging.getLogger("topicflow.voice")
logging.getLogger("faster_whisper").setLevel(logging.WARNING)  # it logs every inference at INFO

# Whisper can loop on short or noisy audio ("A B A B ..."). Generated tokens are capped by audio length
# (fast speech is ~10 tokens/s even for Korean), and segments whose text compresses too well are dropped.
MAX_TOKENS_PER_SECOND = 15
MAX_COMPRESSION_RATIO = 2.4  # Whisper's own repetition threshold
# The conversation is recognised as Korean, English or a mix of the two only (user requirement, 2026-11-20).
ALLOWED_LANGUAGES = ("ko", "en")
_HANGUL = re.compile(r"[\uac00-\ud7a3\u3131-\u318e]")
_LATIN = re.compile(r"[A-Za-z]")
_LETTER = re.compile(r"[^\W\d_]", re.UNICODE)


def allowed_language(detected: str | None, probs: list | None) -> str:
    """Korean or English: the detected language when it is one of them, else whichever of the two scored higher
    (Korean when neither appears: the project is Korean first)."""
    if detected in ALLOWED_LANGUAGES:
        return detected  # type: ignore[return-value]
    scores = {lang: p for lang, p in (probs or []) if lang in ALLOWED_LANGUAGES}
    return max(scores, key=scores.get) if scores else "ko"


def outside_script_share(text: str) -> float:
    """Share of letters that are neither Hangul nor Latin (kana, hanzi, Cyrillic, ...): a Korean/English-only
    conversation gives ~0; a high share means the decoder drifted into another language."""
    letters = _LETTER.findall(text)
    if not letters:
        return 0.0
    ok = sum(1 for ch in letters if _HANGUL.match(ch) or _LATIN.match(ch))
    return 1 - ok / len(letters)

# Whisper is known to "hear" these outros in noise. Dropped only when they are the WHOLE utterance.
_HALLUCINATIONS = {
    "시청해주셔서감사합니다",
    "구독과좋아요부탁드립니다",
    "thankyouforwatching",
    "thanksforwatching",
}


@dataclass
class SttResult:
    text: str
    language: str | None
    language_probability: float | None
    dropped_segments: int = 0  # segments removed as probable non-speech


@dataclass
class _Decoded:
    text: str
    language: str | None
    language_probability: float | None
    dropped_segments: int
    all_probs: list


class SttEngine(Protocol):
    name: str
    device: str

    def load(self) -> None: ...

    def transcribe(self, audio: np.ndarray, language: str | None, final: bool) -> SttResult: ...


def trim_tail_repetition(text: str) -> str:
    """'A B C C C' -> 'A B C'; also handles a cut-off last repeat ('… 사용하여 사용하여 사용').

    Used for provisional partials only: greedy decoding of a buffer that ends mid-word tends to loop at the end.
    """
    words = text.split()
    for start in range(len(words)):
        tail = words[start:]
        for n in (1, 2, 3):
            unit = tail[:n]
            if len(tail) < 2 * n:
                break
            expected = [unit[i % n] for i in range(len(tail))]
            # every word repeats the unit; the very last one may be cut off (a prefix of the expected word)
            if tail[:-1] == expected[:-1] and expected[-1].startswith(tail[-1]) and len(tail) >= 2 * n + (tail[-1] != expected[-1]):
                return " ".join(words[: start + n])
    return text


def is_hallucination(text: str) -> bool:
    return re.sub(r"[\s\W_]+", "", text).lower() in _HALLUCINATIONS


def _preload_pip_cuda_libs() -> None:
    """Make CUDA libraries from the nvidia-* pip wheels (requirements-cuda.txt) visible to CTranslate2.

    The server has an NVIDIA driver but no system CUDA toolkit/cuDNN; loading the wheels' shared libraries
    with RTLD_GLOBAL before the first model load avoids having to set LD_LIBRARY_PATH.
    """
    base = os.path.join(sys.prefix, "lib", f"python{sys.version_info.major}.{sys.version_info.minor}", "site-packages", "nvidia")
    for pattern in ("cublas/lib/libcublasLt.so.*", "cublas/lib/libcublas.so.*", "cudnn/lib/libcudnn*.so.*"):
        for path in sorted(glob.glob(os.path.join(base, pattern))):
            try:
                ctypes.CDLL(path, mode=ctypes.RTLD_GLOBAL)
            except OSError:
                pass


class FasterWhisperEngine:
    def __init__(self, model: str, device: str = "cuda", device_index: int = 0, compute_type: str = "float16", beam_size: int = 5):
        self.model_name = model
        self.device_kind = device
        self.device_index = device_index
        self.compute_type = compute_type
        self.beam_size = beam_size
        self._model = None
        self.load_ms: int | None = None

    @property
    def name(self) -> str:
        return f"faster-whisper/{self.model_name} ({self.compute_type})"

    @property
    def device(self) -> str:
        return f"{self.device_kind}:{self.device_index}" if self.device_kind == "cuda" else self.device_kind

    def load(self) -> None:
        from faster_whisper import WhisperModel

        if self.device_kind == "cuda":
            _preload_pip_cuda_libs()
        start = time.perf_counter()
        kwargs = dict(device=self.device_kind, device_index=self.device_index, compute_type=self.compute_type)
        try:  # cached model: no network request at startup
            self._model = WhisperModel(self.model_name, local_files_only=True, **kwargs)
        except Exception:  # first run: download from Hugging Face (model weights only)
            self._model = WhisperModel(self.model_name, **kwargs)
        self.load_ms = round((time.perf_counter() - start) * 1000)

    def transcribe(self, audio: np.ndarray, language: str | None, final: bool) -> SttResult:
        """language None = automatic, limited to Korean / English: when Whisper detects another language, the
        utterance is decoded again as the more likely of the two (code-switched Korean+English stays one utterance)."""
        assert self._model is not None, "model not loaded"
        if language is not None and language not in ALLOWED_LANGUAGES:
            language = None
        result = self._decode(audio, language, final)
        if language is None and result.language not in ALLOWED_LANGUAGES:
            result = self._decode(audio, allowed_language(result.language, result.all_probs), final)
        if outside_script_share(result.text) > 0.3:  # still mostly another script: not Korean/English speech
            result = SttResult(text="", language=result.language, language_probability=result.language_probability,
                               dropped_segments=result.dropped_segments + 1)
        return SttResult(text=result.text, language=result.language, language_probability=result.language_probability,
                         dropped_segments=result.dropped_segments)

    def _decode(self, audio: np.ndarray, language: str | None, final: bool) -> "_Decoded":
        seconds = len(audio) / SAMPLE_RATE
        segments, info = self._model.transcribe(
            audio.astype(np.float32, copy=False),
            language=language,
            task="transcribe",
            beam_size=self.beam_size if final else 1,
            temperature=[0.0, 0.2, 0.4] if final else 0.0,
            vad_filter=False,  # segmentation already done by our Silero VAD
            condition_on_previous_text=False,  # each utterance is independent; avoids repetition loops
            without_timestamps=True,
            max_new_tokens=int(seconds * MAX_TOKENS_PER_SECOND) + 10,
        )
        kept, dropped = [], 0
        for seg in segments:
            # Whisper's own silence heuristic, applied per segment
            if seg.no_speech_prob > 0.6 and seg.avg_logprob < -1.0:
                dropped += 1
                continue
            if seg.compression_ratio > MAX_COMPRESSION_RATIO:  # repetition loop
                dropped += 1
                continue
            kept.append(seg.text.strip())
        text = " ".join(t for t in kept if t).strip()
        if not final:
            text = trim_tail_repetition(text)
        if is_hallucination(text):
            text, dropped = "", dropped + 1
        return _Decoded(text=text, language=info.language, language_probability=round(info.language_probability, 3),
                        dropped_segments=dropped, all_probs=list(info.all_language_probs or []))

    def warmup(self) -> int:
        """One short inference so CUDA kernels/allocations happen before the first real utterance."""
        start = time.perf_counter()
        rng = np.random.default_rng(0)
        self.transcribe((rng.standard_normal(SAMPLE_RATE) * 0.01).astype(np.float32), "en", final=False)
        return round((time.perf_counter() - start) * 1000)
