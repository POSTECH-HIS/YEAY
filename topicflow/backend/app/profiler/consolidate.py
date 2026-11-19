"""Deterministic consolidation of per-chunk candidates (chunked / local mode).

Small models are decent at spotting specific interests inside a chunk but
bad at the abstraction-heavy merge step (they collapse everything into
category names). So the merge is done in code:

1. drop generic names ("게임 콘텐츠", "예능 프로그램")
2. trim evidence to items that lexically mention the interest, when any do
3. merge candidates that are the same interest (same normalised name, one name
   containing the other when only decoration words differ or the evidence is shared,
   or heavily overlapping evidence), then trim the merged evidence again against all
   of the cluster's names
4. drop interests resting on a single one-off view, rank by support
   (distinct evidence active days) and keep the top N
Category is a majority vote; confidence comes from how often and how strongly
the interest was supported, not from the model's self-report.

Added in the app (2026-11-18, docs/ARCHITECTURE.md §8):
- the other names a cluster absorbed are kept (`Consolidated.merged`) and become aliases, so each merge stays
  explainable and the conversation can still match them;
- category reservation: support ranks media far above everything else in a media-heavy history (real sample 1:
  13 of 15 interests Entertainment & Media), so the top N would never contain a learning or lifestyle interest the
  evidence does support. Each of the fixed top categories gets up to RESERVED_PER_TOP slots for its best clusters
  (they still need MIN_SUPPORT), replacing the weakest clusters of the most represented category. N is unchanged,
  so this costs no extra model calls.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from .identity import core_key
from .quality import GENERIC_WORDS, is_generic, name_words, norm_name
from .schema import TOP_OF, Evidence, LLMCandidate

MAX_EVIDENCE = 8
MIN_SUPPORT = 2  # one video watched on one day is not an interest
RESERVED_PER_TOP = 2  # slots each top category may claim inside the top N (design value)


@dataclass
class Cluster:
    names: Counter = field(default_factory=Counter)
    categories: Counter = field(default_factory=Counter)
    evidence_ids: list[str] = field(default_factory=list)
    mentions: int = 0  # how many chunk candidates support this interest

    @property
    def name(self) -> str:
        # Most frequent name; ties -> shortest (usually the core entity: '리센느' over '리센느 팬덤').
        return min(self.names, key=lambda n: (-self.names[n], len(n), n))

    def key(self) -> str:
        return norm_name(self.name)


def _specific_words(name: str) -> list[str]:
    return [w for w in name_words(name) if w not in GENERIC_WORDS and len(w) >= 2]


def _mentions(names: str | list[str], ev: Evidence) -> bool:
    text = f"{ev.label} {ev.detail or ''}".lower().replace(" ", "")
    names = [names] if isinstance(names, str) else names
    return any(w in text for n in names for w in _specific_words(n))


def trim_evidence(names: str | list[str], ids: list[str], lookup: dict[str, Evidence]) -> list[str]:
    """Keep only evidence that mentions the interest when any item does; otherwise
    keep everything (lexical check can't judge, e.g. song titles, 'IU' vs '아이유').

    An 8B model pads evidence lists with unrelated videos ('무빙' came with a vlog,
    a lunchbox video and a cat video); one item naming the interest is enough to
    tell which ones are real."""
    valid = [i for i in dict.fromkeys(ids) if i in lookup]
    grounded = [i for i in valid if _mentions(names, lookup[i])]
    return grounded or valid


def _overlap(a: Cluster, b: Cluster) -> float:
    ea, eb = set(a.evidence_ids), set(b.evidence_ids)
    return len(ea & eb) / min(len(ea), len(eb)) if ea and eb else 0.0


def _text(e: Evidence) -> str:
    return f"{e.label} {e.detail or ''}".lower().replace(" ", "")


def _used_together(short: Cluster, extra: str, lookup: dict[str, Evidence] | None) -> bool:
    """The shorter name's own records mostly carry the longer name's extra words too: the two names are used for the
    same thing (real sample 2: 3 of 5 records of the short name contain the extra word, 3 of 4 of the long name's
    contain the short name). Extra parts under 2 characters never count ('러닝' + '화' would match '영화')."""
    if lookup is None or len(extra) < 2:
        return False
    texts = [_text(lookup[i]) for i in short.evidence_ids if i in lookup]
    return bool(texts) and 2 * sum(extra in t for t in texts) >= len(texts)


def _same(a: Cluster, b: Cluster, lookup: dict[str, Evidence] | None = None) -> bool:
    """Same interest under two names. One name containing the other is not enough on its own (2026-11-19): '러닝' ⊂
    '러닝화', '커피' ⊂ '커피 브루잉' are a broad interest and a narrower one, and merging them loses the narrower one.
    A containment pair is merged when
    - the longer name only adds decoration / generic words ('에스파 직캠', '아이유 노래': same core name), or
    - the two cite largely the same records (>= half of the smaller one's evidence), or
    - the shorter name's records mostly mention the longer name's extra words as well (`_used_together`)."""
    ka, kb = a.key(), b.key()
    if ka == kb:
        return True
    (short_c, short), (_, long_) = sorted(((a, ka), (b, kb)), key=lambda x: len(x[1]))
    if len(short) >= 2 and short in long_:
        ca, cb = core_key(a.name), core_key(b.name)
        return (bool(ca) and ca == cb or _overlap(a, b) >= 0.5
                or _used_together(short_c, long_.replace(short, "", 1), lookup))
    return _overlap(a, b) >= 0.75


def _support(ids: list[str], lookup: dict[str, Evidence]) -> int:
    return sum(lookup[i].active_days for i in ids)


@dataclass
class Consolidated:
    name: str
    category: str  # fine label, majority vote over the chunk candidates
    evidence_ids: list[str]
    confidence: str
    support: int
    mentions: int
    merged: list[str] = field(default_factory=list)  # other candidate names merged into this one


def consolidate(
    candidates: list[LLMCandidate], lookup: dict[str, Evidence], top_n: int = 20
) -> list[tuple[str, str, list[str], str]]:
    """Returns [(name, category, evidence_ids, confidence)], strongest first."""
    return [(c.name, c.category, c.evidence_ids, c.confidence) for c in consolidate_detailed(candidates, lookup, top_n)]


def _select(ranked: list[Consolidated], top_n: int) -> list[Consolidated]:
    """Top N by support, then each top category claims up to RESERVED_PER_TOP slots for its best clusters,
    replacing the weakest clusters of the most represented category."""
    chosen = ranked[:top_n]
    rest = ranked[top_n:]
    top = lambda c: TOP_OF.get(c.category, "Entertainment & Media")  # noqa: E731
    for cat in dict.fromkeys(top(c) for c in rest):
        have = sum(top(c) == cat for c in chosen)
        for cand in [c for c in rest if top(c) == cat][: max(0, RESERVED_PER_TOP - have)]:
            counts = Counter(top(c) for c in chosen)
            biggest = max(counts, key=lambda k: (counts[k], k != cat))
            if counts[biggest] <= RESERVED_PER_TOP:
                break  # nothing over-represented left to give up a slot
            weakest = min((c for c in chosen if top(c) == biggest), key=lambda c: (c.support, c.mentions))
            chosen.remove(weakest)
            chosen.append(cand)
    return sorted(chosen, key=lambda c: (-c.support, c.name))


def consolidate_detailed(
    candidates: list[LLMCandidate], lookup: dict[str, Evidence], top_n: int = 20
) -> list[Consolidated]:
    clusters: list[Cluster] = []
    for c in candidates:
        if is_generic(c.name):
            continue
        ids = trim_evidence(c.name, c.evidence_ids, lookup)
        if not ids:
            continue
        new = Cluster(names=Counter({c.name.strip(): 1}), categories=Counter({c.category: 1}),
                      evidence_ids=ids, mentions=1)
        for cl in clusters:
            if _same(cl, new, lookup):
                cl.names.update(new.names)
                cl.categories.update(new.categories)
                cl.evidence_ids = list(dict.fromkeys(cl.evidence_ids + ids))
                cl.mentions += 1
                break
        else:
            clusters.append(new)

    out = []
    for cl in clusters:
        # merging pools evidence picked for other names ('마블 영화' -> '스파이더맨'): re-check it
        ids = trim_evidence(list(cl.names), cl.evidence_ids, lookup)
        ids = sorted(ids, key=lambda i: -lookup[i].active_days)[:MAX_EVIDENCE]
        support = _support(ids, lookup)
        if support < MIN_SUPPORT:
            continue
        if cl.mentions >= 2 and support >= 10:
            conf = "high"
        elif cl.mentions >= 2 or support >= 8:
            conf = "medium"
        else:
            conf = "low"
        name = cl.name
        merged = [n for n in cl.names if norm_name(n) != norm_name(name)]
        out.append(Consolidated(name, cl.categories.most_common(1)[0][0], ids, conf, support, cl.mentions, merged))
    out.sort(key=lambda c: (-c.support, c.name))
    return _select(out, top_n)
