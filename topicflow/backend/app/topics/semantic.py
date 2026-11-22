"""Meaning-based links between the live talk and a person's interests (2026-11-22).

Word matching (retrieval.py) links an interest only when the talk uses its name, an alias or a related word. That missed
most links when the talk and the interest names were in different languages, or when people talked around a topic
("I run 5 km every morning" vs the interest '러닝 크루'). This module adds one more connection type, "meaning": a
multilingual sentence-embedding model compares short windows of the recent talk with each interest's name and related
topics, and links an interest when it is both close in absolute terms and clearly closer than the person's other
interests (small talk is close to everything a little, so the margin is what filters it).

The model runs locally on the CPU through onnxruntime (already a dependency of faster-whisper); nothing leaves the
server. It is a pinned Hugging Face snapshot fetched once by scripts/fetch_embedder.py. Without it, retrieval works as
before (word matching only).

Thresholds are fixed design values chosen on the synthetic, hand-labelled set in tests/fixtures/semantic_links.json
(scripts/semantic_eval.py), favouring precision: a wrong link personalizes for something the person may not care about.
"""
from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("topicflow.semantic")

MODEL_REPO = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
MODEL_REVISION = "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
MODEL_FILES = ("onnx/model.onnx", "tokenizer.json")

MIN_SIMILARITY = 0.30   # cosine similarity of the best window
MIN_MARGIN = 0.15       # ... above the median similarity of the person's interests for that window
# ... and the window must be closer to that interest than to any of these generic small-talk lines (greetings, plans,
# agreement), and the interest must be the window's closest one. Worded unlike the evaluation set on purpose.
SMALL_TALK = (
    "좋은 아침이에요, 잘 지냈어요?", "별일 없이 그냥 지냈어요.", "몇 시에 만날까요?", "오늘 좀 피곤하네요.", "네 맞아요, 그렇죠.",
    "Good morning, nice to meet you.", "Not much, just the usual.", "Sounds good, see you later.",
    "Yeah, I know what you mean.", "It's been a long day.",
)
MIN_INTERESTS_FOR_MARGIN = 5  # fewer interests: the median says little, so the absolute bar is raised instead
SMALL_PROFILE_SIMILARITY = 0.40
WINDOW = 2              # turns per window (a question and its answer)
MAX_TOKENS = 128
CACHE_SIZE = 4096
THREADS = 2             # the CPU also serves the model layers Ollama offloads; keep this small


@dataclass
class Match:
    similarity: float
    margin: float
    turns: list[int]  # 1-based turn numbers of the best window


def interest_text(name: str, related: list[str] | None = None, sub_category: str | None = None) -> str:
    parts = [name]
    rel = [r for r in (related or [])[:6] if r and r != name]
    if rel:
        parts.append(", ".join(rel))
    if sub_category and sub_category not in (name, "기타"):
        parts.append(sub_category)
    return ". ".join(parts)


def windows(texts: list[tuple[int, str]], size: int = WINDOW) -> list[tuple[list[int], str]]:
    """(turn numbers, joined text) for each run of `size` consecutive turns, plus the last turn alone."""
    out = []
    for i in range(len(texts)):
        chunk = texts[max(0, i - size + 1): i + 1]
        out.append(([n for n, _ in chunk], " ".join(t for _, t in chunk)))
    return out


def best_matches(window_vecs, interest_vecs, window_turns: list[list[int]], small_talk_vecs=None) -> list[Match | None]:
    """Per interest: the best window if it clears the bars, else None. Vectors are L2-normalized numpy arrays.
    A window links at most one interest (its closest), and only if it is closer to it than to small talk."""
    import numpy as np

    if len(window_vecs) == 0 or len(interest_vecs) == 0:
        return [None] * len(interest_vecs)
    sims = window_vecs @ interest_vecs.T  # windows x interests
    med = np.median(sims, axis=1, keepdims=True)
    top = sims.max(axis=1)
    chat = (window_vecs @ small_talk_vecs.T).max(axis=1) if small_talk_vecs is not None and len(small_talk_vecs) else None
    small = interest_vecs.shape[0] < MIN_INTERESTS_FOR_MARGIN
    out: list[Match | None] = []
    for j in range(sims.shape[1]):
        best = None
        for w in range(sims.shape[0]):
            s, m = float(sims[w, j]), float(sims[w, j] - med[w, 0])
            if s < top[w] or (chat is not None and s < chat[w]):
                continue
            ok = s >= SMALL_PROFILE_SIMILARITY if small else (s >= MIN_SIMILARITY and m >= MIN_MARGIN)
            if ok and (best is None or s > best.similarity):
                best = Match(similarity=round(s, 3), margin=round(m, 3), turns=window_turns[w])
        out.append(best)
    return out


