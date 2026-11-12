"""Repeatable end-to-end benchmark of the live pipeline (no browser): a 16 kHz mono WAV is streamed in 40 ms frames
at real time to a running backend's voice WebSocket with diarization and the Cue Engine on.

    cd backend
    .venv/bin/python ../scripts/bench_live.py --url ws://localhost:8001/api/voice/ws data/diar_eval/ko_conv_2.wav

Prints one JSON object: pipeline latencies (server-measured fields from the events, plus this client's
final -> cue time), event counts per type (to compare event sequencing between versions), cue decisions, and
resources sampled every second during the run (GPU memory per GPU via nvidia-smi, RSS of the backend and the
diarization worker from /proc). Optionally forces one cue at the end (development servers only) so the cue
display path is exercised even when the recording needs no cue.
"""

import argparse
import asyncio
import json
import os
import statistics
import struct
import subprocess
import time
import wave
from collections import Counter
from pathlib import Path

import numpy as np
import websockets


def pids_listening(port: int) -> list[int]:
    out = subprocess.run(["ss", "-ltnpH", f"sport = :{port}"], capture_output=True, text=True).stdout
    return sorted({int(p.split("=")[1]) for p in out.replace(",", " ").split() if p.startswith("pid=")})


def child_pids(parents: list[int]) -> list[int]:
    """Children of the backend (the diarization worker). `pgrep -f <name>` would also match unrelated shells."""
    out = subprocess.run(["pgrep", "-P", ",".join(map(str, parents))], capture_output=True, text=True).stdout if parents else ""
    return [int(x) for x in out.split()]


def rss_mb(pid: int) -> float | None:
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return round(int(line.split()[1]) / 1024, 1)
    except OSError:
        return None
    return None


def gpu_mem() -> list[int]:
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout
    return [int(x) for x in out.split()]


