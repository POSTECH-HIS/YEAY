"""End-to-end check of the term-project voice path on a running server: one audio stream (= one phone microphone) with
two people → VAD → STT + streaming diarization → one-time voice enrollment → speaker-attributed turns in a shared
session → recommendations. No manual speaker choice anywhere; the tool only plays audio and calls the same REST/WS API
the phone uses.

    cd backend
    .venv/bin/python -m app.voice.term_eval data/diar_eval/ko_conv_1.wav [more.wav ...] --enroll BA --out term_eval.json

Per file:
  1. creates a session ("새 세션": run it against a TEST server — it ends the server's active session), opens a Live Voice WebSocket (token from TOPICFLOW_ACCESS_TOKEN / backend/.env), attaches it
  2. enrollment in the given order (default "BA": B first, so the first voice the diarizer hears is B — proves that
     voice 1 is not assumed to be A): POST /enroll, then plays that person's first full turns from the file
     (>= 3 s) and waits until the server reports done/failed
  3. plays the whole conversation at real-time pace, then fetches the shared session's turns
  4. scores every turn against the reference segment it overlaps most (reference JSON next to the WAV):
       participant accuracy WITHOUT any label permutation (enrollment decides who is who), "U" turns by reason,
       turns spanning two reference speakers (overlap), CER against the reference text (single-speaker turns whose
       segment has text), STT final latency, recommendation latency of the rounds that ran.
Enrollment audio comes from the same recording (same voices, first turns), which is slightly optimistic; with real
people it is a separate short sample. Your own consented two-person recording can use the same reference format.
"""

import argparse
import asyncio
import json
import re
import struct
import time
import wave
from pathlib import Path

import httpx
import numpy as np

from ..config import Settings

SR = 16000
FRAME = 640  # 40 ms of PCM16 mono


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        assert w.getframerate() == SR and w.getnchannels() == 1 and w.getsampwidth() == 2, "16 kHz mono PCM16 WAV expected"
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")


def cer(ref: str, hyp: str) -> tuple[int, int]:
    """(edit distance, reference length) on characters without spaces and punctuation."""
    norm = lambda s: re.sub(r"[\s\W_]+", "", s.lower())  # noqa: E731
    r, h = norm(ref), norm(hyp)
    prev = list(range(len(h) + 1))
    for i, rc in enumerate(r, 1):
        cur = [i]
        for j, hc in enumerate(h, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (rc != hc)))
        prev = cur
    return prev[-1], len(r)


class Player:
    """Sends PCM at real-time pace on one WebSocket; keeps the stream continuous (silence) between phases."""

    def __init__(self, ws, speed: float):
        self.ws, self.speed, self.seq, self.t0 = ws, speed, 0, None
        self.samples = 0

    async def play(self, pcm: np.ndarray) -> None:
        if self.t0 is None:
            self.t0 = time.monotonic()
        for off in range(0, len(pcm), FRAME):
            chunk = pcm[off: off + FRAME]
            if len(chunk) < FRAME:
                chunk = np.pad(chunk, (0, FRAME - len(chunk)))
            await self.ws.send(struct.pack("<I", self.seq) + chunk.astype("<i2").tobytes())
            self.seq += 1
            self.samples += FRAME
            await asyncio.sleep(max(0, self.t0 + self.samples / SR / self.speed - time.monotonic()))

    async def silence(self, seconds: float) -> None:
        await self.play(np.zeros(int(seconds * SR), dtype="<i2"))