class Embedder:
    """Mean-pooled, L2-normalized sentence vectors from the pinned ONNX model, with an in-memory cache."""

    def __init__(self, model_dir: Path):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self._np = np
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = THREADS
        opts.inter_op_num_threads = 1
        self._session = ort.InferenceSession(str(model_dir / "onnx" / "model.onnx"), opts, providers=["CPUExecutionProvider"])
        self._inputs = {i.name for i in self._session.get_inputs()}
        self._tok = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self._tok.enable_truncation(MAX_TOKENS)
        self._tok.enable_padding()
        self._cache: OrderedDict[str, object] = OrderedDict()
        self._lock = threading.Lock()

    def encode(self, texts: list[str]):
        np = self._np
        with self._lock:
            found = {t: self._cache[t] for t in dict.fromkeys(texts) if t in self._cache}
            missing = [t for t in dict.fromkeys(texts) if t not in found]
            if missing:
                enc = self._tok.encode_batch(missing)
                ids = np.array([e.ids for e in enc], dtype=np.int64)
                mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
                feed = {"input_ids": ids, "attention_mask": mask}
                if "token_type_ids" in self._inputs:
                    feed["token_type_ids"] = np.zeros_like(ids)
                hidden = self._session.run(None, feed)[0]
                vec = (hidden * mask[..., None]).sum(1) / np.maximum(mask.sum(1, keepdims=True), 1)
                vec = vec / np.maximum(np.linalg.norm(vec, axis=1, keepdims=True), 1e-9)
                found.update(zip(missing, vec))
            for t, v in found.items():  # most recently used last; the oldest leave first
                self._cache[t] = v
                self._cache.move_to_end(t)
            while len(self._cache) > CACHE_SIZE:
                self._cache.popitem(last=False)
            return np.stack([found[t] for t in texts]) if texts else np.zeros((0, 1))


_embedder: Embedder | None = None
_state = "off"  # off (default until configure(True): tests and scripts never load a model by accident) | unloaded | ready
_load_lock = threading.Lock()


def model_dir() -> Path | None:
    """The pinned snapshot in the local Hugging Face cache, or None if it was never fetched (no network access here)."""
    try:
        from huggingface_hub import snapshot_download

        path = Path(snapshot_download(MODEL_REPO, revision=MODEL_REVISION, allow_patterns=list(MODEL_FILES),
                                      local_files_only=True))
    except Exception:  # noqa: BLE001 - not fetched / no hub library: meaning links are simply off
        return None
    return path if all((path / f).exists() for f in MODEL_FILES) else None


def configure(enabled: bool) -> None:
    """App start (settings.semantic_links): turn meaning links on (the model loads on first use) or off."""
    global _embedder, _state
    with _load_lock:
        if not enabled:
            _embedder, _state = None, "off"
        elif _state == "off":
            _state = "unloaded"


def get_embedder() -> Embedder | None:
    global _embedder, _state
    if _state == "unloaded":
        with _load_lock:
            if _state == "unloaded":
                path = model_dir()
                if path is None:
                    _state = "off"
                    log.info("meaning links off: embedding model not fetched (scripts/fetch_embedder.py)")
                else:
                    try:
                        _embedder = Embedder(path)
                        _state = "ready"
                    except Exception as e:  # noqa: BLE001
                        _state = "off"
                        log.warning("meaning links off: embedding model failed to load (%s)", type(e).__name__)
    return _embedder if _state == "ready" else None


def status() -> str:
    return _state


def set_embedder(embedder) -> None:
    """Tests: install a fake embedder (anything with encode(texts) -> normalized vectors), or None for off."""
    global _embedder, _state
    _embedder = embedder
    _state = "ready" if embedder is not None else "off"
