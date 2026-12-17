"""Builds the two-speaker diarization evaluation set (local only; written to backend/data/diar_eval/, git-ignored).

Run with the diarization environment (it has pyarrow + soundfile):

    cd backend && .venv-diar/bin/python -I ../scripts/fetch_diar_eval.py

Two kinds of material, both with ground-truth speaker segments (<name>.wav + <name>.json):

  ko_conv_*   Korean, CONSTRUCTED conversations: real utterances of two different speakers from Zeroth-Korean
              (CC BY 4.0, read speech, https://huggingface.co/datasets/kresnik/zeroth_korean) placed on one
              timeline with the patterns that matter for live diarization: alternation, the same speaker several
              times in a row, short fragments (first 0.4-0.8 s of speech of a sentence, a stand-in for "네"/"맞아요"),
              fast transitions, overlaps and one long silence. Real, distinct voices, but read speech, not
              spontaneous conversation, and both speakers were recorded on different microphones. Each clip is
              trimmed to its speech (energy, -35 dB), so reference segments do not include clip silence.
  vox_*       Real conversation: the first minutes of VoxConverse test recordings (CC BY 4.0,
              https://huggingface.co/datasets/diarizers-community/voxconverse) that have exactly two speakers.
              Mostly English; natural turn-taking, backchannels and overlaps.

Segment JSON: {"source", "license", "kind", "seconds", "segments": [{"speaker", "start", "end", "kind"}]}
(seconds; "kind" is turn | short | overlap for constructed audio, "ref" for VoxConverse).
"""

import io
import json
import random
import sys
import urllib.request
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import soundfile as sf

SR = 16000
OUT = Path(__file__).resolve().parent.parent / "backend" / "data" / "diar_eval"
ZEROTH = "https://huggingface.co/api/datasets/kresnik/zeroth_korean/parquet/default/test/0.parquet"
VOX = "https://huggingface.co/api/datasets/diarizers-community/voxconverse/parquet/default/test/0.parquet"
VOX_MAX_S = 300  # first 5 minutes of each recording
VOX_FILES = 3


def download(url: str, dest: Path) -> Path:
    if dest.is_file():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".part")
    print(f"downloading {url}", file=sys.stderr)
    with urllib.request.urlopen(url, timeout=120) as resp, open(tmp, "wb") as f:  # noqa: S310 (fixed https URLs)
        while chunk := resp.read(1 << 20):
            f.write(chunk)
    tmp.rename(dest)
    return dest


def decode(audio_bytes: bytes) -> np.ndarray:
    data, sr = sf.read(io.BytesIO(audio_bytes), dtype="float32", always_2d=True)
    data = data.mean(axis=1)
    if sr != SR:  # linear resampling is enough for these 16 kHz sources (safety net only)
        t = np.arange(int(len(data) * SR / sr)) * sr / SR
        data = np.interp(t, np.arange(len(data)), data).astype(np.float32)
    return data


def trim_silence(x: np.ndarray, floor_db: float = -35.0, pad_s: float = 0.05) -> np.ndarray:
    """Cut leading/trailing silence (Zeroth clips carry ~0.3-1 s of it), so reference segments mark speech only."""
    hop = SR // 50  # 20 ms
    n = len(x) // hop
    if n == 0:
        return x
    rms = np.sqrt(np.mean(x[: n * hop].reshape(n, hop) ** 2, axis=1) + 1e-12)
    db = 20 * np.log10(rms / rms.max())
    voiced = np.flatnonzero(db > floor_db)
    if len(voiced) == 0:
        return x
    pad = int(pad_s * SR)
    return x[max(0, voiced[0] * hop - pad) : min(len(x), (voiced[-1] + 1) * hop + pad)]


def normalize(x: np.ndarray, rms: float = 0.05) -> np.ndarray:
    cur = float(np.sqrt(np.mean(x**2))) or 1.0
    return np.clip(x * (rms / cur), -1, 1).astype(np.float32)


