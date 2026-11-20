"""Interest Universe: 2D layout of one profile for the operator's map (no model call, no new analysis).

Built only from the stored profile (interests, their evidence records) after a profile revision exists; cached per
revision in the slot directory (`universe.json`: ids and geometry only, no names or titles) and warm-started from the
previous revision so an edit (맞아요 / 숨기기) does not reshuffle the map.

Three separate things, never mixed:
- fixed categories (the five top categories): the region and colour of every interest. Never changed here.
- semantic neighbourhoods: where an interest sits inside its region. From a similarity of
    * character-bigram TF-IDF of its words (name, aliases, related words, includes, fine label, culture) - Korean names
      share syllables ('러닝' / '러닝화'), and no embedding model is installed on this server;
    * shared sources (channel / artist of its evidence records);
    * stored relations: a roll-up and its members, the same culture sphere, the same fine label.
  15-60 interests: classical MDS seeds a stress layout inside each region (UMAP is unreliable at this size and needs a
  heavy dependency; see docs/ARCHITECTURE.md §8). Regions are arranged on a ring so that the categories with the
  most related interests sit next to each other.
- evidence: one dot per play of each stored record (`plays`: a recorded watch / listen of that source in the analysis
  period; `active_days` when a record has no play count), drawn as a soft cloud around the record's anchor next to
  the interest it supports. A record is drawn once (at its first non-roll-up interest); at most MAX_DOTS_PER_RECORD
  dots per record (the full count is still reported).

Hidden (status disabled) and rejected interests are not part of the universe at all.
"""
from __future__ import annotations

import hashlib
import itertools
import json
import math
import os
import re
from collections import Counter
from pathlib import Path

import numpy as np

from .schemas import Evidence, Interest, UserModel

ALGORITHM = "universe-v6"  # bump when the layout changes (cache key)
CATEGORY_ORDER = ["hobbies_activities", "entertainment_media", "learning", "cultural", "lifestyle"]
MAX_DOTS_PER_RECORD = 160
GOLDEN = math.pi * (3 - math.sqrt(5))
CACHE_FILE = "universe.json"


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

def node_radius(i: Interest) -> float:
    w = i.support_days if i.support_days is not None else i.evidence_count
    return float(max(6.0, min(26.0, 5.0 + 2.6 * math.sqrt(max(0, w or 0)))))


def _mds(d: np.ndarray) -> np.ndarray:
    n = len(d)
    if n == 1:
        return np.zeros((1, 2))
    j = np.eye(n) - np.ones((n, n)) / n
    b = -0.5 * j @ (d ** 2) @ j
    vals, vecs = np.linalg.eigh(b)
    order = np.argsort(vals)[::-1][:2]
    pts = vecs[:, order] * np.sqrt(np.maximum(vals[order], 1e-9))
    for k in range(2):  # sign convention: deterministic orientation
        if pts[np.argmax(np.abs(pts[:, k])), k] < 0:
            pts[:, k] *= -1
    return pts


def _ring_order(present: list[str], affinity: dict[tuple[str, str], float]) -> list[str]:
    """Circular order of the present categories that puts related ones next to each other (ties: fixed order)."""
    if len(present) <= 3:
        return present
    first, rest = present[0], present[1:]
    best, best_score = present, -1.0
    for perm in itertools.permutations(rest):
        ring = [first, *perm]
        score = sum(affinity.get(tuple(sorted((ring[k], ring[(k + 1) % len(ring)]))), 0.0) for k in range(len(ring)))
        if score > best_score + 1e-9:
            best, best_score = ring, score
    return best


