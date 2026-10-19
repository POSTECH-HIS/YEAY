"""Representation design space, stage 2: deterministic representation planning (plan-rules-v1).

Input: a validated semantic decomposition (semantics.py), the local visual vocabulary, a preview device profile and
the researcher's rule configuration. Output, per representation family: candidate / caution / unsupported, the rules
that fired, the reasons, the expected semantic loss and what rendering needs.

Every rule here is a DESIGN HYPOTHESIS written by the researchers (docs/CUE_REPRESENTATION_RATIONALE.md), not a
validated finding: rules can be switched off per request and every decision lists the rules behind it. Families
that cannot carry the essential meaning are marked unsupported rather than forced into the gallery.

The symbolic vocabulary is the existing fixed icon set (schemas.ICONS, lucide-react on the frontend). Mappings are
stable (the same act or concept always gets the same icon) and their familiarity is UNTESTED: no participant has
interpreted them yet, so the planner never claims an icon's meaning is obvious.
"""

from .schemas import ICONS
from .semantics import RELATION_TYPES
from ..recommender import normalize_topic

PLAN_RULES_VERSION = "plan-rules-v1"

FAMILIES: dict[str, dict] = {
    "semantic_anchor": {"ko": "A. 의미 앵커", "dimension_a": "topic_or_concept", "encoding": "keyword"},
    "action_cue": {"ko": "B. 행동 단서", "dimension_a": "social_action", "encoding": "short_phrase"},
    "symbolic": {"ko": "C. 기호·픽토그램", "dimension_a": "social_action+topic", "encoding": "familiar_pictogram"},
    "relational": {"ko": "D. 관계 단서", "dimension_a": "conceptual_relationship", "encoding": "spatial_relationship"},
    "question_direction": {"ko": "E. 질문 방향", "dimension_a": "question_direction", "encoding": "short_phrase"},
    "scaffold": {"ko": "F. 말 꺼내기 틀", "dimension_a": "social_action", "encoding": "short_phrase"},
    "full_response": {"ko": "G. 완성 응답 (비교 기준)", "dimension_a": "social_action+topic", "encoding": "full_sentence"},
    "structured_visual": {"ko": "H. 구조 시각화", "dimension_a": "conceptual_relationship", "encoding": "layout"},
    "pictorial": {"ko": "I. 그림 단서", "dimension_a": "topic_or_concept", "encoding": "minimal_illustration"},
}
FAMILY_IDS = tuple(FAMILIES)
LLM_FAMILIES = {"semantic_anchor", "question_direction", "scaffold", "full_response"}  # need generated words

# Social act -> icon id (stable mapping; None = no faithful icon in the vocabulary). Familiarity untested.
ACT_ICON: dict[str, str | None] = {
    "empathize": "empathy", "acknowledge": "thumbs_up", "share_experience": "share", "ask_more": "question",
    "ask_opinion": "question", "clarify": "clarify", "express_interest": "interest", "compliment": "thumbs_up",
    "connect_interests": "connect", "find_common_ground": "connect", "suggest_together": "people", "answer": "speech",
    "change_topic": "transition", "return_topic": None, "respect_boundary": "boundary", "repair": "repair",
    "offer_help": "support", "propose_collaboration": "collaborate",
}
# Topic icons that can be drawn as an object in a minimal two-person scene (imageable, concrete referents).
IMAGEABLE = {"food", "pasta", "spicy", "dessert", "cafe", "cooking", "running", "travel", "place", "sea", "mountain",
             "music", "movie", "book", "photo", "game", "pet", "shopping", "study", "work", "research", "paper",
             "presentation", "data", "robot", "medical"}
_GENERIC = {"speech", "smile", "laugh", "thumbs_up", "people", "person", "idea", "sparkle", "plan", "calendar"}

# Simulated preview profiles (not validated AR hardware conditions). Budgets are design assumptions for flagging.
DEVICES: dict[str, dict] = {
    "phone_overlay": {"ko": "스마트폰 오버레이", "width": 320, "height": 120, "max_words": 12, "max_elements": 8},
    "near_eye": {"ko": "소형 근안 디스플레이 (모의)", "width": 240, "height": 90, "max_words": 6, "max_elements": 5},
    "minimal": {"ko": "최소 흘끗 단서", "width": 160, "height": 48, "max_words": 3, "max_elements": 3},
}

