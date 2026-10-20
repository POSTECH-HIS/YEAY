"""Pictogram vocabulary and the text-free pictographic-flow grammar (picto-v1) for the Representation Design Lab.

Three pictographic CONDITIONS are kept apart (docs/CUE_REPRESENTATION_RATIONALE.md §10):
  icon_only           one or two pictograms, no visible text at all
  icon_text           the SAME pictograms plus a short label (a separate comparison condition, never "icon_only + extra")
  pictographic_flow   pictograms in a small visual grammar (operators below), no letters, digits or punctuation glyphs

Evidence (Janaka, Zhao & Sapkota, CHI 2023, read 2026-10-20): pictograms helped only when users were highly familiar
with them and an icon stood for more than one word ("encoding density" in their sense = words per icon); the authors
mixed icons WITH text because icons alone are hard to interpret, and judged icons less suitable for unrestricted
vocabularies. Conversation was not tested. So: every mapping here is a fixed, documented allowlist entry whose
familiarity is UNTESTED; a component without a faithful pictogram is reported unsupported, never substituted.

The vocabulary is separate from schemas.ICONS on purpose: ICONS is part of the explore-v5 prompt, and changing it would
change earlier reproducible results. Concrete objects (food, running, research ...) reuse ICONS through
planner.referent_icon(); social meanings use the semantic ids below (rendered locally with lucide-react 1.48.0).
Everything is deterministic: no model chooses an icon, a layout or an arrow.
"""

from ..recommender import normalize_topic
from .planner import IMAGEABLE, referent_icon
from .schemas import ICONS
from .semantics import RELATION_TYPES

PICTO_VERSION = "picto-v2"  # v2: PR4 counts essential qualifications only (v1 counted optional guidance; every flow unsupported in the first real run)

# Semantic pictogram vocabulary. asset = lucide-react component name (frontend allowlist, tested to match).
# contexts = where the pictogram may appear: "node" (a stand-alone glyph), "edge" (the action carried by a relation),
# "badge" (attribute of a person node), "marker" (a modifier such as uncertainty).
PICTOGRAMS: dict[str, dict] = {
    "question": {"asset": "MessageCircleQuestion", "ko": "상대에게 묻기", "contexts": ["node", "edge"],
                 "ambiguities": ["도움말·자주 묻는 질문으로 읽힐 수 있음", "무엇을 물을지는 그림에 없음"]},
    "listening": {"asset": "Ear", "ko": "귀 기울여 듣기·관심", "contexts": ["node", "edge"],
                  "ambiguities": ["청각·소리 관련으로 읽힐 수 있음"]},
    "acknowledgment": {"asset": "ThumbsUp", "ko": "맞장구·인정", "contexts": ["node", "edge"],
                       "ambiguities": ["칭찬·'좋아요' 평가와 구별되지 않음"]},
    "empathy": {"asset": "Heart", "ko": "공감", "contexts": ["node", "edge"],
                "ambiguities": ["좋아함·호감·애정으로 읽힐 수 있음 (소개팅에서 특히)"]},
    "personal_experience": {"asset": "Speech", "ko": "내 경험 이야기하기", "contexts": ["node", "edge", "badge"],
                            "ambiguities": ["그냥 말하기·발표로 읽힐 수 있음", "'경험'이라는 뜻은 그림에 드러나지 않음"]},
    "shared_interest": {"asset": "Users", "ko": "공통 관심·우리", "contexts": ["node"],
                        "ambiguities": ["두 사람·모임으로만 읽힐 수 있음"]},
    "connection": {"asset": "Link", "ko": "연결·관련짓기", "contexts": ["node", "edge"],
                   "ambiguities": ["웹 링크·첨부로 읽힐 수 있음"]},
    "explanation": {"asset": "Lightbulb", "ko": "설명·생각 전하기", "contexts": ["node", "edge"],
                    "ambiguities": ["아이디어·제안으로 읽힐 수 있음"]},
    "clarification": {"asset": "CircleHelp", "ko": "되묻기·확인", "contexts": ["node", "edge"],
                      "ambiguities": ["질문하기 아이콘과 구별하기 어려움", "도움말로 읽힐 수 있음"]},
    "comparison": {"asset": "Scale", "ko": "비교·견주기", "contexts": ["node", "edge"],
                   "ambiguities": ["법·정의·무게로 읽힐 수 있음"]},
    "topic_transition": {"asset": "Shuffle", "ko": "화제 바꾸기", "contexts": ["node", "edge"],
                         "ambiguities": ["섞기·무작위 재생으로 읽힐 수 있음"]},
    "return_topic": {"asset": "History", "ko": "앞 이야기로 돌아가기", "contexts": ["node", "edge"],
                     "ambiguities": ["기록·시간·되돌리기(실행 취소)로 읽힐 수 있음"]},
    "uncertainty": {"asset": "CircleDashed", "ko": "확실하지 않음", "contexts": ["marker"],
                    "ambiguities": ["로딩 중·빈 상태로 읽힐 수 있음", "확립된 관례가 아님"]},
    "collaboration": {"asset": "Handshake", "ko": "협업·함께 하기", "contexts": ["node", "edge"],
                      "ambiguities": ["합의·거래·인사로 읽힐 수 있음"]},
    "boundary": {"asset": "Shield", "ko": "선 지키기·존중", "contexts": ["node", "edge"],
                 "ambiguities": ["보안·보호로 읽힐 수 있음"]},
    "support": {"asset": "HandHeart", "ko": "도움·배려 제안", "contexts": ["node", "edge"],
                "ambiguities": ["기부·자선으로 읽힐 수 있음"]},
    "person_me": {"asset": "UserRound", "ko": "나 (지원 대상)", "contexts": ["node"],
                  "ambiguities": ["나/상대 구분은 위치(왼쪽)와 채움 관례에만 의존 (미검증)"]},
    "person_partner": {"asset": "UserRound", "ko": "상대", "contexts": ["node"],
                       "ambiguities": ["나/상대 구분은 위치(오른쪽)와 외곽선 관례에만 의존 (미검증)"]},
}