def layout(interests: list[Interest], evidence: dict[str, Evidence],
           previous: dict[str, list[float]] | None = None) -> dict:
    """Positions (world units, centre 0,0) of interests, category anchors, evidence anchors and dots."""
    interests = sorted(interests, key=lambda i: (CATEGORY_ORDER.index(i.categories[0]), -(i.support_days or 0), i.interest_id))
    n = len(interests)
    cats = [i.categories[0] for i in interests]
    present = [c for c in CATEGORY_ORDER if c in cats]
    radius = np.array([node_radius(i) for i in interests])
    sim = similarity(interests, evidence) if n else np.zeros((0, 0))

    affinity: dict[tuple[str, str], float] = {}
    for a, b in itertools.combinations(range(n), 2):
        if cats[a] != cats[b]:
            key = tuple(sorted((cats[a], cats[b])))
            affinity[key] = affinity.get(key, 0.0) + sim[a, b]
    ring = _ring_order(present, affinity)

    # region size: room for the nodes and their record clouds
    members = {c: [k for k in range(n) if cats[k] == c] for c in present}
    def cloud(k):  # approximate radius of node k with its evidence dots
        return radius[k] + 18 + 9 * math.sqrt(max(1, len(interests[k].evidence_ids)))
    size = {c: 40 + 1.25 * math.sqrt(sum(math.pi * cloud(k) ** 2 for k in ks) / math.pi) for c, ks in members.items()}
    total = sum(size.values())
    anchors: dict[str, np.ndarray] = {}
    if len(ring) == 1:
        anchors[ring[0]] = np.zeros(2)
    else:
        ring_r = max(size.values()) * 0.75
        angle = -math.pi / 2
        for c in ring:
            anchors[c] = np.array([ring_r * math.cos(angle) * 1.25, ring_r * math.sin(angle)])
            angle += 2 * math.pi * (size[c] / total)
        # push overlapping regions apart (a few deterministic passes)
        for _ in range(60):
            moved = False
            for a, b in itertools.combinations(ring, 2):
                v = anchors[b] - anchors[a]
                dist = float(np.linalg.norm(v)) or 1e-6
                need = (size[a] + size[b]) * 0.58  # regions touch: their shared border is drawn between the clouds
                if dist < need:
                    shift = v / dist * (need - dist) / 2
                    anchors[a] -= shift
                    anchors[b] += shift
                    moved = True
            if not moved:
                break

    # initial positions: previous layout when the interest is unchanged, else MDS inside its region
    pos = np.zeros((n, 2))
    for c, ks in members.items():
        d = 1.0 - sim[np.ix_(ks, ks)]
        local = _mds(d)
        span = float(np.abs(local).max()) or 1.0
        local = local / span * size[c] * 0.55
        for j, k in enumerate(ks):
            # small deterministic spiral offset: interests with identical similarity rows never start on one point
            pos[k] = anchors[c] + local[j] + 6.0 * math.sqrt(j + 1) * np.array([math.cos(j * GOLDEN), math.sin(j * GOLDEN)])
            if previous and interests[k].interest_id in previous:
                pos[k] = np.array(previous[interests[k].interest_id], dtype=float)

    # stress layout: neighbours near each other, every node in its own region, no overlaps
    if n > 1:
        target = (1.0 - sim) * np.array([[min(size[cats[a]], size[cats[b]]) for b in range(n)] for a in range(n)]) * 0.9
        same = np.array([[cats[a] == cats[b] for b in range(n)] for a in range(n)], dtype=float)
        weight = same * (0.5 + sim) + (1 - same) * sim * 0.15
        np.fill_diagonal(weight, 0)
        home = np.array([anchors[c] for c in cats])
        home_r = np.array([size[c] for c in cats])
        clear = (radius[:, None] + radius[None, :]) + np.array([[cloud(a) + cloud(b) - radius[a] - radius[b] for b in range(n)] for a in range(n)]) * 0.55
        for it in range(400):
            step = 0.35 * (1 - it / 400) + 0.02
            diff = pos[:, None, :] - pos[None, :, :]
            dist = np.maximum(np.linalg.norm(diff, axis=2), 1e-3) + np.eye(n)
            unit = diff / dist[:, :, None]
            force = -(weight * (dist - target))[:, :, None] * unit * 0.02
            overlap = np.maximum(0, clear - dist) * (1 - np.eye(n))
            force += overlap[:, :, None] * unit * 0.5
            f = force.sum(axis=1)
            away = pos - home
            out = np.linalg.norm(away, axis=1)
            limit = home_r * 0.78
            pull = np.where(out > limit, (out - limit) / np.maximum(out, 1e-6), 0.0)
            f -= away * pull[:, None] * 0.6
            f -= away * 0.004
            pos += np.clip(f, -30, 30) * step

    # evidence: each record once, at its first non-roll-up interest (then roll-ups), on a ring around the node
    owner: dict[str, int] = {}
    order = sorted(range(n), key=lambda k: (bool(interests[k].includes), -(interests[k].support_days or 0), interests[k].interest_id))
    for k in order:
        for e in interests[k].evidence_ids:
            if e in evidence and e not in owner:
                owner[e] = k
    records = []
    by_owner: dict[int, list[str]] = {}
    for e, k in owner.items():
        by_owner.setdefault(k, []).append(e)
    for k, ids in by_owner.items():
        ids.sort(key=lambda e: (-(evidence[e].active_days or evidence[e].weight or 1), e))
        seed = int(hashlib.sha1(interests[k].interest_id.encode()).hexdigest()[:6], 16) / 0xFFFFFF * 2 * math.pi
        for j, e in enumerate(ids):
            r = evidence[e]
            days = int(r.active_days or r.weight or 1)
            plays = int(r.plays or days)
            shown = min(plays, MAX_DOTS_PER_RECORD)
            spread = 2.1 * math.sqrt(shown) + 3
            dist = radius[k] + 8 + spread * 0.8 + 12 * math.sqrt(j)
            a = seed + j * GOLDEN
            ax, ay = pos[k][0] + dist * math.cos(a), pos[k][1] + dist * math.sin(a)
            # soft cloud: Gaussian-like radial falloff from a low-discrepancy sequence (deterministic, no randomness)
            dots = []
            for m in range(shown):
                # R2 sequence (plastic-number based): even 2D coverage, no spiral arms; Box-Muller-style radius
                u = (0.5 + (m + 1) * 0.7548776662 + seed) % 1.0
                v = (0.5 + (m + 1) * 0.5698402910 + j * 0.1) % 1.0
                rr = spread * 0.46 * math.sqrt(-2 * math.log(1 - 0.97 * u))
                th = 2 * math.pi * v
                dots.append([round(ax + rr * math.cos(th), 1), round(ay + rr * math.sin(th), 1)])
            records.append({"evidence_id": e, "interest_id": interests[k].interest_id, "kind": r.kind or r.source_type,
                            "days": days, "plays": plays, "x": round(ax, 1), "y": round(ay, 1), "spread": round(spread, 1),
                            "dots": dots})

    return {
        "nodes": [{"interest_id": i.interest_id, "x": round(float(pos[k][0]), 1), "y": round(float(pos[k][1]), 1),
                   "r": round(float(radius[k]), 1), "category": cats[k]} for k, i in enumerate(interests)],
        "anchors": {c: [round(float(anchors[c][0]), 1), round(float(anchors[c][1]), 1), round(size[c], 1)] for c in ring},
        "records": records,
        "neighbours": _neighbours(interests, sim),
    }


