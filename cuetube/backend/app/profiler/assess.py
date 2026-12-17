"""Quality assessment of inferred interests (app addition, 2026-11-18; docs/ARCHITECTURE.md §8).

Runs after consolidation, identity merge and the culture roll-up. Deterministic (no model call). For every interest it
records what the label rests on and caps the label conservatively:

  evidence_items   evidence records cited
  sources          independent sources: distinct channels / artists (a video counts as its channel)
  support_days     sum of the evidence's active days (as before)
  top_share        share of support_days carried by the single strongest record
  grounded         share of records that mention a specific word of the name (lexical proxy; None for generic names)

  flags and caps (a cap only ever lowers the label; watch counts never raise it):
    thin            support_days < THIN_DAYS                       -> low
    single_source   one channel (not an artist interest named after that artist):
                      support_days < SINGLE_SOURCE_LOW_DAYS -> low, otherwise at most medium
    concentrated    one record carries >= CONCENTRATED_SHARE of the support (2+ records) -> at most medium
    description_echo  the model's description says nothing beyond the name -> replaced by an evidence summary
Cultural-Affinity roll-ups are judged by their members (already required >= 2), so only `thin` applies to them.
Thresholds are design values, not fitted; they make the label a statement about evidence, not a probability.
"""
from __future__ import annotations

import re

from .quality import GENERIC_WORDS, grounding, is_generic, name_words, norm_name
from .schema import Interest

THIN_DAYS = 3
SINGLE_SOURCE_LOW_DAYS = 5
CONCENTRATED_SHARE = 0.8
RANK = {"low": 0, "medium": 1, "high": 2}
_WORD = re.compile(r"[가-힣A-Za-z0-9]+")


def _source_key(e) -> str:
    if e.kind in ("channel", "artist", "subscription"):
        return f"{e.kind}:{e.label.strip().lower()}"
    return f"channel:{(e.detail or e.label).strip().lower()}"  # a video / liked / saved item: its channel


def _cap(label: str, cap: str) -> str:
    return label if RANK[label] <= RANK[cap] else cap


def _echoes(name: str, description: str) -> bool:
    """True when the description has no content beyond the name and filler words."""
    name_keys = {w for w in name_words(name)} | {norm_name(name)}
    rest = [w for w in _WORD.findall(description.lower()) if w not in name_keys and w not in GENERIC_WORDS
            and not any(w.startswith(k) for k in name_keys if len(k) >= 2)]
    return len("".join(rest)) < 8


def description_echoes(name: str, description: str) -> bool:
    """The rule assess() applies to a description (used again when a deferred description arrives)."""
    return not description.strip() or _echoes(name, description)


def evidence_summary(i: Interest, sources: int) -> str:
    kinds = {"channel": "채널", "video": "영상", "artist": "아티스트", "liked": "좋아요한 영상", "saved": "재생목록 영상",
             "subscription": "구독 채널"}
    present = [kinds[k] for k in dict.fromkeys(e.kind for e in i.evidence) if k in kinds]
    return (f"{' · '.join(present)} 기록 {len(i.evidence)}개(출처 {sources}곳, 모두 {i.support_days}일)에서 "
            f"반복해서 나타난 관심사예요.")


def assess(i: Interest) -> Interest:
    support = max(i.support_days, 0)
    sources = len({_source_key(e) for e in i.evidence})
    top = max((e.active_days for e in i.evidence), default=0)
    top_share = round(top / support, 2) if support else 1.0
    texts = [f"{e.label} {e.detail or ''}" for e in i.evidence]
    grounded = grounding(i.name, texts)
    artist_named = any(e.kind == "artist" and norm_name(e.label) == norm_name(i.name) for e in i.evidence)
    flags: list[str] = []
    label = i.confidence
    rollup = bool(i.member_ids)
    if support < THIN_DAYS:
        flags.append("thin")
        label = "low"
    if not rollup:
        if sources <= 1 and not artist_named:
            flags.append("single_source")
            label = _cap(label, "low" if support < SINGLE_SOURCE_LOW_DAYS else "medium")
        if len(i.evidence) >= 2 and top_share >= CONCENTRATED_SHARE:
            flags.append("concentrated")
            label = _cap(label, "medium")
    description = i.description
    if description_echoes(i.name, description):
        flags.append("description_echo")
        description = evidence_summary(i, sources)
    quality = {"evidence_items": len(i.evidence), "sources": sources, "support_days": support, "top_share": top_share,
               "grounded": None if grounded is None else round(grounded, 2), "generic": is_generic(i.name),
               "label_before": i.confidence, "flags": flags}
    return i.model_copy(update={"confidence": label, "description": description, "quality": quality})


def assess_all(interests: list[Interest]) -> list[Interest]:
    return [assess(i) for i in interests]
