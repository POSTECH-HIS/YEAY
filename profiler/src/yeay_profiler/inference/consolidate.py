"""Deterministic consolidation of per-chunk candidates (chunked / local mode).

Small models are decent at spotting specific interests inside a chunk but
bad at the abstraction-heavy merge step (they collapse everything into
category names). So the merge is done in code:

1. drop generic names ("게임 콘텐츠", "예능 프로그램")
2. trim evidence to items that lexically mention the interest, when any do
3. merge candidates that are the same interest (same normalised name, one name
   containing the other, or heavily overlapping evidence), then trim the merged
   evidence again against all of the cluster's names
4. drop interests resting on a single one-off view, rank by support
   (distinct evidence active days) and keep the top N
Category is a majority vote; confidence comes from how often and how strongly
the interest was supported, not from the model's self-report.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from yeay_profiler.inference.quality import GENERIC_WORDS, is_generic, name_words, norm_name
from yeay_profiler.inference.schema import Evidence, LLMCandidate

MAX_EVIDENCE = 8
MIN_SUPPORT = 2  # one video watched on one day is not an interest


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


def _same(a: Cluster, b: Cluster) -> bool:
    ka, kb = a.key(), b.key()
    if ka == kb:
        return True
    short, long_ = sorted((ka, kb), key=len)
    if len(short) >= 2 and short in long_:  # '리센느' ⊂ '리센느원이'
        return True
    ea, eb = set(a.evidence_ids), set(b.evidence_ids)
    return bool(ea and eb) and len(ea & eb) / min(len(ea), len(eb)) >= 0.75


def _support(ids: list[str], lookup: dict[str, Evidence]) -> int:
    return sum(lookup[i].active_days for i in ids)


def consolidate(
    candidates: list[LLMCandidate], lookup: dict[str, Evidence], top_n: int = 20
) -> list[tuple[str, str, list[str], str]]:
    """Returns [(name, category, evidence_ids, confidence)], strongest first."""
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
            if _same(cl, new):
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
        out.append((cl.name, cl.categories.most_common(1)[0][0], ids, conf, support))
    out.sort(key=lambda x: (-x[4], x[0]))
    return [(n, cat, ids, conf) for n, cat, ids, conf, _ in out[:top_n]]