def _neighbours(interests: list[Interest], sim: np.ndarray, k: int = 4) -> dict[str, list[str]]:
    out = {}
    for a, i in enumerate(interests):
        ranked = sorted((b for b in range(len(interests)) if b != a and sim[a, b] >= 0.12), key=lambda b: (-sim[a, b], interests[b].interest_id))
        out[i.interest_id] = [interests[b].interest_id for b in ranked[:k]]
    return out


# ---------- organic category regions ----------

def regions(lay: dict, cell: float = 9.0, level: float = 1.0) -> dict[str, list[list[list[float]]]]:
    """Per category: closed polygons around its nodes and dots. Each grid cell belongs to the category with the highest
    density there (above a floor), so regions never overlap and their shared border runs between the two clouds."""
    nodes, records = lay["nodes"], lay["records"]
    cats = sorted({n["category"] for n in nodes}, key=CATEGORY_ORDER.index)
    if not nodes:
        return {}
    pts = [(n["x"], n["y"], n["category"], n["r"]) for n in nodes]
    cat_of = {n["interest_id"]: n["category"] for n in nodes}
    dots = [(x, y, cat_of[r["interest_id"]]) for r in records for x, y in r["dots"]]
    xs = [p[0] for p in pts] + [d[0] for d in dots]
    ys = [p[1] for p in pts] + [d[1] for d in dots]
    pad = 170
    x0, x1, y0, y1 = min(xs) - pad, max(xs) + pad, min(ys) - pad, max(ys) + pad
    gx = np.arange(x0, x1 + cell, cell)
    gy = np.arange(y0, y1 + cell, cell)
    X, Y = np.meshgrid(gx, gy)
    field = {}
    for c in cats:
        f = np.zeros_like(X)
        for x, y, cc, r in pts:
            if cc == c:
                s = r + 30
                f += np.exp(-((X - x) ** 2 + (Y - y) ** 2) / (2 * s * s))
        cd = np.array([(x, y) for x, y, cc in dots if cc == c])
        if len(cd):
            # dots: a coarse histogram blurred by a separable Gaussian (cheap for thousands of dots)
            h, _, _ = np.histogram2d(cd[:, 1], cd[:, 0], bins=[len(gy), len(gx)], range=[[y0 - cell / 2, gy[-1] + cell / 2], [x0 - cell / 2, gx[-1] + cell / 2]])
            k = np.exp(-0.5 * (np.arange(-6, 7) * cell / 17.0) ** 2)
            k /= k.sum()
            h = np.apply_along_axis(lambda v: np.convolve(v, k, mode="same"), 0, h)
            h = np.apply_along_axis(lambda v: np.convolve(v, k, mode="same"), 1, h)
            f += 0.5 * h
        field[c] = f
    out = {}
    floor = 0.22 * level  # level > 1: inner density contours (where the clouds are thick), drawn as texture
    for c in cats:
        others = np.max([field[o] for o in cats if o != c], axis=0) if len(cats) > 1 else np.zeros_like(X)
        g = np.minimum(field[c] - floor, field[c] - others)
        rings = _marching_squares(g, gx, gy)
        rings = [_chaikin(r, 3) for r in rings if len(r) >= 8]
        rings = [r for r in rings if _area(r) > (900 if level == 1.0 else 300)]
        out[c] = [[[round(x, 1), round(y, 1)] for x, y in r] for r in rings]
    return out


