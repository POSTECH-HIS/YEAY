"""Representation design space, stage 1: semantic decomposition of ONE locked social suggestion (decompose-v1).

The decomposition is the stable reference every later representation is planned, encoded and validated against, so
the representation stages never re-interpret the whole conversation (docs/CUE_REPRESENTATION_RATIONALE.md).

The local model proposes the components (action from the fixed social-act vocabulary, referent, target, a typed
relation, essential vs optional meaning, constraints, uncertainty, what the suggestion does not prescribe) together
with explicit *claims*, each labelled observed / inferred / hypothetical and tied to utterance ids. Code owns
everything that can be checked:

- claim ids must be visible utterances (hallucinated ids are dropped and reported, never repaired);
- an "observed" claim with no lexical overlap with the cited utterance is downgraded to "inferred" (reported);
- referent and relation endpoints are checked against the conversation (grounded / not found);
- a relation's direction and drawing layout come from the relation TYPE table below, not from the model, so an edge
  always has a documented meaning and nothing becomes bidirectional by default;
- the decomposition must stay about the given suggestion (referent overlaps its action text or key terms).

Nothing is rewritten: problems are listed as validation events; the decomposition is only rejected when it is
unusable (no essential meaning, schema invalid twice).
"""

import re
from typing import Literal

from pydantic import BaseModel, Field

from ..recommender import _FOREIGN_SCRIPT, clean_topic, normalize_topic
from .schemas import CATEGORY_ACTS, SOCIAL_ACTS, ActId, SuggestionIn
from .script import Turn
from .service import _SPEAKER_LABEL, _SENTENCE_END

DECOMPOSE_PROMPT_VERSION = "decompose-v2"  # v2: 상대/나 instead of A/B, situation-specific flags only, single referent

# Relation types (Dimension A "conceptual relationship"). direction: "mutual" = symmetric (drawn ↔), "directed" = from
# source to target (drawn →). The direction is a property of the type, set by the researchers, never by the model.
RELATION_TYPES: dict[str, dict] = {
    "none": {"ko": "관계 없음", "direction": None, "layout": None, "glyph": "",
             "meaning": "제안이 두 대상의 관계에 기대지 않음"},
    "similar_experience": {"ko": "비슷한 경험", "direction": "mutual", "layout": "experience_link", "glyph": "≈",
                           "meaning": "상대의 경험과 사용자의 경험이 서로 비슷함 (서로 대응, 흐름 아님)"},
    "shared_interest": {"ko": "공통 관심", "direction": "mutual", "layout": "overlap", "glyph": "∩",
                        "meaning": "두 사람이 함께 관심을 보인 대상 (겹침)"},
    "contrast": {"ko": "관점·경험 차이", "direction": "mutual", "layout": "contrast", "glyph": "≠",
                 "meaning": "두 관점이나 경험이 다름 (비교, 어느 쪽에서 다른 쪽으로 흐르지 않음)"},
    "cross_domain_mapping": {"ko": "분야 간 대응", "direction": "directed", "layout": "mapping", "glyph": "⇢",
                             "meaning": "한 분야의 개념(source)을 다른 분야의 개념(target)에 대응시킴 (유추)"},
    "sequence": {"ko": "순서", "direction": "directed", "layout": "sequence", "glyph": "→",
                 "meaning": "먼저(source) 하고 다음에(target) 이어지는 순서"},
    "topic_shift": {"ko": "주제 이동", "direction": "directed", "layout": "transition", "glyph": "↷",
                    "meaning": "지금 주제(source)에서 다음 주제(target)로 옮겨 감"},
    "question_about": {"ko": "질문 대상", "direction": "directed", "layout": "question_target", "glyph": "?→",
                       "meaning": "사용자가 상대에게 대상(target)에 대해 물음"},
    "context_return": {"ko": "앞 맥락 되짚기", "direction": "directed", "layout": "context_return", "glyph": "↺",
                       "meaning": "지금 말(source)이 앞에서 나온 말(target)을 다시 꺼냄"},
    "response_to": {"ko": "지적에 대한 응답", "direction": "directed", "layout": "response_link", "glyph": "↩",
                    "meaning": "상대의 지적·질문(source)에 사용자가 응답(target)함"},
}
RelationType = Literal[tuple(RELATION_TYPES)]  # type: ignore[valid-type]

# Constraint categories the validator can check deterministically (free-text constraints are shown, not checked).
CONSTRAINT_FLAGS: dict[str, str] = {
    "no_exact_wording": "정확한 말을 정해 주지 않음",
    "no_assumed_emotion": "상대의 감정을 단정하지 않음",
    "no_invented_experience": "사용자의 경험·사실을 지어내지 않음",
    "no_pressure": "부담 주거나 서두르지 않음",
    "respect_boundary": "상대가 피한 주제를 존중",
    "keep_uncertainty": "불확실함을 그대로 남김",
}
ConstraintFlag = Literal[tuple(CONSTRAINT_FLAGS)]  # type: ignore[valid-type]
# Project policy (CLAUDE.md / D19): cues never script the user's exact words or invent the user's experience. Applied by
# code to every decomposition (source "policy"); the model adds only situation-specific flags (source "model").
# Measured with decompose-v1: the model ticked the same four flags in 8/8 decompositions, so its flags carried no signal.
POLICY_FLAGS = ("no_exact_wording", "no_invented_experience")