def write(name: str, audio: np.ndarray, meta: dict) -> None:
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2")
    sf.write(OUT / f"{name}.wav", pcm, SR, subtype="PCM_16")
    (OUT / f"{name}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    print(f"{name}: {len(audio) / SR:.0f} s, {len(meta['segments'])} segments", file=sys.stderr)


# ---------------------------------------------------------------- Korean, constructed


def korean_conversation(rng: random.Random, a: list[np.ndarray], b: list[np.ndarray], target_s: float,
                        texts: dict[str, list[str]] | None = None) -> tuple[np.ndarray, list[dict]]:
    """Places utterances of speakers a/b on a timeline. Returns (audio, segments). With `texts` (the reference
    transcript of each clip, same order as a/b) full turns carry "text"; cut short fragments do not (text None)."""
    idx = {"A": list(range(len(a))), "B": list(range(len(b)))}
    for p in idx.values():
        rng.shuffle(p)  # same RNG calls as shuffling the clips themselves: the audio stays identical
    clips = {"A": a, "B": b}
    used = {"A": 0, "B": 0}
    last_text: list[str | None] = [None]

    def take(spk: str) -> np.ndarray:
        k = idx[spk][used[spk] % len(idx[spk])]
        used[spk] += 1
        last_text[0] = texts[spk][k] if texts else None
        return clips[spk][k]

    parts: list[tuple[int, np.ndarray, str, str]] = []  # (start sample, audio, speaker, kind)
    part_text: list[str | None] = []
    t = int(0.8 * SR)
    spk = "A"
    long_silence_done = False
    while t < target_s * SR:
        r = rng.random()
        if r < 0.15:  # short acknowledgment-like fragment
            clip = take(spk)
            clip = clip[: int(rng.uniform(0.4, 0.8) * SR)]
            kind = "short"
        else:
            clip = take(spk)
            kind = "turn"
        start = t
        if parts and r > 0.88 and kind == "turn" and parts[-1][2] != spk:  # overlap with the previous turn
            prev_start, prev, _, _ = parts[-1]
            prev_end = prev_start + len(prev)
            start = max(prev_start + int(0.5 * SR), prev_end - int(rng.uniform(0.4, 1.0) * SR))
            kind = "overlap"
        parts.append((start, clip, spk, kind))
        part_text.append(None if kind == "short" else last_text[0])
        end = start + len(clip)
        # gap to the next turn
        g = rng.random()
        if not long_silence_done and t > target_s * SR * 0.5:
            gap = 10.0
            long_silence_done = True
        elif g < 0.25:
            gap = rng.uniform(0.05, 0.2)  # fast transition
        else:
            gap = rng.uniform(0.3, 1.5)
        t = max(t, end) + int(gap * SR)
        # next speaker: mostly alternate, sometimes the same speaker again (consecutive turns)
        if rng.random() < 0.7:
            spk = "B" if spk == "A" else "A"
    total = max(s + len(c) for s, c, _, _ in parts) + int(0.8 * SR)
    audio = np.zeros(total, dtype=np.float32)
    segments = []
    for (s, c, sp, kind), text in zip(parts, part_text):
        audio[s : s + len(c)] += c
        seg = {"speaker": sp, "start": round(s / SR, 3), "end": round((s + len(c)) / SR, 3), "kind": kind}
        if texts is not None:
            seg["text"] = text
        segments.append(seg)
    return np.clip(audio, -1, 1), segments


def build_korean() -> None:
    table = pq.read_table(download(ZEROTH, OUT / "raw" / "zeroth_test.parquet")).to_pylist()
    by_speaker: dict[int, list[np.ndarray]] = {}
    text_of: dict[int, list[str]] = {}
    for row in table:
        by_speaker.setdefault(row["speaker_id"], []).append(row["audio"]["bytes"])
        text_of.setdefault(row["speaker_id"], []).append(row["text"])
    speakers = sorted(s for s, clips in by_speaker.items() if len(clips) >= 15)
    print(f"zeroth test: {len(speakers)} speakers with >= 15 utterances", file=sys.stderr)
    rng = random.Random(7)
    pairs = []
    pool = speakers[:]
    rng.shuffle(pool)
    for i in range(0, min(len(pool) - 1, 8), 2):
        pairs.append((pool[i], pool[i + 1]))
    for n, (sa, sb) in enumerate(pairs[:4], 1):
        a = [normalize(trim_silence(decode(x))) for x in by_speaker[sa][:25]]
        b = [normalize(trim_silence(decode(x))) for x in by_speaker[sb][:25]]
        audio, segments = korean_conversation(rng, a, b, target_s=180, texts={"A": text_of[sa][:25], "B": text_of[sb][:25]})
        write(
            f"ko_conv_{n}",
            audio,
            {"source": "kresnik/zeroth_korean (test)", "license": "CC BY 4.0", "kind": "constructed", "speakers": {"A": sa, "B": sb},
             "seconds": round(len(audio) / SR, 2), "segments": segments},
        )


# ---------------------------------------------------------------- real conversation (VoxConverse)


def build_vox() -> None:
    table = pq.read_table(download(VOX, OUT / "raw" / "voxconverse_test_0.parquet"))
    picked = 0
    for row in table.to_pylist():
        speakers = row["speakers"]
        if len(set(speakers)) != 2:
            continue
        audio = decode(row["audio"]["bytes"])[: VOX_MAX_S * SR]
        seconds = len(audio) / SR
        order = []  # label speakers in order of first appearance
        for s, sp in sorted(zip(row["timestamps_start"], speakers)):
            if sp not in order:
                order.append(sp)
        label = {sp: "AB"[i] for i, sp in enumerate(order)}
        segments = [
            {"speaker": label[sp], "start": round(s, 3), "end": round(min(e, seconds), 3), "kind": "ref"}
            for s, e, sp in sorted(zip(row["timestamps_start"], row["timestamps_end"], speakers))
            if s < seconds
        ]
        picked += 1
        write(f"vox_{picked}", audio, {"source": "diarizers-community/voxconverse (test)", "license": "CC BY 4.0", "kind": "real",
                                      "seconds": round(seconds, 2), "segments": segments})
        if picked >= VOX_FILES:
            break


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    build_korean()
    build_vox()
