"""Checks GPU speech recognition without a browser.

    cd backend
    .venv/bin/python -m app.voice.diagnose                          # settings from .env, fixtures from tests/fixtures/voice
    .venv/bin/python -m app.voice.diagnose --model large-v3-turbo --device-index 1 my.wav

Loads the model once (as the server does), warms it up, then for each 16 kHz mono WAV prints: inference time,
real-time factor, detected language, character error rate against the fixture manifest (when available) and
the number of utterances Silero VAD finds when the file is streamed in 32 ms windows. Ends with GPU memory.
"""

import argparse
import json
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np

from ..config import BACKEND_DIR, Settings
from .stt import FasterWhisperEngine
from .vad import WINDOW_SAMPLES, SileroVad, SpeechEnd, VadConfig, VadSegmenter

FIXTURES = BACKEND_DIR / "tests" / "fixtures" / "voice"


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        if w.getframerate() != 16000 or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise SystemExit(f"{path.name}: need 16 kHz mono PCM16 WAV")
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768.0


def cer(reference: str, hypothesis: str) -> float:
    """Character error rate on letters/digits only (case- and punctuation-insensitive)."""
    norm = lambda s: [c for c in s.lower() if c.isalnum()]  # noqa: E731
    r, h = norm(reference), norm(hypothesis)
    prev = list(range(len(h) + 1))
    for i, rc in enumerate(r, 1):
        cur = [i]
        for j, hc in enumerate(h, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (rc != hc)))
        prev = cur
    return prev[-1] / max(len(r), 1)


def vad_utterances(audio: np.ndarray, settings: Settings) -> int:
    s = settings
    vad = SileroVad()
    seg = VadSegmenter(VadConfig(s.vad_threshold, s.vad_min_speech_ms, s.vad_min_silence_ms, s.vad_speech_pad_ms, s.vad_max_utterance_ms))
    ends = 0
    for i in range(0, len(audio) - WINDOW_SAMPLES + 1, WINDOW_SAMPLES):
        window = audio[i : i + WINDOW_SAMPLES]
        ends += sum(isinstance(e, SpeechEnd) for e in seg.process(window, vad(window)))
    return ends + (seg.flush() is not None)


def gpu_memory(index: int) -> str:
    try:
        out = subprocess.run(
            ["nvidia-smi", f"--id={index}", "--query-gpu=memory.used,memory.total,utilization.gpu", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=10, check=True,
        )
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "nvidia-smi unavailable"


def main(argv: list[str] | None = None) -> int:
    settings = Settings.from_env()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="*", type=Path)
    ap.add_argument("--model", default=settings.stt_model)
    ap.add_argument("--device", default=settings.stt_device)
    ap.add_argument("--device-index", type=int, default=settings.stt_device_index)
    ap.add_argument("--compute-type", default=settings.stt_compute_type)
    ap.add_argument("--language", default=None, help="ko | en (default: auto-detect)")
    ap.add_argument("--json", action="store_true", help="print one JSON summary line")
    args = ap.parse_args(argv)

    manifest = {}
    if (FIXTURES / "manifest.json").is_file():
        manifest = {m["file"]: m for m in json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))}
    files = args.files or sorted(FIXTURES.glob("*.wav"))
    if not files:
        print("No audio. Run: .venv/bin/python ../scripts/fetch_voice_fixtures.py", file=sys.stderr)
        return 2

    engine = FasterWhisperEngine(args.model, args.device, args.device_index, args.compute_type, settings.stt_beam_size)
    print(f"model={args.model} device={engine.device} compute={args.compute_type} beam={settings.stt_beam_size}")
    engine.load()
    print(f"load {engine.load_ms} ms, warmup {engine.warmup()} ms")

    rows = []
    for path in files:
        audio = read_wav(path)
        seconds = len(audio) / 16000
        start = time.perf_counter()
        result = engine.transcribe(audio, args.language, final=True)
        final_ms = (time.perf_counter() - start) * 1000
        start = time.perf_counter()
        engine.transcribe(audio, args.language, final=False)
        partial_ms = (time.perf_counter() - start) * 1000
        ref = manifest.get(path.name, {}).get("reference")
        row = {
            "file": path.name,
            "seconds": round(seconds, 2),
            "final_ms": round(final_ms),
            "partial_ms": round(partial_ms),
            "rtf_final": round(final_ms / 1000 / seconds, 3),
            "language": result.language,
            "language_probability": result.language_probability,
            "cer": None if ref is None else round(cer(ref, result.text), 3),
            "vad_utterances": vad_utterances(audio, settings),
            "text": result.text,
        }
        rows.append(row)
        if not args.json:
            print(f"\n{path.name} ({seconds:.1f}s) final {row['final_ms']} ms (RTF {row['rtf_final']}), partial(greedy) {row['partial_ms']} ms,"
                  f" lang {row['language']} ({row['language_probability']}), CER {row['cer']}, VAD utterances {row['vad_utterances']}")
            print(f"  hyp: {result.text}")
            if ref:
                print(f"  ref: {ref}")
    memory = gpu_memory(args.device_index) if args.device == "cuda" else "cpu"
    if args.json:
        print(json.dumps({"model": args.model, "device": engine.device, "load_ms": engine.load_ms, "gpu": memory, "files": rows}, ensure_ascii=False))
    else:
        print(f"\nGPU {args.device_index} (used, total, util): {memory}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
