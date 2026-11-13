"""Scenario scripts (data/scenarios.json): loaded once, validated."""

import json
from dataclasses import dataclass, field
from functools import lru_cache

from .samples import DATA, samples


@dataclass(frozen=True)
class Scenario:
    id: str
    letter: str
    title: str
    situation: str
    goal: str
    roles: dict
    owner_model: str
    turns: list[tuple[str, str]]
    expected: list[str]
    checks: list[str]
    partner_model: str | None = None
    lanes: list[dict] = field(default_factory=list)

    def meta(self) -> dict:
        return {"id": self.id, "letter": self.letter, "title": self.title, "situation": self.situation, "turns": len(self.turns),
                "two_users": self.partner_model is not None}


def default_lanes(partner: bool) -> list[dict]:
    lanes = [{"id": "context", "label": "대화 맥락만", "condition": "context_only", "speaker": "A", "model": None},
             {"id": "personal", "label": "대화 + 내 YouTube", "condition": "context_youtube", "speaker": "A", "model": "owner"}]
    if partner:
        lanes.append({"id": "partner", "label": "대화 + 상대 YouTube (기기 B)", "condition": "context_youtube", "speaker": "B", "model": "partner"})
    return lanes


@lru_cache(maxsize=1)
def scenarios() -> dict[str, Scenario]:
    raw = json.loads((DATA / "scenarios.json").read_text(encoding="utf-8"))
    known = samples()
    out = {}
    for s in raw["scenarios"]:
        turns = [(sp, text) for sp, text in s["turns"]]
        assert all(sp in ("A", "B") and text.strip() for sp, text in turns), s["id"]
        assert s["owner_model"] in known and (s.get("partner_model") in (None, *known)), s["id"]
        out[s["id"]] = Scenario(id=s["id"], letter=s["letter"], title=s["title"], situation=s["situation"], goal=s["goal"],
                                roles=s["roles"], owner_model=s["owner_model"], partner_model=s.get("partner_model"),
                                turns=turns, expected=s["expected"], checks=s["checks"], lanes=default_lanes(bool(s.get("partner_model"))))
    return out
