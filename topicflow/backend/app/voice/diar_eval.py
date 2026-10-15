"""Speaker-diarization evaluation on recordings with reference speaker segments (no browser needed).

    cd backend
    .venv/bin/python -m app.voice.diar_eval                       # model mode, all of data/diar_eval/*.wav
    .venv/bin/python -m app.voice.diar_eval --e2e ws://localhost:8000/api/voice/ws data/diar_eval/ko_conv_1.wav

Reference format: <name>.json next to <name>.wav, {"segments": [{"speaker", "start", "end", "kind"}]} in seconds
(scripts/fetch_diar_eval.py builds such files; your own consented recordings can use the same format).

model mode  Streams the file in 40 ms frames through the real worker (DiarWorker, same process/venv/GPU setup as
            the server) and the same SpeakerManager the server uses, then reports
              * DER (collar 0.25 s, overlap scored): "model" = best mapping of the 4 model speakers to the
                reference speakers; "labels" = the app's A/B labels only (unlabelled speech counts as error)
              * attribution of every reference segment (turn / short / overlap) with the server's rules:
                accuracy over attributed segments, and how many stay unknown/provisional
              * label consistency: does reference speaker X always get the same label?
e2e mode    Sends the file at real-time pace to a running server (VAD + STT + diarization), matches each final
            transcript to the reference segment it overlaps most, and scores its speaker label.

Accuracy is computed with the label permutation that matches best (A/B are arrival-order names, not identities).
"""

import argparse
import asyncio
import itertools
import json
import struct
import sys
import time
import wave
from pathlib import Path

import numpy as np

from ..config import BACKEND_DIR, Settings
from .diarization import FRAME_SAMPLES, DiarConfig, DiarWorker, SpeakerManager, SpeakerTimeline
from .service import DIAR_SCRIPT, diar_config

SR = 16000
RES = 0.01  # DER resolution (s)
COLLAR = 0.25
EVAL_DIR = BACKEND_DIR / "data" / "diar_eval"


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        assert w.getframerate() == SR and w.getnchannels() == 1 and w.getsampwidth() == 2, f"{path}: need 16 kHz mono PCM16"
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")


def ref_matrix(segments: list[dict], n: int, speakers: list[str]) -> tuple[np.ndarray, np.ndarray]:
    """[n, len(speakers)] activity at RES, and a mask of scored frames (collar removed)."""
    ref = np.zeros((n, len(speakers)), dtype=bool)
    scored = np.ones(n, dtype=bool)
    c = int(COLLAR / RES)
    for seg in segments:
        a, b = int(seg["start"] / RES), int(seg["end"] / RES)
        ref[a:b, speakers.index(seg["speaker"])] = True
        for edge in (a, b):
            scored[max(0, edge - c) : edge + c] = False
    return ref, scored


def der(ref: np.ndarray, hyp: np.ndarray, scored: np.ndarray) -> dict:
    """ref [n, R], hyp [n, H] (already mapped: hyp column i = ref column i for i < R; extra columns = unmatched)."""
    r, h = ref[scored], hyp[scored]
    n_ref = r.sum(axis=1)
    n_hyp = h.sum(axis=1)
    n_correct = (r & h[:, : r.shape[1]]).sum(axis=1)
    total = n_ref.sum()
    miss = np.maximum(n_ref - n_hyp, 0).sum()
    fa = np.maximum(n_hyp - n_ref, 0).sum()
    conf = (np.minimum(n_ref, n_hyp) - n_correct).sum()
    return {"der": round(float((miss + fa + conf) / total), 4), "miss": round(float(miss / total), 4), "fa": round(float(fa / total), 4), "confusion": round(float(conf / total), 4)}


def best_der(ref: np.ndarray, hyp_cols: np.ndarray, scored: np.ndarray) -> dict:
    """Best assignment of hypothesis columns to reference columns (exhaustive; few speakers)."""
    best = None
    H, R = hyp_cols.shape[1], ref.shape[1]
    for perm in itertools.permutations(range(H), min(H, R)):
        rest = [i for i in range(H) if i not in perm]
        mapped = hyp_cols[:, list(perm) + rest]
        if mapped.shape[1] < R:
            mapped = np.concatenate([mapped, np.zeros((len(mapped), R - mapped.shape[1]), bool)], axis=1)
        d = der(ref, mapped, scored)
        if best is None or d["der"] < best["der"]:
            best = d
    return best


