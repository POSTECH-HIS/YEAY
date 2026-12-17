"""Synthetic test personas (tests/fixtures/personas.json; invented titles, no real person's data), seeded into ordinary
profile slots. Test fixtures only: the app has no built-in personas since 2026-11-19. Interest ids are stable
(`s_<persona>_<n>`), confidence comes from the real conf-v1 formula at a fixed reference date."""
import json
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from app.usermodel.confidence import compute
from app.usermodel.schemas import BuildInfo, Evidence, Interest, UserModel
from app.usermodel.store import UserModelStore

FIXTURE = Path(__file__).parent / "fixtures" / "personas.json"
REFERENCE = datetime(2026, 11, 1, tzinfo=timezone.utc)


def _build(key: str, raw: dict) -> tuple[UserModel, list[Evidence]]:
    interests, evidence = [], []
    for n, it in enumerate(raw["interests"], start=1):
        items = [Evidence(evidence_id=f"e_{key}_{n}_{m}", source_type=source, title=title, channel_title=channel,
                          timestamp=REFERENCE - timedelta(days=days))
                 for m, (title, channel, source, days) in enumerate(it["evidence"], start=1)]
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
    return UserModel(created_at=REFERENCE, updated_at=REFERENCE, sources=[], build=BuildInfo(), interests=interests), evidence


@lru_cache(maxsize=1)
def _raw() -> dict:
    return {k: v for k, v in json.loads(FIXTURE.read_text(encoding="utf-8")).items() if not k.startswith("_")}


def persona(key: str) -> tuple[UserModel, list[Evidence]]:
    """(model, evidence) of 'persona_a' / 'persona_b' (fresh copies)."""
    return _build(key, _raw()[key])


def label(key: str) -> str:
    return _raw()[key]["label"]


def seed(lib, key: str) -> str:
    """A profile slot holding the persona's model and evidence; returns the slot id."""
    slot = lib.create(label(key)[:20])["id"]
    model, evidence = persona(key)
    UserModelStore(lib.store(slot).dir).save(model, evidence)
    return slot


def bind(client, lib, sid: str, speaker: str, key: str, headers=None):
    """Seed the persona into a slot and bind it to the session's participant (PUT .../participants/{speaker})."""
    slot = seed(lib, key)
    return client.put(f"/api/shared/{sid}/participants/{speaker}", json={"kind": "profile", "ref": slot}, headers=headers or {})
