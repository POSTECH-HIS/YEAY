"""Stage 6: export only the interests the participant marked Keep.

Hidden / Not-me interests are excluded entirely (not even their names), so
the file handed to the conversation-topic module carries only what the
participant approved. Decision counts are included for analysis.
Kept interests are exported in detail (rationale, evidence with sample titles
and counts): the downstream topic recommender picks what it needs.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

from yeay_profiler.inference.schema import Interest
from yeay_profiler.review import ReviewState

SCHEMA_VERSION = "1.2"  # 1.1: 5 top categories + sub_category, culture, includes; 1.2: aliases


def build_profile(
    interests: list[Interest],
    review: ReviewState,
    period: tuple[date, date],
    model: str | None = None,
    now: datetime | None = None,
) -> dict:
    kept = [i for i in interests if review.decisions.get(i.id) == "keep"]
    names = {i.id: i.name for i in kept}
    kept.sort(key=lambda i: (-i.support_days, i.name))
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": (now or datetime.now(timezone.utc)).isoformat(),
        "source": "youtube_takeout_watch_history",
        "period": {"start": period[0].isoformat(), "end": period[1].isoformat()},
        "model": model,
        "review_summary": review.counts([i.id for i in interests]),
        "interests": [
            {
                "id": i.id,
                "name": i.name,
                "aliases": i.aliases,  # other spellings merged in ('IU' for '아이유')
                "category": i.category,
                "sub_category": i.sub_category,
                "culture": i.culture,
                # roll-up members by name, only those also kept (hidden names never leave)
                "includes": [names[m] for m in i.member_ids if m in names],
                "source": i.source,
                "description": i.description,
                "rationale": i.rationale,
                "confidence": i.confidence,
                "support_days": i.support_days,
                "evidence": [
                    {"kind": e.kind, "label": e.label, "detail": e.detail,
                     "active_days": e.active_days, "plays": e.plays, "url": e.url}
                    for e in i.evidence
                ],
            }
            for i in kept
        ],
    }


def write_profile(profile: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