# Design rules (all hypotheses). `refs` point to the rationale document's evidence table rows.
RULES: dict[str, dict] = {
    "R1_relation_spatial": {"text": "본질 의미가 개념 사이의 관계이면 공간·관계 부호화를 고려한다; 관계가 없으면 관계 그림을 만들지 않는다.",
                            "refs": ["H1"]},
    "R2_action_label_or_symbol": {"text": "본질 의미가 추상적 사회적 행동이면 행동 라벨이나 익숙한 기호를 고려한다.", "refs": ["H2", "E1"]},
    "R3_imageable_pictorial": {"text": "구체적 대상·익숙한 활동이면 그림 부호화가 가능하다; 추상적이면 그림은 지원하지 않는다.", "refs": ["H3", "E1"]},
    "R4_qualifications_no_icon_only": {"text": "제한·조건이 복잡하면 아이콘만으로는 부족할 수 있다 (라벨을 붙인다).", "refs": ["H4", "E1"]},
    "R5_sequence_layout": {"text": "시간 순서가 본질이면 순서 표현을 고려한다.", "refs": ["H5"]},
    "R6_keep_uncertainty": {"text": "제안이 불확실성에 기대면 그 불확실성을 명시적으로 남긴다.", "refs": ["H6"]},
    "R7_text_fallback": {"text": "어떤 시각 형식도 본질 의미를 충실히 전달하지 못하면 텍스트를 쓰거나 시각 형식을 부적합으로 표시한다.", "refs": ["H7"]},
    "R8_question_only_for_questions": {"text": "질문 방향 단서는 제안이 묻는 행동일 때만 만든다.", "refs": ["H8"]},
    "R9_scripted_speech_risk": {"text": "말 꺼내기 틀과 완성 응답은 사용자의 말을 정해 줄 수 있으므로 위험을 표시한다; 정확한 말을 정하지 말라는 제약이 있으면 주의.", "refs": ["H9", "E4"]},
    "R10_device_budget": {"text": "미리보기 장치의 단어·요소 예산을 넘는 형식은 주의로 표시한다 (예산은 설계 가정).", "refs": ["H10", "E2"]},
    "R11_anchor_omits_action": {"text": "의미 앵커는 행동을 생략하므로, 행동이 본질이면 그 손실을 표시한다.", "refs": ["H11"]},
}
DEFAULT_RULES = {k: True for k in RULES}

# Relation type -> structured-visual layout (one layout per meaning, never a generic node-link graph).
LAYOUTS = {k: v["layout"] for k, v in RELATION_TYPES.items() if v["layout"]}


def referent_icon(text: str) -> str | None:
    """Topical icon whose tag occurs in the referent (longest tag wins); None if the vocabulary has none."""
    n = normalize_topic(text)
    best, best_len = None, 0
    for icon, (_, tags, cls) in ICONS.items():
        if cls is not None or icon in _GENERIC:
            continue
        for tag in tags:
            t = normalize_topic(tag)
            if len(t) >= 2 and t in n and len(t) > best_len:
                best, best_len = icon, len(t)
    return best


def features(d: dict) -> dict:
    """Observable properties of the decomposition the rules read (all shown to the researcher)."""
    rel = d["relation"]
    acts = [a for a in (d["action"], d.get("secondary_action")) if a]
    r_icon = referent_icon(d["referent"])
    return {
        "has_relation": bool(rel.get("valid")), "relation_type": rel["type"],
        "is_question": d["is_question"], "acts": acts,
        "action_icons": {a: ACT_ICON.get(a) for a in acts},
        "referent_icon": r_icon, "referent_imageable": r_icon in IMAGEABLE if r_icon else False,
        "qualifications": len(d["constraints"]) + len(d["constraint_flags"]) + len(d["uncertainty"]),
        "uncertainty_essential": d["uncertainty_essential"],
        "has_sequence": len(d["sequence"]) >= 2 or rel["type"] == "sequence",
        "referent_grounded": bool(d["referent_grounding"]),
        "no_exact_wording": "no_exact_wording" in d["constraint_flags"],
    }


