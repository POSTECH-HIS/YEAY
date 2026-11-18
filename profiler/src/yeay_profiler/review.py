"""Stage 5: the participant's Keep / Hide / Not me decisions.

- keep:   correct, OK to use as a conversation topic
- hide:   correct, but I don't want it used/shared
- not_me: the inference is wrong

Every change is also appended to a history log: how participants revise
their judgements is research data in itself.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

Decision = Literal["keep", "hide", "not_me"]
DECISION_LABELS: dict[str, str] = {"keep": "Keep", "hide": "Hide", "not_me": "Not me"}


class DecisionEvent(BaseModel):
    interest_id: str
    decision: Decision | None  # None = cleared
    at: datetime


class ReviewState(BaseModel):
    decisions: dict[str, Decision] = Field(default_factory=dict)
    history: list[DecisionEvent] = Field(default_factory=list)

    def set(self, interest_id: str, decision: Decision | None, now: datetime | None = None) -> bool:
        """Record a decision; returns False if nothing changed."""
        if self.decisions.get(interest_id) == decision:
            return False
        if decision is None:
            self.decisions.pop(interest_id, None)
        else:
            self.decisions[interest_id] = decision
        self.history.append(DecisionEvent(
            interest_id=interest_id, decision=decision, at=now or datetime.now(timezone.utc)))
        return True

    def counts(self, interest_ids: list[str]) -> dict[str, int]:
        c = {"keep": 0, "hide": 0, "not_me": 0, "undecided": 0}
        for i in interest_ids:
            c[self.decisions.get(i, "undecided")] += 1
        return c

    @classmethod
    def load(cls, path: Path) -> "ReviewState":
        if path.exists():
            return cls.model_validate_json(path.read_text(encoding="utf-8"))
        return cls()

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(self.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(path)  # atomic: a crash mid-write never corrupts saved decisions