# ---------------------------------------------------------------- model mode


async def run_model(settings: Settings, files: list[Path]) -> list[dict]:
    worker = DiarWorker(settings.diar_python, DIAR_SCRIPT, settings.diar_model, settings.diar_device_index, settings.diar_chunk_frames, settings.diar_right_context_frames)
    await worker.start()
    while worker.state == "loading":
        await asyncio.sleep(0.2)
    if worker.state != "ready":
        raise SystemExit(f"worker failed: {worker.error}")
    print(f"worker ready: {json.dumps(worker.info())}", file=sys.stderr)
    results = []
    try:
        for path in files:
            results.append(await eval_model_file(worker, diar_config(settings), path))
    finally:
        await worker.stop()
    return results


async def eval_model_file(worker: DiarWorker, cfg: DiarConfig, path: Path) -> dict:
    meta = json.loads(path.with_suffix(".json").read_text())
    pcm = read_wav(path)
    timeline, manager = SpeakerTimeline(), SpeakerManager(cfg)
    done = asyncio.Event()
    computes: list[float] = []
    registered: list[dict] = []

    manager.use_embeddings = bool(worker.info().get("embed_model"))

    def on_preds(frame_start: int, probs: np.ndarray, compute_ms: float) -> None:
        timeline.append(frame_start, probs)
        computes.append(compute_ms)
        registered.extend(e for e in manager.update(frame_start, probs) if e["type"] == "registered")

    def on_spk(counts, sim) -> None:
        registered.extend(e for e in manager.update_similarity(counts, sim) if e["type"] == "registered")

    sid = f"eval_{path.stem}"
    await worker.open(sid, on_preds, lambda reason: done.set(), on_spk)
    t0 = time.perf_counter()
    for i in range(0, len(pcm), 640):
        worker.feed(sid, pcm[i : i + 640].tobytes())
        if i % (640 * 50) == 0:
            await asyncio.sleep(0)  # let the writer/reader run
    await worker.close(sid, flush=True, timeout_s=300)  # fed faster than real time: wait for the whole file
    elapsed = time.perf_counter() - t0
    seconds = len(pcm) / SR

    # ---- DER
    n = int(seconds / RES)
    speakers = sorted({s["speaker"] for s in meta["segments"]})
    ref, scored = ref_matrix(meta["segments"], n, speakers)
    _, probs = timeline.window(0, timeline.frames_done)
    act = probs >= cfg.activity_threshold
    per10 = FRAME_SAMPLES // int(SR * RES)  # 8 x 10 ms per 80 ms frame
    hyp_model = np.repeat(act, per10, axis=0)[:n]
    hyp_model = np.pad(hyp_model, ((0, n - len(hyp_model)), (0, 0)))
    der_model = best_der(ref, hyp_model, scored)
    # app labels: A/B columns only; speech of unlabelled model speakers counts as an extra (wrong) speaker
    lab = {v: k for k, v in manager.labels.items()}
    cols = [hyp_model[:, lab[x]] if x in lab else np.zeros(n, bool) for x in ("A", "B")]
    unl = [k for k in range(act.shape[1]) if k not in manager.labels]
    other = hyp_model[:, unl].any(axis=1) if unl else np.zeros(n, bool)
    der_labels = best_der(ref, np.stack(cols + [other], axis=1), scored)

    # ---- attribution of reference segments with the server's rules
    atts = [(seg, manager.attribute(timeline, int(seg["start"] * SR), int(seg["end"] * SR))) for seg in meta["segments"]]
    best = None
    for mapping in ({"A": speakers[0], "B": speakers[1]}, {"A": speakers[1], "B": speakers[0]}):
        correct = sum(1 for seg, a in atts if a.speaker_id in mapping and mapping[a.speaker_id] == seg["speaker"])
        if best is None or correct > best[0]:
            best = (correct, mapping)
    mapping = best[1]
    by_kind: dict[str, dict] = {}
    consistency: dict[str, set] = {s: set() for s in speakers}
    for seg, a in atts:
        k = by_kind.setdefault(seg.get("kind", "turn"), {"n": 0, "attributed": 0, "correct": 0, "confirmed": 0, "confirmed_correct": 0, "provisional": 0, "unknown": 0, "unknown_reasons": {}})
        k["n"] += 1
        k[a.status] = k.get(a.status, 0) + (1 if a.status != "confirmed" else 0)
        if a.speaker_id in ("A", "B"):
            ok = mapping[a.speaker_id] == seg["speaker"]
            k["attributed"] += 1
            k["correct"] += ok
            consistency[seg["speaker"]].add(a.speaker_id)
            if a.status == "confirmed":
                k["confirmed"] += 1
                k["confirmed_correct"] += ok
        else:
            k["unknown_reasons"][a.reason] = k["unknown_reasons"].get(a.reason, 0) + 1
    return {
        "file": path.name, "kind": meta.get("kind"), "seconds": round(seconds, 1), "ref_segments": len(meta["segments"]),
        "rtf": round(elapsed / seconds, 4), "compute_ms_avg": round(float(np.mean(computes)), 1) if computes else None,
        "compute_ms_p95": round(float(np.percentile(computes, 95)), 1) if computes else None,
        "registered": [(r["speaker_id"], r["model_speaker"], r["at_ms"], r.get("alias"), r.get("similarity")) for r in registered],
        "model_speakers_seen": len(manager.model_speakers_seen), "voice_similarity": manager.sim, "embeddings_per_model_speaker": manager.emb_counts,
        "model_speaker_ref": model_speaker_ref(manager, timeline, meta["segments"], cfg),
        "der_model": der_model, "der_labels": der_labels, "attribution": by_kind,
        "label_consistency": {s: sorted(v) for s, v in consistency.items()},
    }