def _area(ring) -> float:
    return abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]))) / 2


def _chaikin(ring, rounds: int):
    for _ in range(rounds):
        out = []
        for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
            out += [(0.75 * x0 + 0.25 * x1, 0.75 * y0 + 0.25 * y1), (0.25 * x0 + 0.75 * x1, 0.25 * y0 + 0.75 * y1)]
        ring = out
    return ring[::2] if len(ring) > 400 else ring


_CASES = {1: [("l", "b")], 2: [("b", "r")], 3: [("l", "r")], 4: [("t", "r")], 5: [("l", "t"), ("b", "r")],
          6: [("t", "b")], 7: [("l", "t")], 8: [("t", "l")], 9: [("t", "b")], 10: [("t", "r"), ("l", "b")],
          11: [("t", "r")], 12: [("l", "r")], 13: [("b", "r")], 14: [("l", "b")]}


def _marching_squares(g: np.ndarray, gx: np.ndarray, gy: np.ndarray):
    """Closed contours of g = 0 (g > 0 inside). The grid border counts as outside, so every ring closes."""
    g = np.pad(g, 1, constant_values=-1.0)
    gx = np.concatenate([[gx[0] - (gx[1] - gx[0])], gx, [gx[-1] + (gx[1] - gx[0])]])
    gy = np.concatenate([[gy[0] - (gy[1] - gy[0])], gy, [gy[-1] + (gy[1] - gy[0])]])
    h, w = g.shape
    inside = g > 0

    def interp(p, q):
        (r0, c0), (r1, c1) = p, q
        a, b = g[r0, c0], g[r1, c1]
        t = a / (a - b) if a != b else 0.5
        return (float(gx[c0] + t * (gx[c1] - gx[c0])), float(gy[r0] + t * (gy[r1] - gy[r0])))

    idx = ((inside[:-1, :-1].astype(int) << 3) | (inside[:-1, 1:].astype(int) << 2)
           | (inside[1:, 1:].astype(int) << 1) | inside[1:, :-1].astype(int))
    segs: dict = {}
    for r, c in np.argwhere((idx > 0) & (idx < 15)):
        r, c = int(r), int(c)
        e = {"t": ((r, c), (r, c + 1)), "r": ((r, c + 1), (r + 1, c + 1)), "b": ((r + 1, c), (r + 1, c + 1)), "l": ((r, c), (r + 1, c))}
        for a, b in _CASES[int(idx[r, c])]:
            ka, kb = e[a], e[b]
            segs.setdefault(ka, []).append(kb)
            segs.setdefault(kb, []).append(ka)
    rings, seen = [], set()
    for start in sorted(segs):
        if start in seen:
            continue
        ring, prev, cur = [], None, start
        while cur not in seen:
            seen.add(cur)
            ring.append(interp(*cur))
            nxt = [x for x in segs[cur] if x != prev and x not in seen]
            if not nxt:
                break
            prev, cur = cur, nxt[0]
        if len(ring) >= 3:
            rings.append(ring)
    return rings