# Social act -> semantic pictogram. None = no faithful pictogram: the component is reported unsupported, never
# replaced by a near miss (e.g. a thumbs-up would make a compliment read as agreement).
ACT_PICTOGRAM: dict[str, str | None] = {
    "empathize": "empathy", "acknowledge": "acknowledgment", "share_experience": "personal_experience",
    "ask_more": "question", "ask_opinion": "question", "clarify": "clarification", "express_interest": "listening",
    "compliment": None, "connect_interests": "connection", "find_common_ground": "shared_interest",
    "suggest_together": "collaboration", "answer": "explanation", "change_topic": "topic_transition",
    "return_topic": "return_topic", "respect_boundary": "boundary", "repair": None, "offer_help": "support",
    "propose_collaboration": "collaboration",
}
UNSUPPORTED_ACT_REASON = {
    "compliment": "칭찬에 맞는 픽토그램이 없음 (엄지척은 동의·인정으로 읽힘 — 대체하지 않음)",
    "repair": "말실수 수습에 맞는 픽토그램이 없음 (공구 아이콘은 수리로 읽힘 — 대체하지 않음)",
}

# Visual grammar. directed = drawn with an arrowhead; only operators whose MEANING has a direction or an order are.
OPERATORS: dict[str, dict] = {
    "sequence": {"ko": "순서", "directed": True, "drawing": "왼쪽에서 오른쪽으로 화살표로 이은 단계",
                 "meaning": "앞 행동 뒤에 다음 행동이 이어짐 (순서가 본질일 때만)"},
    "alternative": {"ko": "선택지", "directed": False, "drawing": "한 점에서 갈라지는 두 선, 두 행동 모두 점선 테두리",
                    "meaning": "둘 중 하나를 고를 수 있음, 어느 쪽도 의무 아님"},
    "shared_interest": {"ko": "공통 관심", "directed": False, "drawing": "두 사람의 원이 겹치고 겹친 곳에 대상",
                        "meaning": "두 사람 모두와 관련된 대상"},
    "connection": {"ko": "연결", "directed": False, "drawing": "두 노드를 잇는 화살촉 없는 선",
                   "meaning": "두 대상·경험이 서로 관련됨 (방향 없음)"},
    "contrast": {"ko": "대비", "directed": False, "drawing": "두 노드 사이의 굵은 세로 칸막이, 잇는 선 없음",
                 "meaning": "두 관점·경험이 다름"},
    "direction": {"ko": "향함", "directed": True, "drawing": "나에서 대상으로 향하는 화살표, 화살표 위에 행동",
                  "meaning": "내 행동이 상대(또는 대상)를 향함"},
    "return": {"ko": "되돌아감", "directed": True, "drawing": "지금 노드에서 왼쪽의 흐린 이전 노드로 휘어 돌아가는 화살표",
               "meaning": "앞에서 나온 이야기로 돌아감"},
    "clarification_target": {"ko": "확인 대상", "directed": True, "drawing": "확인 기호에서 대상으로 점선 화살표",
                             "meaning": "상대가 말한 특정 대상을 되묻거나 확인함"},
}
# Modifiers (not operators): optional = dashed outline (never joined by an arrow); uncertainty = a marker pictogram.