def plan(d: dict, rules: dict[str, bool] | None = None, device: str = "phone_overlay") -> dict:
    """Deterministic eligibility of every family for this decomposition. `rules` toggles individual hypotheses."""
    on = DEFAULT_RULES | {k: bool(v) for k, v in (rules or {}).items() if k in RULES}
    f = features(d)
    fams: dict[str, dict] = {k: {"family": k, "ko": v["ko"], "status": "candidate", "rules": [], "reasons": [],
                                 "expected_loss": [], "requirements": [], "variant": None} for k, v in FAMILIES.items()}

    def fire(rule: str, fam: str, status: str | None, reason: str, loss: str | None = None) -> None:
        if not on[rule]:
            return
        x = fams[fam]
        x["rules"].append(rule)
        x["reasons"].append(reason)
        if loss:
            x["expected_loss"].append(loss)
        order = {"candidate": 0, "caution": 1, "unsupported": 2}
        if status and order[status] > order[x["status"]]:
            x["status"] = status

    # R1: relations
    if f["has_relation"]:
        layout = LAYOUTS[f["relation_type"]]
        fire("R1_relation_spatial", "relational", None, f"관계 '{RELATION_TYPES[f['relation_type']]['ko']}'가 있어 관계를 그릴 수 있음")
        fire("R1_relation_spatial", "structured_visual", None, f"관계 유형에 맞는 배치: {layout}")
        fams["structured_visual"]["variant"] = layout
        fams["relational"]["variant"] = RELATION_TYPES[f["relation_type"]]["direction"]
    else:
        for fam in ("relational", "structured_visual"):
            fire("R1_relation_spatial", fam, "unsupported", "분해에 근거 있는 관계가 없음 — 관계 그림은 의미 없는 장식이 됨")
        if not on["R1_relation_spatial"]:  # rule off: still nothing to draw, say why
            for fam in ("relational", "structured_visual"):
                fams[fam].update(status="unsupported", reasons=fams[fam]["reasons"] + ["관계 없음 (규칙 꺼짐, 그릴 내용 없음)"])
    for fam in ("relational", "structured_visual"):
        fams[fam]["expected_loss"].append("말투·행동의 세부")
        fams[fam]["requirements"].append("관계 유형 → 고정 배치 (SVG)")

    # R2: social action as label or symbol
    icons = [i for i in f["action_icons"].values() if i]
    fire("R2_action_label_or_symbol", "action_cue", None, "행동을 고정 어휘 라벨로 표시")
    fams["action_cue"]["expected_loss"].append("대상(무엇에 대해)")
    if icons or f["referent_icon"]:
        fire("R2_action_label_or_symbol", "symbolic", None,
             "아이콘 대응: " + ", ".join([f"{a}→{i}" for a, i in f["action_icons"].items() if i] + ([f"대상→{f['referent_icon']}"] if f["referent_icon"] else [])))
        fams["symbolic"]["variant"] = "icon_label"
    else:
        fire("R2_action_label_or_symbol", "symbolic", "unsupported", "행동과 대상 모두 어휘에 맞는 아이콘이 없음")
    if not f["referent_icon"]:
        fams["symbolic"]["expected_loss"].append("대상 개념 (아이콘 어휘에 없음 → 라벨에 의존)")
    if any(i is None for i in f["action_icons"].values()):
        fams["symbolic"]["expected_loss"].append("일부 행동 (대응 아이콘 없음)")
    fams["symbolic"]["requirements"].append("허용 목록 아이콘 (lucide-react, 로컬)")
    fams["symbolic"]["familiarity"] = "untested"

    # R3: pictorial only for imageable referents
    if f["referent_imageable"]:
        fire("R3_imageable_pictorial", "pictorial", None, f"대상이 그릴 수 있는 사물·활동 ({f['referent_icon']})")
    else:
        fire("R3_imageable_pictorial", "pictorial", "unsupported", "대상이 추상적이거나 그림 어휘에 없음 — 그림은 의미를 바꿀 위험")
        if not on["R3_imageable_pictorial"] and not f["referent_icon"]:
            fams["pictorial"].update(status="unsupported", reasons=fams["pictorial"]["reasons"] + ["그릴 대상 없음 (규칙 꺼짐)"])
    fams["pictorial"]["expected_loss"].append("행동의 뉘앙스, 근거")

    # R4: qualifications vs icon-only
    if f["qualifications"] >= 2:
        fire("R4_qualifications_no_icon_only", "symbolic", "caution", f"제한·불확실성 {f['qualifications']}개 — 아이콘만으로는 부족, 라벨 필요",
             "제한·조건 (아이콘으로 표현 불가)")

    # R5: sequence
    if on["R5_sequence_layout"] and len(d["sequence"]) >= 2:
        sv = fams["structured_visual"]
        if sv["status"] == "unsupported":  # no relation, but ordered steps exist: the sequence itself is the structure
            sv["status"] = "candidate"
        fire("R5_sequence_layout", "structured_visual", None, f"순서 단계 {len(d['sequence'])}개 → 순서 배치")
        sv["variant"] = "sequence"

    # R6: essential uncertainty must stay visible
    if f["uncertainty_essential"]:
        for fam in ("symbolic", "pictorial"):
            fire("R6_keep_uncertainty", fam, "caution", "불확실성이 본질인데 기호·그림은 표지로만 남길 수 있음", "불확실성 (표지 '?'로만)")
        for fam in fams:
            fams[fam]["requirements"].append("불확실성 표지 유지")

    # R8: question direction only for questions
    if f["is_question"]:
        fire("R8_question_only_for_questions", "question_direction", None, "제안이 묻는 행동임")
    else:
        fire("R8_question_only_for_questions", "question_direction", "unsupported", "제안이 질문이 아님 — 질문 방향 단서는 행동을 바꿈")

    # R9: scripted speech
    fire("R9_scripted_speech_risk", "scaffold", "caution" if f["no_exact_wording"] else None,
         "사용자의 첫마디를 정해 줌 (그대로 따라 말할 위험은 측정되지 않음)", "사용자 스스로의 표현 일부")
    fire("R9_scripted_speech_risk", "full_response", "caution" if f["no_exact_wording"] else None,
         "비교 기준: 말할 내용을 전부 정해 줌" + (" — '정확한 말을 정하지 않음' 제약과 충돌" if f["no_exact_wording"] else ""),
         "사용자의 자기 표현")
    fams["full_response"]["baseline"] = True

    # R11: anchor omits the action
    fire("R11_anchor_omits_action", "semantic_anchor", None, "행동은 설계상 생략 — 사용자가 추론", "행동 (무엇을 할지)")

    # R7: text fallback when no visual family remains
    visual = ("symbolic", "relational", "structured_visual", "pictorial")
    if all(fams[v]["status"] == "unsupported" for v in visual):
        for fam in ("semantic_anchor", "action_cue"):
            fire("R7_text_fallback", fam, None, "충실한 시각 형식이 없어 텍스트가 대안")

    for k, x in fams.items():
        x["generator"] = "model+rules" if k in LLM_FAMILIES else ("deterministic" if k in ("action_cue", "symbolic", "pictorial") else "model labels+rules")
    return {"version": PLAN_RULES_VERSION, "device": device, "device_profile": DEVICES[device], "features": f,
            "rules": {k: {**v, "enabled": on[k], "kind": "design_hypothesis"} for k, v in RULES.items()},
            "families": fams, "eligible": [k for k, v in fams.items() if v["status"] != "unsupported"]}


def device_check(fam: dict, props: dict, device: str, enabled: bool) -> None:
    """R10, applied after encoding (needs the measured properties). Adds a caution, never removes the family."""
    if not enabled or fam["status"] == "unsupported":
        return
    prof = DEVICES[device]
    over = []
    if props.get("words", 0) > prof["max_words"]:
        over.append(f"어절 {props['words']} > {prof['max_words']}")
    if props.get("visual_elements", 0) > prof["max_elements"]:
        over.append(f"요소 {props['visual_elements']} > {prof['max_elements']}")
    if over:
        fam["rules"].append("R10_device_budget")
        fam["reasons"].append(f"{prof['ko']} 예산 초과 (설계 가정): " + ", ".join(over))
        if fam["status"] == "candidate":
            fam["status"] = "caution"
