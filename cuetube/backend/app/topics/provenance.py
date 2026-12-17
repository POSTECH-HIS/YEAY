"""Provenance of one suggestion: what the model wrote vs what stored data and the conversation verify.

model_generated  text the LLM produced (topic wording, type) and what it *claimed* to use (cited turns, cited interest).
verified         facts checked by code: the cited turns exist (with their text), the cited interest was retrieved for
                 this round (link: connection type, matched words, turns, speakers), its owner, data source kind,
                 confidence and evidence count. A cited turn or interest that does not check out is listed under
                 `unverified_claims`, never shown as evidence.
Video titles are not included here (they are personal data); the evidence endpoint returns them per viewer.
"""

from datetime import datetime, timezone

from ..chat.participants import COMMON_KINDS, split_id
from ..usermodel.schemas import UserModel
from .rank import Candidate


def build(c: Candidate, turns: list, model: UserModel | None, pair_connections: list[dict] | None = None) -> dict:
    n_turns = len(turns)
    cited = list(c.cited_turns if c.cited_turns is not None else c.context_turns)
    good_turns = [n for n in cited if 1 <= n <= n_turns]
    unverified: list[str] = [f"turn {n}" for n in cited if n not in good_turns]
    conversation = [{"n": n, "speaker": turns[n - 1].speaker, "text": turns[n - 1].text} for n in good_turns]
    interest = None
    link = c.link
    if c.interest_id and link is None:
        unverified.append(f"interest {c.interest_id}")  # cited but not offered (link_stripped)
    if link is not None:
        it = next((i for i in (model.interests if model else []) if i.interest_id == link.interest_id), None)
        owner, raw = split_id(link.interest_id)
        partner = None
        for pc in pair_connections or []:
            if pc["kind"] in COMMON_KINDS and link.interest_id in (pc["a"], pc["b"]):
                partner = {"kind": pc["kind"], "bridge": pc.get("bridge"),
                           "partner_interest": pc["b_name"] if link.interest_id == pc["a"] else pc["a_name"]}
                break
        interest = {
            "participant": link.owner or owner, "interest_id": raw, "name": link.name,
            "data_source": link.data_source, "confidence": round(link.confidence, 3),
            "evidence_count": it.evidence_count if it else 0,
            "evidence_sources": dict(it.evidence_sources) if it else {},
            "engagement": it.engagement_type if it else None,
            "validation": it.validation if it else None,  # the person's answer at the time ("confirmed" / "unsure" / None)
            "connection": {"type": link.connection_type, "matched_terms": link.matched_terms[:5],
                           "matched_turns": link.matched_turns[-5:], "mentioned_by": link.mentioned_by, "bridge": link.bridge},
            "partner_link": partner,
        }
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model_generated": {"topic": c.topic, "type": c.type, "cited_turns": cited, "cited_interest": c.interest_id or None},
        "verified": {"conversation": conversation, "interest": interest},
        "unverified_claims": unverified,
        "basis": "conversation+interest" if interest and conversation else "interest" if interest else "conversation",
    }
