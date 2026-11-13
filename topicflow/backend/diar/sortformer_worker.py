"""Streaming Sortformer speaker-diarization worker (runs in its own environment, backend/.venv-diar).

The backend (app/voice/diarization.py) starts ONE worker process and talks to it over stdin/stdout; NeMo and
PyTorch never get imported into the FastAPI process, so the STT environment stays untouched. The model is
loaded once; every live session gets its own Sortformer streaming state (speaker cache + FIFO), so sessions
never share speaker identities.

Wire format, both directions:  [u32 LE header length][header JSON][u32 LE payload length][payload]

  parent -> worker   {"op": "open",  "sid": ...}
                     {"op": "audio", "sid": ...}          payload: PCM16 LE mono 16 kHz, continuing the stream
                     {"op": "close", "sid": ...}          flush the remaining audio (end-of-stream rules), free
                     {"op": "drop",  "sid": ...}          free without flushing (connection lost)
  worker -> parent   {"op": "ready", ...model/device/config/timing}
                     {"op": "preds", "sid", "frame_start", "frames", "compute_ms", "samples_used"}
                                                          payload: float32 [frames x 4] speaker probabilities
                     {"op": "spk", "sid", "counts": [4], "sim": [[4 x 4]] | null entries, "compute_ms"}
                                                          voice similarity between the model's speakers
                     {"op": "closed", "sid"}   {"op": "error", "code", "detail", "sid"?}

Streaming follows NeMo's own chunk loader (SortformerModules.streaming_feat_loader) exactly: a chunk of
chunk_len diarization frames (80 ms each) is processed with chunk_left_context / chunk_right_context frames
of context once that much audio has arrived, and its predictions are emitted once and never revised.
Features are computed on a sliding audio window with a margin, which gives the same values as computing them
over the whole recording (normalize=NA, zero-padded centred STFT; dither is training-only). `--selftest WAV`
checks that equality against NeMo's offline streaming implementation.

Identity second opinion (optional, --embed-model): Sortformer occasionally gives one voice two speaker indices
for a while (e.g. on that speaker's first turn). For every clean single-speaker run of >= 1 s, the worker
computes a TitaNet speaker embedding and keeps a running centroid per model speaker. Only the cosine
similarities between those centroids leave this process; embeddings stay in this process's memory for the
session and are dropped with it (never written anywhere).

Never logs audio or anything derived from it.
"""

import argparse
import glob
import json
import logging
import math
import os
import queue
import struct
import sys
import threading
import time

import numpy as np

SR = 16000
HOP = 160  # feature hop (10 ms)
MARGIN_FEATS = 4  # extra feature frames on each side of a window (STFT padding / pre-emphasis edge)
N_SPK = 4

PROTO_OUT = None  # binary stdout for the protocol (real stdout is redirected to stderr)