def med(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def p95(xs):
    xs = sorted(x for x in xs if x is not None)
    return xs[min(len(xs) - 1, int(0.95 * len(xs)))] if xs else None


async def run(args) -> dict:
    with wave.open(args.wav, "rb") as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1 and w.getsampwidth() == 2, "need 16 kHz mono PCM16"
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
    port = int(args.url.split(":")[2].split("/")[0])
    server_pids = pids_listening(port)
    samples: list[dict] = []
    stop_sampling = asyncio.Event()

    async def sampler():
        while not stop_sampling.is_set():
            samples.append({"gpu": gpu_mem(), "server_rss": [rss_mb(p) for p in server_pids], "worker_rss": [rss_mb(p) for p in child_pids(server_pids)]})
            try:
                await asyncio.wait_for(stop_sampling.wait(), 1.0)
            except TimeoutError:
                pass

    counts: Counter = Counter()
    finals, decisions, cues, errors = [], [], [], []
    final_at, utt_src, client_cue_ms = {}, {}, []
    stopped = None
    sampling = asyncio.create_task(sampler())
    async with websockets.connect(args.url, origin=args.origin, max_size=2**22) as ws:
        await ws.send(json.dumps({"type": "session.start", "protocol": 1, "language": "auto", "diarization": True, **({"token": os.environ[args.token_env]} if args.token_env else {}),
                                  "cue": {"assisted_speaker": args.assisted}, "client": {"chunk_ms": 40}}))
        ready = json.loads(await ws.recv())
        counts[ready["type"]] += 1

        async def reader():
            nonlocal stopped
            async for m in ws:
                e = json.loads(m)
                now = time.monotonic()
                t = e["type"]
                counts[t] += 1
                if t == "transcript.final":
                    finals.append(e)
                    final_at[e["utterance_id"]] = now
                elif t == "cue.context" and e.get("utterance"):
                    utt_src[e["utterance"]["id"]] = e["utterance"]["source_id"]
                elif t == "cue.decision":
                    decisions.append(e)
                    src = utt_src.get(e.get("trigger_utterance_id") or "")
                    if e["outcome"] == "displayed" and src in final_at:
                        client_cue_ms.append(round((now - final_at[src]) * 1000))
                elif t == "cue.update" and e["state"] == "displayed":
                    cues.append(e)
                elif t == "session.error":
                    errors.append(e["code"])
                elif t == "session.stopped":
                    stopped = e
                    return

        reading = asyncio.create_task(reader())
        start = time.monotonic()
        for i, off in enumerate(range(0, len(pcm), 640)):
            await ws.send(struct.pack("<I", i) + pcm[off : off + 640].tobytes())
            await asyncio.sleep(max(0.0, start + (i + 1) * 0.04 - time.monotonic()))
        if args.force_cue:
            await asyncio.sleep(1.5)
            await ws.send(json.dumps({"type": "cue.force"}))
            await asyncio.sleep(args.force_wait)
        await ws.send(json.dumps({"type": "session.stop"}))
        await asyncio.wait_for(reading, 120)
    stop_sampling.set()
    await sampling

    llm = [d for d in decisions if d["stage"] == "llm"]
    forced = [d for d in decisions if d["trigger"] == "force"]
    diar = (stopped or {}).get("metrics", {}).get("diar") or {}
    gpus = list(zip(*[s["gpu"] for s in samples])) if samples else []
    return {
        "wav": os.path.basename(args.wav), "audio_s": round(len(pcm) / 16000, 1),
        "finals": len(finals), "speakers": dict(Counter(f.get("speaker_id") for f in finals)),
        "final_latency_ms": {"median": med([f["latency_ms"] for f in finals]), "p95": p95([f["latency_ms"] for f in finals])},
        "stt_final_ms": {"median": med([f["stt_ms"] for f in finals]), "p95": p95([f["stt_ms"] for f in finals])},
        "diar_wait_ms_median": med([f.get("diar_wait_ms") for f in finals]),
        "diar_compute_ms_avg": diar.get("compute_ms_avg"), "diar_label_latency_ms_avg": diar.get("label_latency_ms_avg"),
        "cue": {
            "decisions": len(decisions), "by_decision": dict(Counter(d["decision"] for d in decisions)),
            "llm_decisions": len(llm), "decision_ms": {"median": med([d.get("decision_ms") for d in llm]), "p95": p95([d.get("decision_ms") for d in llm])},
            "generation_ms": [d.get("generation_ms") for d in llm if d.get("generation_ms")],
            "event_to_display_ms": [d.get("event_to_display_ms") for d in llm if d.get("event_to_display_ms")],
            "client_final_to_cue_ms": client_cue_ms, "stale": sum(d["outcome"] == "stale" for d in decisions),
            "errors": sum(d["outcome"] == "error" for d in decisions),
            "forced": [{"outcome": d["outcome"], "generation_ms": d.get("generation_ms")} for d in forced],
            "cues": [(c["category"], c["keyword"]) for c in cues],
        },
        "event_counts": dict(sorted(counts.items())), "session_errors": errors,
        "resources": {
            "samples": len(samples),
            "gpu_mem_mib_max": [max(g) for g in gpus], "gpu_mem_mib_min": [min(g) for g in gpus],
            "server_rss_mb_max": max((x for s in samples for x in s["server_rss"] if x), default=None),
            "worker_rss_mb_max": max((x for s in samples for x in s["worker_rss"] if x), default=None),
        },
        "stopped_metrics": {k: (stopped or {}).get("metrics", {}).get(k) for k in ("frames", "dropped_frames", "overruns", "vad_ms_per_window", "stt_skipped_partials")},
    }


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("wav")
    p.add_argument("--url", default="ws://localhost:8001/api/voice/ws")
    p.add_argument("--origin", default=None, help="default: http://<host:port of --url>")
    p.add_argument("--assisted", default="A")
    p.add_argument("--token-env", default=None, help="name of an env var holding TOPICFLOW_ACCESS_TOKEN (sent in session.start)")
    p.add_argument("--force-cue", action="store_true", help="send cue.force at the end (TOPICFLOW_DEBUG servers)")
    p.add_argument("--force-wait", type=float, default=6.0)
    args = p.parse_args()
    args.origin = args.origin or "http://" + args.url.split("//")[1].split("/")[0]
    print(json.dumps(asyncio.run(run(args)), ensure_ascii=False))


if __name__ == "__main__":
    main()