TARGET_KO = {"partner": "상대에게", "self": "사용자 자신의 이야기", "shared": "두 사람 모두", "topic": "사람이 아닌 주제"}
EPISTEMIC = ("observed", "inferred", "hypothetical")


class LLMClaim(BaseModel):
    text: str = Field(min_length=2, max_length=60)
    status: Literal["observed", "inferred", "hypothetical"]
    utterance_ids: list[str] = Field(max_length=3)


class LLMRelation(BaseModel):
    type: RelationType  # type: ignore[valid-type]
    source: str = Field(max_length=24)
    target: str = Field(max_length=24)


class LLMDecomposition(BaseModel):
    # field order = generation order: grounding claims first, then the components that rest on them
    claims: list[LLMClaim] = Field(min_length=1, max_length=5)
    action: ActId  # type: ignore[valid-type]
    secondary_action: Literal[tuple(["none", *SOCIAL_ACTS])]  # type: ignore[valid-type]
    referent: str = Field(min_length=1, max_length=24)
    target: Literal["partner", "self", "shared", "topic"]
    relation: LLMRelation
    question_focus: str = Field(max_length=20)
    sequence: list[str] = Field(max_length=3)
    essential_meaning: list[str] = Field(min_length=1, max_length=3)
    optional_context: list[str] = Field(max_length=3)
    constraint_flags: list[ConstraintFlag] = Field(max_length=4)  # type: ignore[valid-type]
    constraints: list[str] = Field(max_length=3)
    uncertainty: list[str] = Field(max_length=3)
    uncertainty_essential: bool
    does_not_prescribe: list[str] = Field(max_length=3)


DECOMPOSITION_SCHEMA = LLMDecomposition.model_json_schema()
FIELD_LIMIT = {"referent": 24, "source": 24, "target": 24, "claim": 60}  # hitting a limit = cut by the grammar

QUESTION_ACTS = {"ask_more", "ask_opinion", "clarify"}


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


# Frequent function words / generic verbs that would make any two Korean texts "overlap".
_STOP = {"저도", "제가", "저는", "나도", "그래", "그럼", "정말", "진짜", "생각", "하는", "하고", "해요", "있어", "있는", "같아", "같은",
         "어떤", "그거", "이거", "요즘", "보통", "얘기", "이야", "말씀", "상대", "사용", "경험", "이야기", "관련", "대해", "대한"}


def _stems(text: str) -> set[str]:
    """Crude stems of the content words (first 3 characters; 2-character words as is). Lexical, not morphology."""
    out = set()
    for w in re.findall(r"[가-힣A-Za-z0-9]{2,}", text):
        n = normalize_topic(w)
        stem = n[:3] if len(n) >= 3 else n
        if len(n) >= 2 and stem not in _STOP and n[:2] not in _STOP:
            out.add(stem)
    return out


def overlaps(a: str, b: str) -> bool:
    """True if one text contains the other, or a content-word stem of one occurs in the other (normalized)."""
    na, nb = normalize_topic(a), normalize_topic(b)
    if not na or not nb:
        return False
    return na in nb or nb in na or any(x in nb for x in _stems(a)) or any(x in na for x in _stems(b))


def grounded_in(text: str, turns: list[Turn]) -> list[str]:
    """Ids of visible utterances that lexically share content with `text`."""
    return [t.id for t in turns if overlaps(text, t.text)]