QUALIFICATION_LIMIT = 1  # PR4 (hypothesis): more than one ESSENTIAL qualification is not drawn without words
_CHOICE_MARKERS = ("또는", "중 하나", "아니면", "둘 중")


def pictogram(semantic_id: str) -> dict:
    p = PICTOGRAMS[semantic_id]
    return {"set": "picto", "id": semantic_id, "asset": p["asset"], "meaning": p["ko"], "ambiguities": p["ambiguities"],
            "familiarity": "untested"}


def object_glyph(text: str) -> dict | None:
    """Concrete referent -> topical icon from the existing allowlist (ICONS). None if the vocabulary has none."""
    icon = referent_icon(text)
    if icon is None:
        return None
    return {"set": "topic", "id": icon, "asset": icon, "meaning": ICONS[icon][0], "imageable": icon in IMAGEABLE,
            "ambiguities": [] if icon in IMAGEABLE else ["추상적 개념의 아이콘 — 대상의 범위가 넓게 읽힐 수 있음"],
            "familiarity": "untested"}


def act_glyph(act: str | None) -> tuple[dict | None, str | None]:
    """(pictogram, unsupported reason)."""
    if not act:
        return None, None
    sid = ACT_PICTOGRAM.get(act)
    if sid is None:
        return None, UNSUPPORTED_ACT_REASON.get(act, f"행동 '{act}'에 맞는 픽토그램이 없음")
    return pictogram(sid), None


def qualifications(d: dict) -> int:
    """Qualifications that are part of the ESSENTIAL meaning: uncertainty the decomposition marks essential, and free-text
    constraints that also appear in its essential meaning. Optional guidance (other constraints, model flags, policy
    flags) is reported as omitted by a flow, not counted here. picto-v1 counted all of them: in the first real run
    (4 scenarios) every decomposition had 4–6, so no flow was ever drawn — the rule measured the decomposition's
    verbosity, not how qualified the suggestion is."""
    essential_text = " ".join(d["essential_meaning"])
    tied = [c for c in d["constraints"] if c and (c in essential_text or normalize_topic(c) in normalize_topic(essential_text))]
    return len(tied) + (len(d["uncertainty"]) if d["uncertainty_essential"] else 0)


def _node(nid: str, glyph: dict, role: str, component: str | None, **mods) -> dict:
    return {"id": nid, "glyph": glyph, "role": role, "component": component, "optional": False, "faded": False,
            "badge": None, **mods}


def choose_operator(d: dict) -> tuple[str | None, str, str]:
    """(operator, rule id, reason). Deterministic, from the relation type first, then the acts."""
    rel = d["relation"]
    t = rel["type"] if rel.get("valid") else "none"
    by_type = {"shared_interest": "shared_interest", "similar_experience": "connection", "cross_domain_mapping": "connection",
               "contrast": "contrast", "sequence": "sequence", "topic_shift": "direction", "question_about": "direction",
               "context_return": "return", "response_to": "direction"}
    if t in by_type:
        return by_type[t], "PF1_relation_type", f"관계 유형 '{RELATION_TYPES[t]['ko']}' → 연산자 '{OPERATORS[by_type[t]]['ko']}'"
    if len(d["sequence"]) >= 2:
        return "sequence", "PF2_declared_order", "분해에 순서 단계가 있음"
    acts = [a for a in (d["action"], d.get("secondary_action")) if a]
    choice_text = " ".join(d["essential_meaning"] + d["does_not_prescribe"])
    if len(acts) == 2 and any(m in choice_text for m in _CHOICE_MARKERS):
        return "alternative", "PF3_explicit_choice", "분해가 두 행동 중 선택을 말함 (선택 표현 휴리스틱)"
    if d["action"] == "clarify":
        return "clarification_target", "PF4_act", "확인하기 행동 → 확인 대상"
    if d["action"] == "return_topic":
        return "return", "PF4_act", "앞 화제로 돌아가기 행동 → 되돌아감"
    return "direction", "PF5_default_direction", "관계·순서가 없음 → 내 행동이 향하는 쪽만 그림"