def model_speaker_ref(manager: SpeakerManager, timeline: SpeakerTimeline, segments: list[dict], cfg: DiarConfig) -> dict:
    """Which reference speaker each model speaker mostly covers (to read the similarity matrix)."""
    _, probs = timeline.window(0, timeline.frames_done)
    act = probs >= cfg.activity_threshold
    out = {}
    for k in sorted(manager.model_speakers_seen):
        votes: dict[str, int] = {}
        for seg in segments:
            a, b = int(seg["start"] * SR) // FRAME_SAMPLES, int(seg["end"] * SR) // FRAME_SAMPLES
            votes[seg["speaker"]] = votes.get(seg["speaker"], 0) + int(act[a:b, k].sum())
        out[k] = max(votes.items(), key=lambda x: x[1])[0] if any(votes.values()) else None
    return out


# ---------------------------------------------------------------- e2e mode (running server)


async def run_e2e(url: str, origin: str, path: Path, speed: float) -> dict:
    import websockets

    meta = json.loads(path.with_suffix(".json").read_text())
    pcm = read_wav(path)
    finals, revisions, other = [], [], []
    async with websockets.connect(url, origin=origin, max_size=2**22) as ws:
        await ws.send(json.dumps({"type": "session.start", "protocol": 1, "language": "auto", "diarization": True, "client": {"chunk_ms": 40}}))
        ready = json.loads(await ws.recv())
        if ready["type"] != "session.ready" or not ready.get("diarization", {}).get("enabled"):
            raise SystemExit(f"diarization not enabled on the server: {ready.get('diarization')}")

        async def reader():
            async for m in ws:
                e = json.loads(m)
                if e["type"] == "transcript.final":
                    finals.append(e)
                elif e["type"] == "speaker.revised":
                    revisions.append(e)
                elif e["type"] in ("speaker.registered", "session.error"):
                    other.append(e)
                elif e["type"] == "session.stopped":
                    return e

        r = asyncio.create_task(reader())
        start = time.monotonic()
        for i, off in enumerate(range(0, len(pcm), 640)):
            await ws.send(struct.pack("<I", i) + pcm[off : off + 640].tobytes())
            await asyncio.sleep(max(0, start + (i + 1) * 0.04 / speed - time.monotonic()))
        await ws.send(json.dumps({"type": "session.stop"}))
        stopped = await asyncio.wait_for(r, 120)
    # apply revisions, then score
    current = {f["utterance_id"]: (f.get("speaker_id"), f.get("speaker_status")) for f in finals}
    for rv in revisions:
        current[rv["utterance_id"]] = (rv["speaker_id"], rv["speaker_status"])
    segs = meta["segments"]
    speakers = sorted({s["speaker"] for s in segs})
    rows = []
    for f in finals:
        s, e = f["start_ms"] / 1000, f["end_ms"] / 1000
        ov = {sp: sum(max(0, min(e, g["end"]) - max(s, g["start"])) for g in segs if g["speaker"] == sp) for sp in speakers}
        total = sum(ov.values())
        if total <= 0:
            continue
        ref_sp, share = max(ov.items(), key=lambda x: x[1])
        rows.append({"id": f["utterance_id"], "ref": ref_sp, "ref_share": share / total, "at_final": (f.get("speaker_id"), f.get("speaker_status")),
                     "current": current[f["utterance_id"]], "diar_wait_ms": f.get("diar_wait_ms"), "latency_ms": f.get("latency_ms"), "stt_ms": f.get("stt_ms")})
    best = None
    for mapping in ({"A": speakers[0], "B": speakers[1]}, {"A": speakers[1], "B": speakers[0]}):
        c = sum(1 for r in rows if r["current"][0] in mapping and mapping[r["current"][0]] == r["ref"])
        if best is None or c > best[0]:
            best = (c, mapping)
    mapping = best[1]
    single = [r for r in rows if r["ref_share"] >= 0.8]  # finals that really belong to one reference speaker
    attributed = [r for r in single if r["current"][0] in ("A", "B")]
    confirmed = [r for r in attributed if r["current"][1] == "confirmed"]
    mixed = [r for r in rows if r["ref_share"] < 0.8]
    lat = [r["latency_ms"] for r in rows if r["latency_ms"] is not None]
    waits = [r["diar_wait_ms"] for r in rows if r["diar_wait_ms"] is not None]
    return {
        "file": path.name, "finals": len(finals), "scored": len(rows), "revisions": len(revisions),
        "single_speaker_finals": len(single),
        "attributed": len(attributed), "accuracy_attributed": round(sum(mapping[r["current"][0]] == r["ref"] for r in attributed) / max(1, len(attributed)), 3),
        "confirmed": len(confirmed), "accuracy_confirmed": round(sum(mapping[r["current"][0]] == r["ref"] for r in confirmed) / max(1, len(confirmed)), 3),
        "unknown_single": len(single) - len(attributed),
        "mixed_finals": len(mixed), "mixed_marked_unknown": sum(1 for r in mixed if r["current"][0] == "unknown"),
        "final_latency_ms": {"avg": round(float(np.mean(lat))) if lat else None, "p95": round(float(np.percentile(lat, 95))) if lat else None},
        "diar_wait_ms": {"avg": round(float(np.mean(waits))) if waits else None, "p95": round(float(np.percentile(waits, 95))) if waits else None},
        "stopped_metrics_diar": (stopped or {}).get("metrics", {}).get("diar"),
        "errors": [e.get("code") for e in other if e["type"] == "session.error"],
    }


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("files", nargs="*", type=Path)
    p.add_argument("--e2e", help="WebSocket URL of a running server, e.g. ws://localhost:8000/api/voice/ws")
    p.add_argument("--origin", default="http://localhost:8000")
    p.add_argument("--speed", type=float, default=1.0, help="e2e: playback speed (1 = real time)")
    args = p.parse_args()
    files = args.files or sorted(EVAL_DIR.glob("*.wav"))
    if not files:
        raise SystemExit(f"no recordings; run scripts/fetch_diar_eval.py or pass WAV files (with .json references)")
    if args.e2e:
        for f in files:
            print(json.dumps(asyncio.run(run_e2e(args.e2e, args.origin, f, args.speed)), ensure_ascii=False))
        return
    for r in asyncio.run(run_model(Settings.from_env(), files)):
        print(json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main()