def validate_decomposition(d: LLMDecomposition, s: SuggestionIn, visible: list[Turn]) -> tuple[dict, list[dict]]:
    """Deterministic checks of the model's decomposition. Returns (public decomposition, validation events)."""
    events: list[dict] = []
    ids = {t.id: t for t in visible}

    def ev(code: str, level: str = "warning", **detail) -> None:
        events.append({"code": code, "level": level, **detail})

    claims = []
    for c in d.claims:
        text = _clean(c.text)
        cited = list(dict.fromkeys(c.utterance_ids))
        bad = [u for u in cited if u not in ids]
        if bad:
            ev("hallucinated_evidence_id", "error", claim=text, ids=bad)  # dropped ids are reported, never mapped
        cited = [u for u in cited if u in ids]
        status = c.status
        if status == "observed" and not cited:
            ev("observed_claim_without_valid_evidence", claim=text)
            status = "inferred"
        elif status == "observed" and not any(overlaps(text, ids[u].text) for u in cited):
            ev("observed_claim_not_in_cited_utterance", claim=text, ids=cited)
            status = "inferred"
        claims.append({"text": text, "status": status, "model_status": c.status, "utterance_ids": cited})

    referent = clean_topic(d.referent) or _clean(d.referent)
    ref_hits = grounded_in(referent, visible)
    if re.search(r"[,，/·]| 및 ", referent):  # not 와/과: "실험 결과 분석" would match
        ev("referent_multiple_concepts", referent=referent)  # a cue anchors one concept; two joined ones are a list
    if not ref_hits:
        ev("referent_not_in_conversation", referent=referent)
    if not (overlaps(referent, s.action) or any(overlaps(referent, k) for k in s.key_terms)):
        ev("referent_not_in_suggestion", referent=referent)
    if len(d.referent) >= FIELD_LIMIT["referent"]:
        ev("referent_truncated", referent=referent)

    rel_type = d.relation.type
    rel = {"type": rel_type, **{k: v for k, v in RELATION_TYPES[rel_type].items()},
           "source": _clean(d.relation.source), "target": _clean(d.relation.target)}
    if rel_type != "none":
        missing = [k for k in ("source", "target") if not rel[k]]
        if missing:
            ev("relation_endpoint_missing", "error", missing=missing)
            rel["valid"] = False
        else:
            rel["valid"] = True
            rel["source_grounding"] = grounded_in(rel["source"], visible)
            rel["target_grounding"] = grounded_in(rel["target"], visible)
            for side in ("source", "target"):
                if not rel[f"{side}_grounding"]:
                    ev("relation_endpoint_not_in_conversation", side=side, label=rel[side])
            if normalize_topic(rel["source"]) == normalize_topic(rel["target"]):
                ev("relation_endpoints_identical", "error")
                rel["valid"] = False
    else:
        rel["valid"] = False

    action, secondary = d.action, None if d.secondary_action == "none" or d.secondary_action == d.action else d.secondary_action
    allowed = CATEGORY_ACTS.get(s.category, set())
    if action not in allowed and (secondary is None or secondary not in allowed):
        ev("action_differs_from_suggestion_category", action=action, category=s.category)

    essential = [x for x in (_clean(e) for e in d.essential_meaning) if x]
    if not essential:
        ev("no_essential_meaning", "error")
    if any(_FOREIGN_SCRIPT.search(x) for x in [referent, *essential]):
        ev("foreign_script", "error")

    labelled = [x for x in [referent, d.relation.source, d.relation.target, *essential] if _SPEAKER_LABEL.search(x)]
    if labelled:
        ev("speaker_code_in_component", texts=labelled[:3])  # "B의 연구" would be shown to the participant
    lists = {"essential_meaning": essential, "constraints": d.constraints, "uncertainty": d.uncertainty,
             "does_not_prescribe": d.does_not_prescribe}
    seen: dict[str, str] = {}
    copied = set()
    for name, items in lists.items():
        for x in items:
            k = normalize_topic(x)
            if k and k in seen and seen[k] != name:
                copied.update({seen[k], name})
            seen.setdefault(k, name)
    if copied:
        ev("same_text_in_several_fields", fields=sorted(copied))
    is_question = action in QUESTION_ACTS or (secondary in QUESTION_ACTS)
    focus = _clean(d.question_focus)
    if focus and not is_question:
        ev("question_focus_without_question_action", focus=focus)
    if focus and (len(focus.split()) > 5 or _SENTENCE_END.search(focus.rstrip("."))):
        ev("question_focus_is_a_sentence", focus=focus)
    sequence = [x for x in (_clean(s_) for s_ in d.sequence) if x]
    out = {
        "action": action, "action_ko": SOCIAL_ACTS[action], "secondary_action": secondary,
        "secondary_action_ko": SOCIAL_ACTS.get(secondary or "", None),
        "referent": referent, "referent_grounding": ref_hits,
        "target": d.target, "target_ko": TARGET_KO[d.target],
        "relation": rel, "question_focus": focus if is_question else "", "is_question": is_question,
        "sequence": sequence if len(sequence) >= 2 else [],
        "essential_meaning": essential, "optional_context": [x for x in map(_clean, d.optional_context) if x],
        "constraint_flags": (flags := list(dict.fromkeys([*POLICY_FLAGS, *d.constraint_flags]))),
        "constraint_flags_ko": [CONSTRAINT_FLAGS[f] for f in flags],
        "constraint_sources": {f: "policy" if f in POLICY_FLAGS else "model" for f in flags},
        "model_constraint_flags": list(dict.fromkeys(d.constraint_flags)),
        "constraints": [x for x in map(_clean, d.constraints) if x],
        "uncertainty": [x for x in map(_clean, d.uncertainty) if x], "uncertainty_essential": d.uncertainty_essential,
        "does_not_prescribe": [x for x in map(_clean, d.does_not_prescribe) if x],
        "claims": claims,
        "claim_counts": {k: sum(c["status"] == k for c in claims) for k in EPISTEMIC},
    }
    if d.uncertainty_essential and not out["uncertainty"]:
        ev("uncertainty_essential_but_empty")
    return out, events


def decomposition_usable(events: list[dict]) -> bool:
    return not any(e["code"] in ("no_essential_meaning", "foreign_script") for e in events)