def build_flow(d: dict, level: str) -> dict:
    """Text-free pictographic flow for one visual density level ('medium' | 'high'). Returns
    {status: ok|ambiguous|unsupported, reason, operator, nodes, relations, groups, components, omitted, ambiguities}."""
    acts = [a for a in (d["action"], d.get("secondary_action")) if a]
    primary, why = act_glyph(d["action"])
    out = {"version": PICTO_VERSION, "level": level, "operator": None, "operator_rule": None, "operator_reason": "",
           "nodes": [], "relations": [], "groups": [], "components": [], "omitted": [], "ambiguities": [], "status": "ok",
           "reason": ""}

    def unsupported(reason: str) -> dict:
        return out | {"status": "unsupported", "reason": reason, "nodes": [], "relations": [], "groups": []}

    if primary is None:
        return unsupported(why or "행동이 없음")
    if qualifications(d) > QUALIFICATION_LIMIT:
        return unsupported(f"본질적인 조건·불확실성 {qualifications(d)}개 — 글 없이 그리면 조건이 사라지거나 의무처럼 보임 (PR4)")
    op, rule, reason = choose_operator(d)
    out.update(operator=op, operator_rule=rule, operator_reason=reason)
    rel = d["relation"]
    ref = object_glyph(d["referent"])
    me = _node("me", pictogram("person_me"), "person_me", None)
    partner = _node("partner", pictogram("person_partner"), "person_partner", None)
    action = _node("action", primary, "action", "action")
    nodes, relations, groups, comps = [], [], [], ["action"]
    ambiguous: list[str] = []

    if op == "direction":
        to_topic = d["target"] == "topic" or rel.get("type") == "topic_shift"
        if rel.get("type") == "topic_shift" and rel.get("valid"):
            a, b = object_glyph(rel["source"]), object_glyph(rel["target"])
            if not (a and b):
                return unsupported("지금 화제와 다음 화제를 그릴 아이콘이 없음 — 화제 이동을 글 없이 전할 수 없음")
            nodes += [_node("from", a, "object", "relation"), action, _node("to", b, "object", "relation")]
            relations.append({"op": "direction", "from": "from", "to": "to", "via": "action", "directed": True})
            comps += ["relation"]
        elif rel.get("type") == "response_to" and rel.get("valid"):
            # the arrow starts at the actor: MY response goes to the partner (partner -> me with my action on it
            # would read "the partner asks me" — the first real run produced exactly that, picto-v2 fixes it)
            nodes += [me, action, partner]
            relations.append({"op": "direction", "from": "me", "to": "partner", "via": "action", "directed": True})
            ambiguous += ["상대의 지적·질문에 '응답'한다는 관계는 그림에서 구별되지 않음 (그냥 상대를 향한 행동으로 보임)",
                          "응답의 내용(무엇을 설명할지)은 그림에 없음"]
        else:
            target = _node("target", ref, "object", "referent") if (to_topic and ref) else partner
            if to_topic and not ref:
                ambiguous.append("행동이 향하는 주제를 그릴 아이콘이 없음 → 상대로 그림")
            nodes += [me, action, target]
            relations.append({"op": "direction", "from": "me", "to": target["id"], "via": "action", "directed": True})
            if rel.get("type") == "question_about" and rel.get("valid"):
                comps += ["relation"]
    elif op == "connection":
        if rel.get("type") == "similar_experience":
            # the partner's experience OF the referent (when it can be drawn) <-> my similar experience
            exp = pictogram("personal_experience")
            nodes += [partner | ({"badge": ref, "badge_component": "referent"} if ref else {"badge": exp}), action, me | {"badge": exp}]
            if ref:
                comps.append("referent")
            relations.append({"op": "connection", "from": "partner", "to": "me", "via": "action", "directed": False})
            comps += ["relation"]
        else:  # cross_domain_mapping: two concepts
            a, b = object_glyph(rel["source"]), object_glyph(rel["target"])
            if not (a and b):
                return unsupported("두 분야의 개념을 그릴 아이콘이 없음 — 연결선만 남으면 의미가 없음")
            nodes += [_node("from", a, "object", "relation"), action, _node("to", b, "object", "relation")]
            relations.append({"op": "connection", "from": "from", "to": "to", "via": "action", "directed": False})
            comps += ["relation"]
            ambiguous.append("분야 간 대응의 방향(어느 쪽을 어느 쪽에 비추는지)은 그리지 않음")
    elif op == "shared_interest":
        if not ref:
            return unsupported("공통 관심 대상을 그릴 아이콘이 없음 — 빈 겹침은 무엇을 공유하는지 전하지 못함")
        obj = _node("object", ref, "object", "referent")
        nodes += [partner, me, obj, action]
        groups.append({"kind": "overlap", "members": ["partner", "me"], "shared": "object"})
        relations.append({"op": "shared_interest", "from": "partner", "to": "me", "via": None, "directed": False})
        comps += ["referent", "relation"]
    elif op == "contrast":
        talk = pictogram("personal_experience")
        nodes += [partner | {"badge": talk}, me | {"badge": talk}, action]
        relations.append({"op": "contrast", "from": "partner", "to": "me", "via": None, "directed": False})
        comps += ["relation"]
        ambiguous.append("무엇이 다른지(관점의 내용)는 그림에 없음")
    elif op == "sequence":
        steps = d["sequence"] or ([rel["source"], rel["target"]] if rel.get("valid") else [])
        glyphs = [object_glyph(s) for s in steps]
        if len(steps) < 2 or not all(glyphs):
            return unsupported("순서의 각 단계를 그릴 아이콘이 없음 — 화살표만 남음")
        for i, g in enumerate(glyphs):
            nodes.append(_node(f"step{i + 1}", g, "object", "sequence"))
            if i:
                relations.append({"op": "sequence", "from": f"step{i}", "to": f"step{i + 1}", "via": None, "directed": True})
        nodes.append(action)
        comps += ["sequence"] + (["relation"] if rel.get("valid") else [])
    elif op == "alternative":
        second, why2 = act_glyph(d.get("secondary_action"))
        if second is None:
            return unsupported(why2 or "두 번째 행동의 픽토그램이 없음")
        nodes += [action | {"optional": True}, _node("action2", second, "action", "secondary_action", optional=True)]
        groups.append({"kind": "fork", "members": ["action", "action2"]})
        relations.append({"op": "alternative", "from": "action", "to": "action2", "via": None, "directed": False})
        comps += ["secondary_action"]
    elif op == "return":
        earlier = object_glyph(rel["target"]) if rel.get("valid") else None
        earlier = earlier or ref
        if earlier is None:
            return unsupported("돌아갈 앞 이야기를 그릴 아이콘이 없음 — 무엇으로 돌아가는지 전할 수 없음")
        nodes += [_node("earlier", earlier, "object", "referent", faded=True), action, me]
        relations.append({"op": "return", "from": "me", "to": "earlier", "via": "action", "directed": True})
        comps += ["referent"] + (["relation"] if rel.get("valid") else [])
    elif op == "clarification_target":
        if ref is None:
            return unsupported("확인할 대상을 그릴 아이콘이 없음 — 무엇을 확인할지 전할 수 없음")
        nodes += [action, _node("object", ref, "object", "referent"), partner]
        relations.append({"op": "clarification_target", "from": "action", "to": "object", "via": None, "directed": True})
        comps += ["referent"]

    # The referent as a badge on the target when the operator itself does not draw it (both levels).
    if "referent" not in comps and ref is not None:
        holder = next((n for n in nodes if n["role"] == "person_partner" and n["badge"] is None), None)
        if holder is not None:
            holder["badge"] = ref
            holder["badge_component"] = "referent"
            comps.append("referent")
    if "referent" not in comps:
        out["omitted"].append({"component": "referent", "reason": "대상에 맞는 픽토그램이 없음 (추상적 개념) — 대체하지 않음" if ref is None
                               else f"대상 아이콘({ref['id']})은 있으나 이 연산자 배치에 놓을 자리가 없음"})
        ambiguous.append("무엇에 대한 행동인지(대상)가 그림에 없음")
    if rel.get("valid") and "relation" not in comps:
        out["omitted"].append({"component": "relation", "reason": f"관계 '{rel['ko']}'를 그림에서 구별할 수 없음 — 연산자 '{OPERATORS[op]['ko']}'만 보임"})

    extras = []
    if level == "high":
        if op != "alternative" and d.get("secondary_action"):
            second, why2 = act_glyph(d["secondary_action"])
            if second is not None:
                nodes.append(_node("action2", second, "action", "secondary_action", optional=True))
                relations.append({"op": "optional_addition", "from": "action", "to": "action2", "via": None, "directed": False})
                comps.append("secondary_action")
                extras.append("secondary_action")
            else:
                out["omitted"].append({"component": "secondary_action", "reason": why2})
        if d["uncertainty"]:
            nodes.append(_node("uncertain", pictogram("uncertainty"), "marker", "uncertainty"))
            relations.append({"op": "marks", "from": "uncertain", "to": "action", "via": None, "directed": False})
            comps.append("uncertainty")
            extras.append("uncertainty")
        if not extras:
            return unsupported("중간 밀도 흐름에 더할 의미(선택 행동·불확실성)가 없음 — 채우지 않음")
    else:
        if d.get("secondary_action") and op != "alternative":
            out["omitted"].append({"component": "secondary_action", "reason": "중간 밀도: 주 행동과 관계만"})
        if d["uncertainty"]:
            out["omitted"].append({"component": "uncertainty", "reason": "중간 밀도: 불확실성 표지 없음"})
    for c in ("reason", "conditions"):
        out["omitted"].append({"component": c, "reason": "이유·조건은 글 없이 그릴 수 없음"})

    ambiguous += [a for n in nodes for a in n["glyph"]["ambiguities"][:1]]
    out.update(nodes=nodes, relations=relations, groups=groups, components=list(dict.fromkeys(comps)),
               ambiguities=list(dict.fromkeys(ambiguous)), status="ambiguous" if "referent" not in comps else "ok",
               reason="대상이 그림에 없어 무엇에 대한 행동인지 모호함" if "referent" not in comps else "")
    return out


