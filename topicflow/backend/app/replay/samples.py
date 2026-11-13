"""Synthetic sample User Models (data/samples.json). Clearly labelled as samples; never mixed with real profiles.

Confidence is computed with the real conf-v1 formula from the sample evidence, relative to a fixed reference date, so a
replay is reproducible. Interest ids are stable (`s_<persona>_<n>`)."""

import json
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from ..usermodel.confidence import compute
from ..usermodel.schemas import Evidence, Interest, UserModel

DATA = Path(__file__).parent / "data"
REFERENCE = datetime(2026, 11, 1, tzinfo=timezone.utc)


class SampleSource:
    """UserModelSource for one sample persona (what ConversationService needs: model, evidence, a name)."""

    synthetic = True

    def __init__(self, key: str, label: str, description: str, model: UserModel, evidence: list[Evidence]):
        self.key, self.label, self.description = key, label, description
        self._model = model
        self._evidence = {e.evidence_id: e for e in evidence}

    def model(self, slot: str | None = None) -> UserModel:
        return self._model

    def evidence_by_ids(self, ids: list[str]) -> list[Evidence]:
        return [self._evidence[i] for i in ids if i in self._evidence]

    def active_name(self) -> str:
        return self.label


def _build(key: str, raw: dict) -> SampleSource:
    interests, evidence = [], []
    for n, it in enumerate(raw["interests"], start=1):
        items = []
        for m, (title, channel, source, days) in enumerate(it["evidence"], start=1):
            items.append(Evidence(evidence_id=f"e_{key}_{n}_{m}", source_type=source, title=title, channel_title=channel,
                                  timestamp=REFERENCE - timedelta(days=days)))
        score, breakdown = compute(it["name"], items, REFERENCE)
        sources: dict[str, int] = {}
        for e in items:
            sources[e.source_type] = sources.get(e.source_type, 0) + 1
        interests.append(Interest(
            interest_id=f"s_{key}_{n}", canonical_name=it["name"], categories=it["categories"], related_topics=it["related"],
            evidence_ids=[e.evidence_id for e in items], evidence_count=len(items), evidence_sources=sources,
            confidence=score, confidence_breakdown=breakdown, engagement_type=it["engagement"],
            first_seen=min(e.timestamp for e in items), last_seen=max(e.timestamp for e in items),
            recency_days=min(d for *_, d in it["evidence"]), inferred_at=REFERENCE, updated_at=REFERENCE))
        evidence.extend(items)
    model = UserModel(created_at=REFERENCE, updated_at=REFERENCE, sources=[], build={}, interests=interests)
    return SampleSource(key, raw["label"], raw["description"], model, evidence)


@lru_cache(maxsize=1)
def samples() -> dict[str, SampleSource]:
    raw = json.loads((DATA / "samples.json").read_text(encoding="utf-8"))
    return {k: _build(k, v) for k, v in raw.items() if not k.startswith("_")}


def summary(source) -> dict:
    """What the replay screen shows about a model: interests with category, engagement, evidence strength (no titles)."""
    model = source.model()
    return {
        "key": getattr(source, "key", "profile"), "label": source.active_name(), "synthetic": getattr(source, "synthetic", False),
        "description": getattr(source, "description", ""),
        "interests": [] if model is None else [
            {"name": i.canonical_name, "categories": i.categories, "engagement": i.engagement_type, "confidence": i.confidence,
             "evidence_count": i.evidence_count, "related_topics": i.related_topics[:4], "confirmed": i.user_confirmed, "status": i.status}
            for i in sorted(model.interests, key=lambda i: -i.confidence)],
    }
