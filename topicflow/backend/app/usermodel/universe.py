"""Interest Universe data for the operator's map (no model call, no new analysis).

Since 2026-11-20 the map is drawn in the browser as a tile map (frontend `usermodel/territory.ts`): categories are tiles
sized by plays, interests are sub-tiles, every dot is one recorded play. The server sends only what that needs and
what the profile's detail panel lists as "가까운 관심사":
- nodes: the visible interests with their fixed category (never changed here);
- records: every cited stored evidence record once (at its first non-roll-up interest), with its play count (`plays`:
  recorded watches / listens in the analysis period; `active_days` when a record has no play count) and how many dots
  the map draws for it (`shown`, at most MAX_DOTS_PER_RECORD);
- neighbours: the most similar interests of each one, from character-bigram TF-IDF of its words, shared sources and
  stored relations (roll-up members, culture sphere, fine label).
Hidden (status disabled) and rejected interests are not part of the universe at all. Ids and counts only: no names or
titles. Cheap to compute (no layout), so nothing is cached; an old layout cache file is removed when seen.
"""
from __future__ import annotations

import itertools
import math
import re
from collections import Counter
from pathlib import Path

import numpy as np

from .schemas import Evidence, Interest, UserModel

ALGORITHM = "tiles-v1"  # what the browser draws from this (bump when the payload changes)
CATEGORY_ORDER = ["hobbies_activities", "entertainment_media", "learning", "cultural", "lifestyle"]
MAX_DOTS_PER_RECORD = 160
CACHE_FILE = "universe.json"  # the retired layout cache (removed when found; also deleted with the slot)


# ---------- similarity ----------

def _words(i: Interest) -> str:
    parts = [i.canonical_name, *i.aliases, *i.related_topics, *i.includes, i.sub_category or "", i.culture or ""]
    return " ".join(p for p in parts if p).lower()


def _bigrams(text: str) -> Counter:
    out: Counter = Counter()
    for w in re.split(r"[\s/·,()\[\]-]+", text):
        if not w:
            continue
        if len(w) == 1:
            out[w] += 1
        for a, b in zip(w, w[1:]):
            out[a + b] += 1
    return out


def _norm(s: str) -> str:
    return re.sub(r"[\s\-·_]+", "", s.lower())


def similarity(interests: list[Interest], evidence: dict[str, Evidence]) -> np.ndarray:
    """Symmetric [0, 1] similarity, deterministic for the same input order."""
    n = len(interests)
    grams = [_bigrams(_words(i)) for i in interests]
    df = Counter(g for gs in grams for g in gs)
    vocab = sorted(df)
    index = {g: k for k, g in enumerate(vocab)}
    tf = np.zeros((n, len(vocab)))
    for r, gs in enumerate(grams):
        for g, c in gs.items():
            tf[r, index[g]] = (1 + math.log(c)) * math.log((1 + n) / (1 + df[g]) + 1)
    norms = np.linalg.norm(tf, axis=1, keepdims=True)
    tf = tf / np.where(norms == 0, 1, norms)
    text = tf @ tf.T

    def sources(i: Interest) -> set[str]:
        out = set()
        for e in i.evidence_ids:
            r = evidence.get(e)
            if r is not None:
                out.add(_norm(r.channel_id or r.channel_title or r.title))
        return out

    src = [sources(i) for i in interests]
    names = [{_norm(x) for x in [i.canonical_name, *i.aliases]} for i in interests]
    includes = [{_norm(x) for x in i.includes} for i in interests]
    sim = np.zeros((n, n))
    for a, b in itertools.combinations(range(n), 2):
        shared = len(src[a] & src[b]) / max(1, min(len(src[a]), len(src[b]))) if src[a] and src[b] else 0.0
        link = 0.0
        if includes[a] & names[b] or includes[b] & names[a]:
            link = 1.0
        elif interests[a].culture and interests[a].culture == interests[b].culture:
            link = 0.5
        elif interests[a].sub_category and interests[a].sub_category == interests[b].sub_category:
            link = 0.3
        s = min(1.0, 0.45 * text[a, b] + 0.25 * shared + 0.3 * link)
        sim[a, b] = sim[b, a] = s
    np.fill_diagonal(sim, 1.0)
    return sim


# ---------- layout ----------


def _neighbours(interests: list[Interest], sim: np.ndarray, k: int = 4) -> dict[str, list[str]]:
    out = {}
    for a, i in enumerate(interests):
        ranked = sorted((b for b in range(len(interests)) if b != a and sim[a, b] >= 0.12), key=lambda b: (-sim[a, b], interests[b].interest_id))
        out[i.interest_id] = [interests[b].interest_id for b in ranked[:k]]
    return out


# ---------- what is shown ----------

def visible(model: UserModel) -> list[Interest]:
    """What the universe shows: neither hidden (숨기기) nor rejected (아니에요)."""
    return [i for i in model.interests if i.status == "active" and i.validation != "rejected"]


def records(interests: list[Interest], evidence: dict[str, Evidence]) -> list[dict]:
    """Each cited stored record once, at its first non-roll-up interest (then roll-ups), strongest first."""
    order = sorted(interests, key=lambda i: (bool(i.includes), -(i.support_days or 0), i.interest_id))
    owner: dict[str, Interest] = {}
    for i in order:
        for e in i.evidence_ids:
            if e in evidence and e not in owner:
                owner[e] = i
    out = []
    for e, i in sorted(owner.items(), key=lambda kv: (kv[1].interest_id, -(evidence[kv[0]].active_days or evidence[kv[0]].weight or 1), kv[0])):
        r = evidence[e]
        days = int(r.active_days or r.weight or 1)
        plays = int(r.plays or days)
        out.append({"evidence_id": e, "interest_id": i.interest_id, "kind": r.kind or r.source_type, "days": days,
                    "plays": plays, "shown": min(plays, MAX_DOTS_PER_RECORD)})
    return out


def build(model: UserModel, evidence: dict[str, Evidence], slot_dir: Path | None = None) -> dict:
    interests = sorted(visible(model), key=lambda i: (CATEGORY_ORDER.index(i.categories[0]), -(i.support_days or 0), i.interest_id))
    sim = similarity(interests, evidence) if interests else np.zeros((0, 0))
    if slot_dir is not None and (slot_dir / CACHE_FILE).is_file():
        (slot_dir / CACHE_FILE).unlink(missing_ok=True)
    return {
        "nodes": [{"interest_id": i.interest_id, "category": i.categories[0]} for i in interests],
        "records": records(interests, evidence),
        "neighbours": _neighbours(interests, sim),
    }
