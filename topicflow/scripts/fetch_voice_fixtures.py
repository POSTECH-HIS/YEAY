"""Download a few public Korean/English speech clips for the Live Voice STT integration tests.

Run with the backend venv (PyAV decodes FLAC):
    cd topicflow/backend && .venv/bin/python ../scripts/fetch_voice_fixtures.py

Writes 16 kHz mono PCM16 WAV files + manifest.json (reference transcripts) to backend/tests/fixtures/voice/
(git-ignored; nothing is committed). Sources, both CC-BY 4.0:
  * Korean:  Google FLEURS (ko_kr, test split)          https://huggingface.co/datasets/google/fleurs
  * English: LibriSpeech dummy (clean, validation)      https://huggingface.co/datasets/hf-internal-testing/librispeech_asr_dummy
"""

import io
import json
import sys
import urllib.request
import wave
from pathlib import Path

import numpy as np
from faster_whisper.audio import decode_audio

OUT = Path(__file__).resolve().parents[1] / "backend" / "tests" / "fixtures" / "voice"
ROWS = "https://datasets-server.huggingface.co/rows?dataset={ds}&config={cfg}&split={split}&offset=0&length={n}"
SOURCES = [
    ("ko", "google/fleurs", "ko_kr", "test", "transcription"),
    ("en", "hf-internal-testing/librispeech_asr_dummy", "clean", "validation", "text"),
]
PER_LANGUAGE = 3


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as resp:  # noqa: S310 (fixed https URLs)
        return resp.read()


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = []
    for lang, ds, cfg, split, text_key in SOURCES:
        rows = json.loads(fetch(ROWS.format(ds=ds, cfg=cfg, split=split, n=PER_LANGUAGE)))["rows"]
        for i, r in enumerate(rows):
            row = r["row"]
            audio = row["audio"][0] if isinstance(row["audio"], list) else row["audio"]
            samples = decode_audio(io.BytesIO(fetch(audio["src"])), sampling_rate=16000)
            name = f"{lang}_{i + 1}.wav"
            with wave.open(str(OUT / name), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(16000)
                w.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
            manifest.append({"file": name, "language": lang, "reference": row[text_key], "seconds": round(len(samples) / 16000, 2), "source": ds})
            print(f"{name}: {len(samples) / 16000:.1f}s")
    (OUT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
