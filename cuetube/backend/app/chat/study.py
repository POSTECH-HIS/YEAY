"""Two-person study summary (2026-11-30): what one session gives a with / without interests comparison.

Counts only, from what is already stored: every card shown (recommendations table, with the condition it was made under
and the people's answer on the phone: "talked" / "skip") and the lifecycle events. No transcript text, no interest names.
A card shown before 2026-11-30 has no condition and is counted under "unknown".
"""
from __future__ import annotations

from .schemas import Suggestion


def summary(session, cards: list[Suggestion], events: list[dict]) -> dict:
    by: dict[str, dict] = {}
    for c in cards:
        k = c.condition or "unknown"
        row = by.setdefault(k, {"cards": 0, "interest_cards": 0, "talked": 0, "skip": 0, "unanswered": 0,
                                "talked_interest": 0, "talked_conversation": 0})
        personal = bool((c.provenance or {}).get("verified", {}).get("interest"))
        row["cards"] += 1
        row["interest_cards"] += personal
        if c.feedback == "talked":
            row["talked"] += 1
            row["talked_interest" if personal else "talked_conversation"] += 1
        elif c.feedback == "skip":
            row["skip"] += 1
        else:
            row["unanswered"] += 1
    for row in by.values():
        answered = row["talked"] + row["skip"]
        row["talked_rate"] = round(row["talked"] / answered, 3) if answered else None
    info = session.recommendation
    return {
        "session_id": session.id,
        "status": session.status,
        "turns": len(session.turns),
        "condition_now": session.condition,
        "pair_state": info.pair_state if info is not None else None,
        "by_condition": by,
        "feedback_events": sum(1 for e in events if e.get("kind") == "card_feedback"),
    }
