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


# ---------- meaning-based common ground between two profiles (chat/participants.pair_connections, 2026-12-12) ----------
# An interest is embedded as three short first-person sentences (averaged): bare names and "name. related" texts gave
# unrelated short Korean names very high similarity in this model (축구 하이라이트 vs 한국 드라마 리뷰 0.86); the fine
# label is left out because "X/Y/Z" labels pulled texts together further (0.97). Chosen on
# tests/fixtures/semantic_pairs.json (scripts/pair_eval.py).
PAIR_TEMPLATES = ("저는 {name}을(를) 좋아해요. {related}.", "저는 {name}을(를) 좋아해요.", "요즘 {name}에 관심이 많아요. {related} 같은 거요.")
PAIR_MIN_SIMILARITY = 0.45  # cosine similarity of the two interests
PAIR_MIN_SCORE = 0.05       # ... minus their usual closeness to anything (PAIR_POOL baseline): see related_pairs
PAIR_MIN_GAP = 0.05         # ... above the runner-up on both sides (each is the other's clearly closest interest)
PAIR_MIN_INTERESTS = 3      # fewer usable interests on a side: no runner-up to compare with, no meaning pairs
PAIR_POOL_K = 5
# Generic interests none of the evaluation set uses: an interest's baseline is its mean similarity to the 5 closest of
# these. Some interests sit close to everything in this model ("메이크업 튜토리얼" reached 0.64 with "파이썬 프로그래밍"
# in a live check: both "how-to" content); subtracting the baseline of both removes that pull (hubness correction).
PAIR_POOL = (("요가", ["명상", "스트레칭"]), ("자전거", ["라이딩", "로드바이크"]), ("수영", ["자유형", "수영장"]), ("농구", ["NBA", "슛"]),
    ("테니스", ["라켓", "윔블던"]), ("골프", ["스윙", "필드"]), ("볼링", ["스트라이크"]), ("클라이밍", ["볼더링", "암벽"]), ("힙합", ["랩", "래퍼"]),
    ("재즈", ["색소폰", "즉흥 연주"]), ("밴드 음악", ["기타", "드럼"]), ("뮤지컬", ["공연", "넘버"]), ("웹툰", ["만화", "연재"]),
    ("추리 소설", ["탐정", "미스터리"]), ("시 쓰기", ["시집", "문학"]), ("서예", ["붓글씨", "한자"]), ("인테리어", ["가구", "집 꾸미기"]),
    ("식물 키우기", ["화분", "다육이"]), ("패션 코디", ["옷", "스타일"]), ("향수", ["향", "니치 향수"]), ("커피 원두", ["로스팅", "드립"]),
    ("디저트 카페", ["케이크", "마카롱"]), ("비건 요리", ["채식", "레시피"]), ("전통주", ["막걸리", "양조"]), ("주짓수", ["격투기", "도복"]),
    ("자동차 튜닝", ["엔진", "드라이브"]), ("드론 촬영", ["항공 촬영", "드론"]), ("3D 프린팅", ["모델링", "출력"]), ("스타트업", ["창업", "투자 유치"]),
    ("스케이트보드", ["보드", "트릭"]), ("세계사", ["고대 문명", "전쟁사"]), ("심리학", ["성격", "마음"]), ("천체 관측", ["망원경", "별자리"]),
    ("곤충", ["나비", "채집"]), ("공룡", ["화석", "쥬라기"]), ("기차 여행", ["철도", "열차"]))


def pair_texts(name: str, related: list[str] | None = None) -> list[str]:
    rel = ", ".join([r for r in (related or [])[:4] if r and r != name]) or name
    return [t.format(name=name, related=rel) for t in PAIR_TEMPLATES]


def pair_vectors(embedder, interests: list[tuple[str, list[str]]]):
    """One L2-normalized vector per (name, related topics): the mean of its PAIR_TEMPLATES sentences."""
    import numpy as np

    k = len(PAIR_TEMPLATES)
    vecs = embedder.encode([t for name, rel in interests for t in pair_texts(name, rel)])
    mean = vecs.reshape(len(interests), k, -1).mean(axis=1)
    return mean / np.maximum(np.linalg.norm(mean, axis=1, keepdims=True), 1e-9)


def pool_baseline(embedder, vecs):
    """Per interest vector: its mean similarity to the PAIR_POOL_K closest generic interests of PAIR_POOL."""
    import numpy as np

    pool = pair_vectors(embedder, list(PAIR_POOL))
    return np.sort(vecs @ pool.T, axis=1)[:, -PAIR_POOL_K:].mean(axis=1)


def related_pairs(a_vecs, b_vecs, a_base, b_base) -> list[tuple[int, int, float]]:
    """(i, j, similarity) for A's interest i and B's interest j that are each other's closest interest by a clear gap
    after the baseline correction (score = similarity - mean of the two baselines), with score and similarity above
    their floors. Conservative on purpose: a wrong pair makes two people look like they share something they do not."""
    import numpy as np

    if len(a_vecs) < PAIR_MIN_INTERESTS or len(b_vecs) < PAIR_MIN_INTERESTS:
        return []
    sims = a_vecs @ b_vecs.T
    score = sims - (np.asarray(a_base)[:, None] + np.asarray(b_base)[None, :]) / 2
    out = []
    for i in range(score.shape[0]):
        j = int(score[i].argmax())
        if int(score[:, j].argmax()) != i:
            continue
        runner_up = max(np.partition(score[i], -2)[-2], np.partition(score[:, j], -2)[-2])
        if sims[i, j] >= PAIR_MIN_SIMILARITY and score[i, j] >= PAIR_MIN_SCORE and score[i, j] - runner_up >= PAIR_MIN_GAP:
            out.append((i, j, round(float(sims[i, j]), 3)))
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


def forget() -> None:
    """Drops cached text vectors (interest names among them), e.g. after a profile was deleted."""
    if _embedder is not None and hasattr(_embedder, "_cache"):
        with _embedder._lock:
            _embedder._cache.clear()


def status() -> str:
    return _state


def set_embedder(embedder) -> None:
    """Tests: install a fake embedder (anything with encode(texts) -> normalized vectors), or None for off."""
    global _embedder, _state
    _embedder = embedder
    _state = "ready" if embedder is not None else "off"
