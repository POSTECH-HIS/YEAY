"""Fallback topic: one card for a lull that got none (2026-12-14, midterm feedback: "when nothing in common fits, offer
something broader: one person's nearest interest or a universal icebreaker").

Used by ConversationService after a round that ran and left no card while the talk is in a lull (topics/flow
"needs_help"). Deterministic, no model call, so it adds no waiting. In order:
  1. with personalization on: an interest of A or B that is shareable (the person allowed showing it), active, not
     rejected, not sensitive and confident enough; one both people have (same interest) first, then one linked to the
     other person's interests (bridge / close in meaning), then the most confident. The
     topic invites the other person in ("<interest>의 매력"), so one person's interest becomes something to discover
     together, never a claim about what they did.
  2. otherwise a universal icebreaker.
A topic suggested in the last REPEAT_WINDOW suggestions is skipped. Private interests never become a fallback (the topic
would name them on the shared phone).
"""

import uuid
from datetime import datetime, timezone

from ..chat.participants import COMMON_KINDS, prefixed
from ..chat.schemas import Suggestion
from ..usermodel.confidence import MIN_CONFIDENCE_FOR_RECOMMENDATION
from ..usermodel.schemas import UserModel
from ..usermodel.taxonomy import sensitive_reason
from .context import similar
from .rank import REPEAT_WINDOW, format_ok, mostly_english

ICEBREAKERS_KO = ["요즘 빠져 있는 것", "주말에 주로 하는 일", "최근 맛있게 먹은 음식", "가 보고 싶은 여행지",
                  "요즘 자주 듣는 노래", "최근 웃겼던 일", "어릴 때 꿈"]
ICEBREAKERS_EN = ["Something you're into lately", "Weekend routines", "A great recent meal", "A place you want to visit",
                  "Songs on repeat", "Something funny lately", "Childhood dreams"]


def _interest_topic(name: str, english: bool) -> str:
    return f"What's fun about {name}" if english else f"{name}의 매력"


def pick(models: dict[str, UserModel], pair_connections: list[dict], history: list[str], turns: list,
         personalized: bool, data_source=lambda owner: None) -> Suggestion | None:
    recent = history[-REPEAT_WINDOW:]
    english = mostly_english([t.text for t in turns])
    fresh = lambda topic: not any(similar(topic, h) for h in recent)  # noqa: E731
    if personalized:
        rank = {"same": 2, "bridge": 1, "related": 1}
        common: dict[str, tuple[int, dict]] = {}  # interest id -> (closeness, the connection)
        for pc in pair_connections:
            if pc["kind"] in COMMON_KINDS:
                for x in (pc["a"], pc["b"]):
                    if rank[pc["kind"]] > common.get(x, (0, {}))[0]:
                        common[x] = (rank[pc["kind"]], pc)
        options = []
        for owner, model in sorted(models.items()):
            for i in model.interests:
                if (i.status == "active" and i.validation != "rejected" and i.visibility == "shareable"
                        and i.confidence >= MIN_CONFIDENCE_FOR_RECOMMENDATION and not sensitive_reason(i.canonical_name)):
                    closeness, pc = common.get(prefixed(owner, i.interest_id), (0, None))
                    options.append((closeness, i.confidence, owner, i, pc))
        options.sort(key=lambda o: (o[0], o[1]), reverse=True)
        for closeness, _, owner, i, pc in options:
            topic = _interest_topic(i.canonical_name, english)
            if format_ok(topic, english) and fresh(topic):
                return _card(topic, owner, i, pc, data_source(owner))
    for topic in (ICEBREAKERS_EN if english else ICEBREAKERS_KO):
        if fresh(topic):
            return _card(topic)
    return None


def _card(topic: str, owner: str | None = None, interest=None, pc: dict | None = None, data_source: str | None = None) -> Suggestion:
    verified_interest = None
    if interest is not None:
        verified_interest = {
            "participant": owner, "interest_id": interest.interest_id, "name": interest.canonical_name,
            "data_source": data_source, "confidence": round(interest.confidence, 3),
            "evidence_count": interest.evidence_count, "evidence_sources": dict(interest.evidence_sources),
            "engagement": interest.engagement_type, "validation": interest.validation,
            "connection": {"type": "none", "matched_terms": [], "matched_turns": [], "mentioned_by": [], "bridge": None},
            # the same interest on both sides is shown as such (routes._redact drops it when the other side's is private)
            "partner_link": {"kind": "same", "bridge": None,
                             "partner_interest": pc["b_name"] if pc["a"].startswith(f"{owner}:") else pc["a_name"]}
            if pc is not None and pc["kind"] == "same" else None,
        }
        other = "B" if owner == "A" else "A"
        name = interest.canonical_name
        explanation = (f"대화가 잠시 멈춰서, 두 사람이 함께 관심 있는 '{name}'에서 고른 주제예요" if pc is not None and pc["kind"] == "same"
                       else f"대화가 잠시 멈춰서, {owner}의 관심사 '{name}'에서 고른 주제예요. {other}의 관심사와도 이어져요" if pc is not None
                       else f"대화가 잠시 멈춰서, {owner}의 관심사 '{name}'를 {other}가 알아갈 수 있는 주제로 골랐어요")
    else:
        explanation = "대화가 잠시 멈춰서 고른, 누구나 이야기할 수 있는 주제예요"
    return Suggestion(
        topic=topic, type="transition", basis="interest" if interest is not None else "conversation",
        interest=interest.canonical_name if interest is not None else None, id=uuid.uuid4().hex[:10], source="fallback",
        related_interest_ids=[prefixed(owner, interest.interest_id)] if interest is not None and owner else [],
        explanation=explanation,
        provenance={
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "model_generated": {"topic": topic, "type": "transition", "cited_turns": [], "cited_interest": None},
            "verified": {"conversation": [], "interest": verified_interest},
            "unverified_claims": [],
            "basis": "interest" if interest is not None else "conversation",
            "fallback": True,
        },
    )