def icon_set(d: dict, level: str) -> dict:
    """Pictograms for the icon_only / icon_text conditions (the SAME glyphs for both). low: the primary action;
    medium: the action + one more component (the referent object, else the secondary action)."""
    primary, why = act_glyph(d["action"])
    if primary is None:
        return {"status": "unsupported", "reason": why, "icons": [], "components": [], "omitted": []}
    icons = [{"glyph": primary, "component": "action"}]
    omitted = []
    if level == "medium":
        ref = object_glyph(d["referent"])
        second, why2 = act_glyph(d.get("secondary_action"))
        if ref is not None:
            icons.append({"glyph": ref, "component": "referent"})
            if d.get("secondary_action"):
                omitted.append({"component": "secondary_action", "reason": "아이콘 두 개까지 (중간 밀도)"})
        elif second is not None:
            icons.append({"glyph": second, "component": "secondary_action"})
            omitted.append({"component": "referent", "reason": "대상에 맞는 픽토그램이 없음 — 대체하지 않음"})
        else:
            return {"status": "unsupported", "icons": [], "components": [], "omitted": [],
                    "reason": "두 번째 의미(대상·두 번째 행동)에 맞는 픽토그램이 없음 — 아이콘 하나는 낮은 밀도와 같음"}
    elif d.get("referent"):
        omitted.append({"component": "referent", "reason": "낮은 밀도: 주 행동 하나만"})
    return {"status": "ok", "reason": "", "icons": icons, "components": [i["component"] for i in icons], "omitted": omitted}


def vocabulary() -> dict:
    """Documented vocabulary for the inspector and the status of the design lab."""
    return {"version": PICTO_VERSION, "pictograms": PICTOGRAMS, "act_pictogram": ACT_PICTOGRAM,
            "unsupported_acts": UNSUPPORTED_ACT_REASON, "operators": OPERATORS, "qualification_limit": QUALIFICATION_LIMIT,
            "objects": "planner.referent_icon over schemas.ICONS (topical icons; familiarity untested)"}