async def run_file(base: str, ws_url: str, origin: str, token: str | None, path: Path, order: str, speed: float,
                   binds: list[str] | None = None, keep: bool = False) -> dict:
    import websockets

    meta = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    segs = meta["segments"]
    pcm = read_wav(path)
    H = {"Authorization": f"Bearer {token}"} if token else {}
    http = httpx.AsyncClient(base_url=base, headers=H, timeout=180)
    shared = (await http.post("/api/shared")).json()
    sid = shared["session_id"]
    for b in binds or []:  # "A=demo:demo_a" | "B=profile:<slot id>"
        who, _, spec = b.partition("=")
        kind, _, ref = spec.partition(":")
        r = await http.put(f"/api/shared/{sid}/participants/{who}", json={"kind": kind, "ref": ref or None})
        assert r.status_code == 200, r.text
    finals: dict[str, dict] = {}
    report: dict = {"file": path.name, "enroll_order": order}
    async with websockets.connect(ws_url, origin=origin, max_size=2**22) as ws:
        start = {"type": "session.start", "protocol": 1, "language": "ko", "diarization": True, "client": {"chunk_ms": 40}}
        if token:
            start["token"] = token
        await ws.send(json.dumps(start))
        ready = json.loads(await ws.recv())
        if ready.get("type") != "session.ready":
            raise SystemExit(f"voice session not ready: {ready.get('type')} {ready.get('code')}")
        report["diarization"] = bool(ready.get("diarization", {}).get("enabled"))

        async def reader():
            async for m in ws:
                e = json.loads(m)
                if e["type"] == "transcript.final":
                    finals[e["utterance_id"]] = e
                elif e["type"] == "session.stopped":
                    return

        rd = asyncio.create_task(reader())
        r = await http.post(f"/api/shared/{sid}/voice", json={"voice_session_id": ready["session_id"]})
        assert r.status_code == 200, r.text
        player = Player(ws, speed)
        await player.silence(0.5)
        enroll = {}
        for who in order:
            turns = [g for g in segs if g["speaker"] == who and g["kind"] == "turn"]
            clip, used = [], 0.0
            for g in turns:
                clip.append(pcm[int(g["start"] * SR): int(g["end"] * SR)])
                used += g["end"] - g["start"]
                if used >= 3.0:
                    break
            r = await http.post(f"/api/shared/{sid}/enroll", json={"participant": who})
            assert r.status_code == 200, r.text
            for c in clip:
                await player.play(c)
                await player.silence(0.4)
            status = "listening"
            for _ in range(40):  # keep the stream alive while the server decides
                await player.silence(0.25)
                st = (await http.get(f"/api/shared/{sid}")).json()["voice"]["enrollment"]
                status = st["status"]
                if status in ("done", "failed"):
                    break
            enroll[who] = {"status": status, "seconds": round(used, 1), "message": st.get("message")}
        report["enrollment"] = enroll
        report["mapping"] = (await http.get(f"/api/shared/{sid}")).json()["voice"]["enrollment"]["mapping"]
        await player.silence(1.0)
        offset_ms = player.samples * 1000 // SR  # conversation starts here on the voice session's timeline
        t_play = time.monotonic()
        await player.play(pcm)
        await player.silence(3.0)
        report["play_s"] = round(time.monotonic() - t_play, 1)
        await ws.send(json.dumps({"type": "session.stop"}))
        await asyncio.wait_for(rd, 120)
    await asyncio.sleep(1.0)
    state = (await http.get(f"/api/shared/{sid}")).json()
    turns = [t for t in state["turns"] if t.get("utterance_id")]
    rows = []
    for t in turns:
        f = finals.get(t["utterance_id"].rsplit(":", 1)[-1])  # stored as "<voice session>:<utterance>" (one voice session here)
        if f is None:
            continue
        s, e = (f["start_ms"] - offset_ms) / 1000, (f["end_ms"] - offset_ms) / 1000
        ov = {}
        for g in segs:
            o = max(0.0, min(e, g["end"]) - max(s, g["start"]))
            if o > 0:
                ov[id(g)] = (o, g)
        if not ov:
            continue
        by_spk: dict[str, float] = {}
        for o, g in ov.values():
            by_spk[g["speaker"]] = by_spk.get(g["speaker"], 0) + o
        ref = max(by_spk, key=by_spk.get)
        share = by_spk[ref] / sum(by_spk.values())
        best = max(ov.values(), key=lambda x: x[0])[1]
        rows.append({"speaker": t["speaker"], "reason": t.get("speaker_reason"), "status": t.get("speaker_status"), "ref": ref, "share": share,
                     "kind": best["kind"], "ref_text": best.get("text") if share >= 0.95 and len(ov) == 1 else None, "hyp": t["text"],
                     "latency_ms": f.get("latency_ms"), "revisions": t.get("revisions", 0)})
    single = [r for r in rows if r["share"] >= 0.8]
    named = [r for r in single if r["speaker"] in ("A", "B")]
    errs = [cer(r["ref_text"], r["hyp"]) for r in single if r["ref_text"]]
    lat = [r["latency_ms"] for r in rows if r["latency_ms"] is not None]
    recs = [tr.get("latency_ms") for tr in (state.get("traces") or []) if tr.get("latency_ms")]
    u_reasons: dict[str, int] = {}
    for r in single:
        if r["speaker"] == "U":
            u_reasons[r["reason"] or "?"] = u_reasons.get(r["reason"] or "?", 0) + 1
    report.update({
        "turns": len(turns), "scored": len(rows), "single_speaker_turns": len(single),
        "named": len(named), "named_correct": sum(r["speaker"] == r["ref"] for r in named),
        "participant_accuracy_named": round(sum(r["speaker"] == r["ref"] for r in named) / max(1, len(named)), 3),
        "unknown_single": len(single) - len(named), "unknown_reasons": u_reasons,
        "mixed_turns": len(rows) - len(single), "mixed_marked_U": sum(1 for r in rows if r["share"] < 0.8 and r["speaker"] == "U"),
        "revised_turns": sum(1 for r in rows if r["revisions"]),
        "cer": round(sum(e for e, _ in errs) / max(1, sum(n for _, n in errs)), 3) if errs else None, "cer_turns": len(errs),
        "stt_final_latency_ms": {"median": round(float(np.median(lat))) if lat else None, "p95": round(float(np.percentile(lat, 95))) if lat else None},
        "recommendation_latency_ms": {"n": len(recs), "median": round(float(np.median(recs))) if recs else None, "max": max(recs) if recs else None},
        "participants": {k: v["kind"] for k, v in (state.get("participants") or {}).items()},
        "suggestions_shown": [{"topic": x["topic"], "owner": ((x.get("provenance") or {}).get("verified") or {}).get("interest", {}) and
                               x["provenance"]["verified"]["interest"]["participant"],
                               "interest": ((x.get("provenance") or {}).get("verified") or {}).get("interest", {}) and
                               x["provenance"]["verified"]["interest"]["name"]} for x in state.get("suggestions", [])],
        "rounds_applied": sum(1 for tr in (state.get("traces") or []) if tr.get("status") == "ok"),
        "wrong_examples": [{"ref": r["ref"], "got": r["speaker"], "status": r["status"], "kind": r["kind"]} for r in named if r["speaker"] != r["ref"]][:5],
    })
    report["session_id"] = sid
    if keep:
        await http.post(f"/api/shared/{sid}/end")  # stays in the history (inspect it, restart the backend, ...)
    else:
        await http.delete(f"/api/shared/{sid}", params={"confirm": "erase"})  # leaves no evaluation data behind
    await http.aclose()
    return report


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("files", nargs="+", type=Path)
    p.add_argument("--base", default="http://127.0.0.1:8000")
    p.add_argument("--origin", default=None, help="Origin header (default: --base; the server requires same origin)")
    p.add_argument("--enroll", default="BA", choices=["AB", "BA"])
    p.add_argument("--speed", type=float, default=1.0)
    p.add_argument("--bind", action="append", default=[], help='participant data, e.g. --bind A=demo:demo_a --bind B=profile:<slot id>')
    p.add_argument("--out", type=Path)
    p.add_argument("--keep", action="store_true", help="keep the session (ended) in the history instead of erasing it")
    a = p.parse_args()
    token = Settings.from_env().access_token
    ws = a.base.replace("http", "ws", 1) + "/api/voice/ws"
    out = []
    for f in a.files:
        r = asyncio.run(run_file(a.base, ws, a.origin or a.base, token, f, a.enroll, a.speed, a.bind, a.keep))
        print(json.dumps(r, ensure_ascii=False))
        out.append(r)
    if a.out:
        a.out.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