def log(msg: str) -> None:
    print(f"[diar-worker] {msg}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------- wire protocol


def read_exact(stream, n: int) -> bytes | None:
    buf = b""
    while len(buf) < n:
        part = stream.read(n - len(buf))
        if not part:
            return None
        buf += part
    return buf


def read_message(stream) -> tuple[dict, bytes] | None:
    head = read_exact(stream, 4)
    if head is None:
        return None
    (hlen,) = struct.unpack("<I", head)
    header = json.loads(read_exact(stream, hlen) or b"{}")
    (plen,) = struct.unpack("<I", read_exact(stream, 4) or b"\0\0\0\0")
    payload = read_exact(stream, plen) if plen else b""
    return header, payload or b""


_out_lock = threading.Lock()


def send(header: dict, payload: bytes = b"") -> None:
    data = json.dumps(header).encode()
    with _out_lock:
        PROTO_OUT.write(struct.pack("<I", len(data)) + data + struct.pack("<I", len(payload)) + payload)
        PROTO_OUT.flush()


# ---------------------------------------------------------------- model


def find_local_nemo(model: str) -> str | None:
    if model.endswith(".nemo") and os.path.isfile(model):
        return model
    cache = os.environ.get("HF_HUB_CACHE") or os.path.join(os.path.expanduser("~"), ".cache", "huggingface", "hub")
    hits = sorted(glob.glob(os.path.join(cache, "models--" + model.replace("/", "--"), "snapshots", "*", "*.nemo")))
    return hits[-1] if hits else None


def load_embedder(args):
    if not args.embed_model:
        return None
    from nemo.collections.asr.models import EncDecSpeakerLabelModel

    local = find_local_nemo(args.embed_model)
    if local:
        m = EncDecSpeakerLabelModel.restore_from(local, map_location=args.device)
    else:
        m = EncDecSpeakerLabelModel.from_pretrained(args.embed_model, map_location=args.device)
    m.eval()
    return m


def load_model(args):
    import torch
    from nemo.collections.asr.models import SortformerEncLabelModel

    # NeMo's speaker-cache code creates tensors on the CURRENT CUDA device. If the model sits on another index,
    # kernels read the wrong device's memory ("illegal memory access" at the first cache compression). The
    # backend therefore pins the process with CUDA_VISIBLE_DEVICES and passes cuda:0; set it here as well.
    if args.device.startswith("cuda"):
        torch.cuda.set_device(torch.device(args.device))
    local = find_local_nemo(args.model)
    if local:  # cached: no network request at startup
        model = SortformerEncLabelModel.restore_from(local, map_location=args.device, strict=False)
    else:  # first run: download the checkpoint from Hugging Face
        model = SortformerEncLabelModel.from_pretrained(args.model, map_location=args.device)
    model.eval()
    sm = model.sortformer_modules
    sm.chunk_len = args.chunk_len
    sm.chunk_left_context = args.left_context
    sm.chunk_right_context = args.right_context
    sm.fifo_len = args.fifo_len
    sm.spkcache_update_period = args.update_period
    sm.spkcache_len = args.spkcache_len
    sm._check_streaming_parameters()
    torch.set_grad_enabled(False)
    return model


FRAME = 1280  # samples per diarization frame (80 ms)
EMB_MIN_FRAMES = 13  # >= 1.04 s of one speaker alone before an embedding is computed
EMB_MAX_FRAMES = 38  # runs are cut every ~3 s (bounded audio, steady updates)
EMB_GAP_FRAMES = 3  # silence up to 240 ms inside a run is bridged
HIST_SECONDS = 12  # raw audio kept for embeddings (covers a run + the model's output delay)


class Voices:
    """Per-session voice centroids per model speaker (TitaNet embeddings of clean single-speaker runs)."""

    def __init__(self, embedder, device):
        self.embedder = embedder
        self.device = device
        self.sums = [None] * N_SPK
        self.counts = [0] * N_SPK
        self.hist = np.zeros(0, dtype=np.float32)
        self.hist_start = 0
        self.run_k: int | None = None
        self.run_a = self.run_b = 0  # frames [a, b) of the current run
        self.gap = 0

    def push_audio(self, x: np.ndarray, total_after: int) -> None:
        self.hist = np.concatenate([self.hist, x])
        self.hist_start = total_after - len(self.hist)
        excess = len(self.hist) - HIST_SECONDS * SR
        if excess > 0:
            self.hist = self.hist[excess:]
            self.hist_start += excess

    def frames(self, frame_start: int, probs: np.ndarray) -> bool:
        """Feed diarization frames; returns True if a centroid changed."""
        changed = False
        for i, p in enumerate(probs):
            f = frame_start + i
            act = np.flatnonzero(p >= 0.5)
            if len(act) == 1 and (self.run_k is None or int(act[0]) == self.run_k):
                if self.run_k is None:
                    self.run_k, self.run_a = int(act[0]), f
                self.run_b, self.gap = f + 1, 0
                if self.run_b - self.run_a >= EMB_MAX_FRAMES:
                    changed |= self._close()
            elif len(act) == 0 and self.run_k is not None and self.gap < EMB_GAP_FRAMES:
                self.gap += 1
            else:
                changed |= self._close()
                if len(act) == 1:
                    self.run_k, self.run_a, self.run_b, self.gap = int(act[0]), f, f + 1, 0
        return changed

    def _close(self) -> bool:
        k, a, b = self.run_k, self.run_a, self.run_b
        self.run_k, self.gap = None, 0
        if k is None or b - a < EMB_MIN_FRAMES:
            return False
        s0, s1 = a * FRAME - self.hist_start, b * FRAME - self.hist_start
        if s0 < 0 or s1 > len(self.hist):
            return False  # audio no longer available (should not happen with HIST_SECONDS)
        import torch

        sig = torch.from_numpy(np.ascontiguousarray(self.hist[s0:s1])).unsqueeze(0).to(self.device)
        _, emb = self.embedder.forward(input_signal=sig, input_signal_length=torch.tensor([sig.shape[1]], device=self.device))
        e = emb[0].float()
        e = e / (e.norm() + 1e-8)
        self.sums[k] = e if self.sums[k] is None else self.sums[k] + e
        self.counts[k] += 1
        return True

    def similarity(self) -> list[list[float | None]]:
        cents = [None if s is None else s / (s.norm() + 1e-8) for s in self.sums]
        return [[None if (ci is None or cj is None) else round(float((ci * cj).sum()), 3) for cj in cents] for ci in cents]


class Stream:
    """Streaming state of one session: raw-audio window + Sortformer state. Touched only by the main thread."""

    def __init__(self, model, device, embedder=None):
        self.model = model
        self.sub = model.encoder.subsampling_factor  # feature frames per diarization frame (8)
        sm = model.sortformer_modules
        self.chunk_feats = sm.chunk_len * self.sub
        self.lc_feats = sm.chunk_left_context * self.sub
        self.rc_feats = sm.chunk_right_context * self.sub
        self.n_fft = model.preprocessor.featurizer.n_fft
        self.state = sm.init_streaming_state(batch_size=1, async_streaming=model.async_streaming, device=device)
        self.device = device
        self.audio = np.zeros(0, dtype=np.float32)
        self.audio_start = 0  # absolute sample index of self.audio[0]
        self.total = 0  # samples received
        self.next_feat = 0  # first feature frame of the next chunk (multiple of chunk_feats)
        self.voices = Voices(embedder, device) if embedder is not None else None

    def push(self, pcm: bytes) -> None:
        x = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        self.audio = np.concatenate([self.audio, x])
        self.total += len(x)
        if self.voices is not None:
            self.voices.push_audio(x, self.total)

    def _feats_available(self, final: bool) -> int:
        """Feature frames whose STFT window lies completely inside the received audio (all of them at the end)."""
        if final:
            return self.total // HOP + 1  # what the preprocessor yields for the whole recording
        return max(0, (self.total - self.n_fft // 2) // HOP + 1)

    def ready(self, final: bool = False) -> bool:
        avail = self._feats_available(final)
        if final:
            return self.total > 0 and self.next_feat < avail  # a session closed before any audio has nothing to flush
        return self.next_feat + self.chunk_feats + self.rc_feats <= avail

    def step(self, final: bool = False):
        """Process the next chunk. Returns (first diarization frame, float32 [n, 4] probabilities)."""
        import torch

        feat_len = self._feats_available(final)
        stt = self.next_feat
        left = min(self.lc_feats, stt)
        end = min(stt + self.chunk_feats, feat_len) if final else stt + self.chunk_feats
        right = min(self.rc_feats, feat_len - end) if final else self.rc_feats
        f0, f1 = stt - left, end + right  # feature frames needed
        w0 = max(0, f0 - MARGIN_FEATS)  # feature-frame index of the window start (sample w0 * HOP)
        s0 = w0 * HOP
        s1 = min(self.total, (f1 + MARGIN_FEATS) * HOP + self.n_fft // 2)
        seg = self.audio[s0 - self.audio_start : s1 - self.audio_start]
        sig = torch.from_numpy(np.ascontiguousarray(seg)).unsqueeze(0).to(self.device)
        feats, _ = self.model.preprocessor(input_signal=sig, length=torch.tensor([len(seg)], device=self.device))
        chunk = feats[:, :, f0 - w0 : f1 - w0]
        lengths = torch.tensor([chunk.shape[2]], device=self.device)
        empty = torch.zeros((1, 0, N_SPK), device=self.device)
        self.state, preds = self.model.forward_streaming_step(
            processed_signal=chunk.transpose(1, 2), processed_signal_length=lengths, streaming_state=self.state,
            total_preds=empty, left_offset=left, right_offset=right,
        )
        self.next_feat = end
        # keep only the audio still needed: next chunk's left context and margin
        keep_from = max(0, (self.next_feat - self.lc_feats - MARGIN_FEATS) * HOP - self.n_fft)
        if keep_from > self.audio_start:
            self.audio = self.audio[keep_from - self.audio_start :]
            self.audio_start = keep_from
        return stt // self.sub, preds[0].float().cpu().numpy()


# ---------------------------------------------------------------- serve


def serve(args) -> None:
    import torch

    t0 = time.perf_counter()
    try:
        model = load_model(args)
        embedder = load_embedder(args)
    except Exception as exc:
        send({"op": "error", "code": "load_failed", "detail": f"{type(exc).__name__}: {str(exc)[:200]}"})
        raise
    load_ms = round((time.perf_counter() - t0) * 1000)
    device = torch.device(args.device)
    # warm-up: a few seconds of low noise through a throwaway stream
    t1 = time.perf_counter()
    warm = Stream(model, device, embedder)
    warm.push((np.random.default_rng(0).standard_normal(SR * 3) * 300).astype("<i2").tobytes())
    with torch.inference_mode():
        while warm.ready():
            warm.step()
    torch.cuda.synchronize(device) if device.type == "cuda" else None
    warmup_ms = round((time.perf_counter() - t1) * 1000)
    sm = model.sortformer_modules
    send({
        "op": "ready", "model": args.model, "device": args.device, "load_ms": load_ms, "warmup_ms": warmup_ms,
        "torch": torch.__version__,
        "mem_mb": round(torch.cuda.memory_reserved(device) / 2**20) if device.type == "cuda" else None,
        "frame_ms": 80, "n_spk": N_SPK, "embed_model": args.embed_model or None,
        "config": {"chunk_len": sm.chunk_len, "chunk_left_context": sm.chunk_left_context, "chunk_right_context": sm.chunk_right_context,
                   "fifo_len": sm.fifo_len, "spkcache_len": sm.spkcache_len, "spkcache_update_period": sm.spkcache_update_period},
    })
    log(f"ready: {args.model} on {args.device} (load {load_ms} ms, warm-up {warmup_ms} ms)")

    inbox: queue.Queue = queue.Queue()

    def reader():
        stdin = sys.stdin.buffer
        while True:
            msg = read_message(stdin)
            inbox.put(msg)
            if msg is None:
                return

    threading.Thread(target=reader, daemon=True).start()
    streams: dict[str, Stream] = {}

    def run_ready(sid: str, final: bool = False) -> None:
        st = streams[sid]
        while st.ready(final):
            t = time.perf_counter()
            with torch.inference_mode():
                frame_start, probs = st.step(final)
            send({"op": "preds", "sid": sid, "frame_start": frame_start, "frames": len(probs),
                  "compute_ms": round((time.perf_counter() - t) * 1000, 1), "samples_used": st.total},
                 probs.astype("<f4").tobytes())
            if st.voices is not None:
                t = time.perf_counter()
                with torch.inference_mode():
                    changed = st.voices.frames(frame_start, probs)
                if changed:
                    send({"op": "spk", "sid": sid, "counts": st.voices.counts, "sim": st.voices.similarity(),
                          "compute_ms": round((time.perf_counter() - t) * 1000, 1)})

    while True:
        msg = inbox.get()
        if msg is None:
            return  # parent closed stdin
        header, payload = msg
        op, sid = header.get("op"), header.get("sid")
        try:
            if op == "open":
                streams[sid] = Stream(model, device, embedder)
            elif op == "audio" and sid in streams:
                streams[sid].push(payload)
                # coalesce: handle everything already queued before running the model
                run_ready(sid)
            elif op == "close" and sid in streams:
                run_ready(sid, final=True)
                del streams[sid]
                send({"op": "closed", "sid": sid})
            elif op == "drop":
                streams.pop(sid, None)
                send({"op": "closed", "sid": sid})
        except Exception as exc:  # one broken session must not take the others down
            streams.pop(sid, None)
            send({"op": "error", "sid": sid, "code": "step_failed", "detail": type(exc).__name__})
            log(f"session step failed: {type(exc).__name__}: {str(exc)[:200]}")


# ---------------------------------------------------------------- self-test


def selftest(args) -> None:
    """Live chunked path == NeMo's offline streaming path on one WAV file (prints the max difference)."""
    import soundfile as sf
    import torch

    model = load_model(args)
    device = torch.device(args.device)
    audio, sr = sf.read(args.selftest, dtype="int16")
    assert sr == SR, "selftest needs 16 kHz mono"
    pcm = audio.astype("<i2")
    x = torch.from_numpy(pcm.astype(np.float32) / 32768.0).unsqueeze(0).to(device)
    with torch.inference_mode():
        feats, flen = model.preprocessor(input_signal=x, length=torch.tensor([x.shape[1]], device=device))
        ref = model.forward_streaming(feats, flen)[0].float().cpu().numpy()
        st = Stream(model, device)
        out, t = [], time.perf_counter()
        for i in range(0, len(pcm), 640):  # 40 ms frames, as the browser sends them
            st.push(pcm[i : i + 640].tobytes())
            while st.ready():
                out.append(st.step()[1])
        while st.ready(final=True):
            out.append(st.step(final=True)[1])
        elapsed = time.perf_counter() - t
    live = np.concatenate(out)
    n = min(len(live), len(ref))
    result = {"frames_live": len(live), "frames_offline": len(ref), "max_abs_diff": float(np.abs(live[:n] - ref[:n]).max()),
              "audio_s": round(len(pcm) / SR, 1), "rtf": round(elapsed / (len(pcm) / SR), 4)}
    PROTO_OUT.write((json.dumps(result) + "\n").encode())  # real stdout (print goes to stderr in this process)
    PROTO_OUT.flush()


def main() -> None:
    global PROTO_OUT
    p = argparse.ArgumentParser()
    p.add_argument("--model", default="nvidia/diar_streaming_sortformer_4spk-v2.1")
    p.add_argument("--device", default="cuda:0")
    # "low latency" configuration from the model card: 6 x 80 ms chunks + 7 frames right context = 1.04 s
    p.add_argument("--chunk-len", type=int, default=6)
    p.add_argument("--left-context", type=int, default=1)
    p.add_argument("--right-context", type=int, default=7)
    p.add_argument("--fifo-len", type=int, default=188)
    p.add_argument("--update-period", type=int, default=144)
    p.add_argument("--spkcache-len", type=int, default=188)
    p.add_argument("--threads", type=int, default=2)
    p.add_argument("--embed-model", default="nvidia/speakerverification_en_titanet_large", help="'' to disable the identity second opinion")
    p.add_argument("--selftest", help="WAV file: compare live chunking with NeMo offline streaming, then exit")
    args = p.parse_args()

    # Protocol on the real stdout; anything NeMo/PyTorch print goes to stderr.
    PROTO_OUT = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    logging.disable(logging.WARNING)
    import torch

    torch.set_num_threads(args.threads)
    if args.selftest:
        selftest(args)
        return
    serve(args)


if __name__ == "__main__":
    main()