# ---------- cache + payload ----------

def visible(model: UserModel) -> list[Interest]:
    """What the universe shows: neither hidden (숨기기) nor rejected (아니에요)."""
    return [i for i in model.interests if i.status == "active" and i.validation != "rejected"]


def cache_key(model: UserModel, interests: list[Interest], evidence: dict[str, Evidence]) -> str:
    h = hashlib.sha256()
    h.update(f"{ALGORITHM}|{model.revision}|".encode())
    for i in sorted(interests, key=lambda i: i.interest_id):
        h.update(f"{i.interest_id}|{i.categories[0]}|{i.support_days}|{','.join(sorted(i.evidence_ids))}|".encode())
        h.update(_words(i).encode())
    for e in sorted(evidence):
        h.update(f"{e}:{evidence[e].active_days}|".encode())
    return h.hexdigest()[:24]


def build(model: UserModel, evidence: dict[str, Evidence], slot_dir: Path | None) -> tuple[dict, bool]:
    """(geometry, from_cache). The cache holds interest / evidence ids and coordinates only."""
    interests = visible(model)
    key = cache_key(model, interests, evidence)
    path = slot_dir / CACHE_FILE if slot_dir is not None else None
    previous = None
    if path is not None and path.is_file():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            if cached.get("key") == key:
                return cached["geometry"], True
            previous = {n["interest_id"]: [n["x"], n["y"]] for n in cached["geometry"]["nodes"]}
        except (ValueError, KeyError, TypeError):
            previous = None
    lay = layout(interests, evidence, previous)
    lay["regions"] = regions(lay)
    lay["cores"] = regions(lay, level=5.5)
    if path is not None and slot_dir.is_dir():  # never recreate a deleted slot directory
        tmp = path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"key": key, "algorithm": ALGORITHM, "revision": model.revision, "geometry": lay}, fh)
        os.replace(tmp, path)
    return lay, False
