"""Representation Design Lab (decomposition -> plan -> encoding -> preservation checks), Ollama mocked.

These check contracts, not usefulness: evidence grounding, locking, rule-driven planning (including unsupported
families), allowlisted symbols, typed relations, preservation verdicts, trace completeness, caching / fresh runs and
isolation from future turns. Whether any representation is understood or helpful needs people (docs/EVALUATION.md).
"""

import asyncio
import json
import logging

import httpx
import pytest
from fastapi.testclient import TestClient

from app.conversation_service import ConversationService
from app.explore.design import DesignService
from app.explore.encoding import COMPONENTS, LLMEncoding, build_specs, preservation
from app.explore.planner import ACT_ICON, DEVICES, FAMILY_IDS, LAYOUTS, RULES, plan, referent_icon
from app.explore.schemas import ICONS, SuggestionIn
from app.explore.script import parse_script
from app.explore.semantics import RELATION_TYPES, LLMDecomposition, validate_decomposition
from app.explore.service import ExploreService
from app.main import create_app
from app.ollama_client import OllamaClient
from app.session_store import SessionStore
from tests.conftest import make_settings
from tests.test_explore import SCRIPT, candidate

DECOMP = {
    "claims": [{"text": "부산 바다 보면서 뛰었다", "status": "observed", "utterance_ids": ["t4"]},
               {"text": "더 이야기하고 싶어 할 수 있음", "status": "hypothetical", "utterance_ids": []}],
    "action": "ask_more", "secondary_action": "express_interest", "referent": "부산 러닝", "target": "partner",
    "relation": {"type": "question_about", "source": "부산 바다 러닝", "target": "뛰어 본 느낌"},
    "question_focus": "뛰어 본 느낌", "sequence": [], "essential_meaning": ["상대의 부산 러닝 경험을 더 묻기"],
    "optional_context": ["러닝이 취미"], "constraint_flags": ["no_exact_wording", "no_assumed_emotion"], "constraints": [],
    "uncertainty": ["더 말하고 싶은지 모름"], "uncertainty_essential": False, "does_not_prescribe": ["정확한 질문 문장"],
}
ENC = {"anchor": "부산 러닝", "question_topic": "부산 러닝 느낌?", "source_label": "부산 바다 러닝", "target_label": "뛴 느낌",
       "steps": [], "scaffold": "부산에서 뛸 때", "full_response": "부산 바다 보면서 뛰면 어땠어요? 힘드셨겠어요.",
       "fit_notes": [{"family": "pictorial", "note": "질문 행동은 그림으로 약함"}]}
VERIFY = {"verdicts": [{"component": "action", "status": "partial", "note": "묻기가 암시됨"}]}


class Fake:
    def __init__(self, decomp=None, enc=None, verify=None):
        self.q = {"decomp": list(decomp or [DECOMP]), "enc": list(enc or [ENC] * 4), "verify": list(verify or [VERIFY])}
        self.requests: list[dict] = []

    @staticmethod
    def kind(props: dict) -> str:
        return "decomp" if "claims" in props else "enc" if "fit_notes" in props else "verify" if "verdicts" in props else "suggest"

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        k = self.kind(body["format"].get("properties", {}))
        q = self.q.get(k, [])
        item = (q.pop(0) if len(q) > 1 else q[0]) if q else {"suggestions": [candidate()]}
        content = item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)
        return httpx.Response(200, json={"message": {"content": content}, "eval_count": 20, "prompt_eval_count": 300})

    def explore(self) -> ExploreService:
        return ExploreService(OllamaClient("http://ollama.secret.test:11435", "fake-qwen", 5, 1, transport=httpx.MockTransport(self.handler)))

    def of(self, kind: str) -> list[dict]:
        return [r for r in self.requests if self.kind(r["format"].get("properties", {})) == kind]


def run(coro):
    return asyncio.run(coro)


def script():
    return parse_script(SCRIPT, "date.txt")


def sug(**over) -> SuggestionIn:
    return SuggestionIn(**(candidate() | over))


def decomposed(fake: Fake, **over):
    svc = DesignService(fake.explore())
    s = script()
    d = run(svc.decompose(s, 4, "A", sug(**over)))
    return svc, s, d


def dec(**over) -> dict:
    out, _ = validate_decomposition(LLMDecomposition(**(DECOMP | over)), sug(), script().upto(4))
    return out


# ---------------------------------------------------------------- decomposition + evidence


def test_decomposition_is_validated_and_hallucinated_evidence_is_rejected():
    bad = DECOMP | {"claims": [{"text": "부산 바다 보면서 뛰었다", "status": "observed", "utterance_ids": ["t4", "t99"]},
                               {"text": "외로움을 느낀다", "status": "observed", "utterance_ids": ["t2"]},
                               {"text": "미래의 말", "status": "observed", "utterance_ids": ["t5"]}]}
    _, _, d = decomposed(Fake(decomp=[bad]))
    assert d["status"] == "ok" and d["locked"] is True
    codes = [e["code"] for e in d["events"]]
    assert codes.count("hallucinated_evidence_id") == 2  # t99 and the future turn t5 (not visible at turn 4)
    claims = d["decomposition"]["claims"]
    assert claims[0]["utterance_ids"] == ["t4"] and claims[0]["status"] == "observed"
    assert claims[1]["status"] == "inferred" and claims[1]["model_status"] == "observed"  # not in the cited utterance
    assert claims[2]["utterance_ids"] == [] and claims[2]["status"] == "inferred"
    assert "relation_endpoint_not_in_conversation" in codes  # "뛰어 본 느낌" is the model's paraphrase


def test_decomposition_sees_no_future_turns_and_refuses_future_evidence():
    fake = Fake()
    _, _, d = decomposed(fake)
    prompt = json.dumps(fake.of("decomp")[0], ensure_ascii=False)
    assert "미래 발화" not in prompt and "ollama.secret.test" not in prompt
    with pytest.raises(ValueError):
        decomposed(Fake(), evidence_utterance_ids=["t5"])
    assert d["evidence"][0]["id"] == "t4" and d["evidence"][0]["role"] == "partner"


def test_relation_direction_comes_from_the_type_table_not_the_model():
    assert dec()["relation"]["direction"] == "directed"
    sim = dec(relation={"type": "similar_experience", "source": "부산 바다", "target": "러닝"})
    assert sim["relation"]["direction"] == "mutual" and sim["relation"]["layout"] == "experience_link"
    assert {v["direction"] for v in RELATION_TYPES.values()} == {None, "mutual", "directed"}
    assert dec(relation={"type": "contrast", "source": "부산", "target": "부산"})["relation"]["valid"] is False


def test_policy_flags_are_applied_by_code_and_model_slips_are_reported():
    d = dec(constraint_flags=["no_pressure"])
    assert d["constraint_flags"][:2] == ["no_exact_wording", "no_invented_experience"]
    assert d["constraint_sources"] == {"no_exact_wording": "policy", "no_invented_experience": "policy", "no_pressure": "model"}
    _, events = validate_decomposition(LLMDecomposition(**(DECOMP | {
        "referent": "주도권, 실험 결과", "relation": {"type": "shared_interest", "source": "B의 러닝", "target": "나의 러닝"},
        "question_focus": "어떤 여행지가 가장 좋았나요?", "constraints": ["같은 문장"], "uncertainty": ["같은 문장"]})), sug(), script().upto(4))
    codes = {e["code"] for e in events}
    assert {"referent_multiple_concepts", "speaker_code_in_component", "question_focus_is_a_sentence", "same_text_in_several_fields"} <= codes


def test_unusable_decomposition_is_marked_invalid_not_repaired():
    _, _, d = decomposed(Fake(decomp=[DECOMP | {"essential_meaning": [" "]}]))
    assert d["status"] == "invalid" and d["error"] == "decomposition_unusable"


# ---------------------------------------------------------------- planning


def test_plan_marks_families_unsupported_instead_of_forcing_them():
    p = plan(dec(action="empathize", secondary_action="none", referent="혼자 식당", question_focus="",
                 relation={"type": "none", "source": "", "target": ""}))
    fams = p["families"]
    assert fams["relational"]["status"] == fams["structured_visual"]["status"] == "unsupported"
    assert fams["question_direction"]["status"] == "unsupported"  # not a question
    assert fams["action_cue"]["status"] == "candidate" and "R11_anchor_omits_action" in fams["semantic_anchor"]["rules"]
    assert set(p["eligible"]) <= set(FAMILY_IDS) and all(r["kind"] == "design_hypothesis" for r in p["rules"].values())


def test_rules_are_configurable_and_every_decision_names_its_rules():
    d = dec(action="empathize", secondary_action="none", question_focus="")
    off = plan(d, {"R8_question_only_for_questions": False})
    assert off["families"]["question_direction"]["status"] == "candidate" and off["rules"]["R8_question_only_for_questions"]["enabled"] is False
    on = plan(d)
    assert "R8_question_only_for_questions" in on["families"]["question_direction"]["rules"]
    for fam in on["families"].values():
        assert len(fam["rules"]) == len(fam["reasons"])
    assert set(RULES) == set(on["rules"])


def test_pictorial_only_for_imageable_referents_and_layout_follows_relation_type():
    assert referent_icon("부산 러닝") == "running" and plan(dec())["families"]["pictorial"]["status"] == "candidate"
    assert referent_icon("혼밥 경험") is None
    assert plan(dec(referent="연구 동기"))["families"]["pictorial"]["status"] in ("candidate", "unsupported")
    assert plan(dec(referent="어려움"))["families"]["pictorial"]["status"] == "unsupported"
    assert plan(dec())["families"]["structured_visual"]["variant"] == "question_target"
    seq = plan(dec(relation={"type": "none", "source": "", "target": ""}, sequence=["한계 인정", "보완 계획"]))
    assert seq["families"]["structured_visual"]["status"] == "candidate" and seq["families"]["structured_visual"]["variant"] == "sequence"
    assert set(LAYOUTS.values()) >= {"overlap", "contrast", "mapping", "sequence", "question_target"}


def test_symbols_come_only_from_the_allowlist_and_mappings_are_stable():
    assert {i for i in ACT_ICON.values() if i} <= set(ICONS)
    d = dec()
    p = plan(d)
    specs = build_specs(LLMEncoding(**ENC), d, p["families"], script().upto(4))
    icons = specs["symbolic"]["spec"]["variants"]["icon_only"]["icons"]
    assert icons and all(i["id"] in ICONS for i in icons) and specs["symbolic"]["spec"]["familiarity"] == "untested"
    again = build_specs(LLMEncoding(**ENC | {"anchor": "다른 앵커"}), d, p["families"], script().upto(4))
    assert again["symbolic"]["spec"]["variants"]["icon_only"] == specs["symbolic"]["spec"]["variants"]["icon_only"]
    assert specs["pictorial"]["spec"]["scene"] == "running" and specs["pictorial"]["spec"]["placement"] == "partner"


# ---------------------------------------------------------------- encoding + preservation


def test_specs_are_data_only_and_unsupported_families_have_none():
    d = dec(relation={"type": "none", "source": "", "target": ""})
    p = plan(d)
    specs = build_specs(LLMEncoding(**ENC), d, p["families"], script().upto(4))
    assert specs["relational"] == {"status": "unsupported", "spec": None, "issues": [], "error": None}
    blob = json.dumps(specs, ensure_ascii=False)
    assert "<" not in blob and "script" not in blob.lower()
    assert specs["full_response"]["spec"]["baseline"] is True
    bad = build_specs(LLMEncoding(**ENC | {"scaffold": "부산에서 뛰었어요?", "question_topic": "부산에서 뛰면 어땠어요"}), d, p["families"], script().upto(4))
    assert bad["scaffold"]["status"] == "invalid" and bad["question_direction"]["error"] == "question_topic_is_a_sentence"
    instr = build_specs(LLMEncoding(**ENC | {"full_response": "B가 어떤 여행지가 좋았는지 물어본다.", "anchor": "B의 러닝"}), d, p["families"], script().upto(4))
    assert instr["full_response"]["error"] == "full_response_is_an_instruction"
    assert "화자 기호(A/B)가 단서에 들어감" in instr["full_response"]["issues"] + instr["semantic_anchor"]["issues"]


@pytest.mark.parametrize("text,expected", [
    ("공감한다", True), ("공통 관심사를 찾는다", True), ("어떤 여행지가 좋았는지 물어본다.", True), ("질문하기", True),
    ("부산 바다 보면서 뛰면 어땠어요?", False), ("저도 그런 적 있어요.", False), ("감사합니다.", False), ("좋은 지적이라고 생각합니다", False),
])
def test_instruction_form_is_not_a_ready_response(text, expected):
    from app.explore.encoding import is_instruction
    assert is_instruction(text) is expected


def test_relation_label_is_the_typed_relation_not_model_text():
    d = dec()
    specs = build_specs(LLMEncoding(**ENC), d, plan(d)["families"], script().upto(4))
    assert specs["relational"]["spec"]["label"] == RELATION_TYPES["question_about"]["ko"]
    assert specs["relational"]["spec"]["direction"] == "directed"


def test_preservation_distinguishes_preserved_omitted_and_contradicted():
    d = dec()
    p = plan(d)
    vis = script().upto(4)
    specs = build_specs(LLMEncoding(**ENC), d, p["families"], vis)
    pv = {k: preservation(k, v["spec"], d, vis, "A") for k, v in specs.items() if v["spec"]}
    assert pv["action_cue"]["components"]["action"]["status"] == "preserved"
    assert pv["action_cue"]["components"]["referent"]["status"] == "omitted" and "referent" in pv["action_cue"]["essential_lost"]
    assert pv["semantic_anchor"]["components"]["action"]["status"] == "omitted"
    assert pv["semantic_anchor"]["components"]["referent"]["status"] == "preserved"
    fr = pv["full_response"]["components"]["constraints"]["flags"]
    assert fr["no_exact_wording"]["status"] == "contradicted"
    assert fr["no_assumed_emotion"]["status"] == "contradicted"  # "힘드셨겠어요" — no such feeling was mentioned
    assert pv["scaffold"]["components"]["constraints"]["flags"]["no_exact_wording"]["status"] == "partial"
    assert pv["symbolic"]["components"]["action"]["basis"] == "allowlist_mapping"
    assert pv["relational"]["components"]["relation"]["status"] in ("preserved", "partial")
    for v in pv.values():
        assert set(v["components"]) <= set(COMPONENTS)
        assert all(c["status"] in ("preserved", "partial", "omitted", "contradicted", "cannot_determine") for c in v["components"].values())


def test_uncertainty_is_checked_only_when_essential():
    d = dec(uncertainty_essential=True)
    p = plan(d)
    vis = script().upto(4)
    specs = build_specs(LLMEncoding(**ENC), d, p["families"], vis)
    assert specs["symbolic"]["spec"]["hedge"] is True and p["families"]["symbolic"]["status"] == "caution"
    pv = preservation("full_response", specs["full_response"]["spec"], d, vis, "A")
    assert pv["components"]["uncertainty"]["status"] == "preserved"  # "어땠어요?" keeps the open question
    assert "uncertainty" not in preservation("full_response", specs["full_response"]["spec"], dec(), vis, "A")["components"]


# ---------------------------------------------------------------- locking, traces, caching


def test_locked_suggestion_regenerates_representations_without_changing_meaning():
    fake = Fake(enc=[ENC, ENC | {"anchor": "바다 러닝"}])
    svc, s, d = decomposed(fake)
    did = d["decomposition_id"]
    first = run(svc.design(s, 4, "A", did))
    again = run(svc.design(s, 4, "A", did))
    assert again["cache_status"] == "hit" and len(fake.of("enc")) == 1
    fresh = run(svc.design(s, 4, "A", did, run="regen-1"))
    assert fresh["cache_status"] == "miss" and len(fake.of("enc")) == 2 and len(fake.of("decomp")) == 1
    assert fresh["suggestion"] == first["suggestion"] and fresh["decomposition_id"] == did
    assert fresh["representations"]["semantic_anchor"]["spec"]["text"] == "바다 러닝"
    with pytest.raises(ValueError):
        run(svc.design(s, 3, "A", did))  # another turn: the locked decomposition does not apply
    with pytest.raises(LookupError):
        run(svc.design(s, 4, "A", "0" * 16))


def test_design_trace_is_complete_and_encoding_sees_only_the_decomposition_and_cited_utterances():
    fake = Fake()
    svc, s, d = decomposed(fake)
    r = run(svc.design(s, 4, "A", d["decomposition_id"]))
    full = svc.x.traces.get(r["trace_id"])
    stages = [x["stage"] for x in full["stages"]]
    assert stages[:2] == ["plan:rules", "cache_lookup"] and "llm:encoding" in stages and stages[-1].startswith("encode:specs")
    body = full["calls"][0]["attempts"][0]["request"]
    assert body == fake.of("enc")[0]
    user = body["messages"][1]["content"]
    assert "<decomposition>" in user and "부산 바다 보면서" in user
    assert "분위기 좋네요" not in user and "미래 발화" not in user  # no re-interpretation of the whole conversation
    rep = r["representations"]
    assert all(k in rep for k in FAMILY_IDS)
    for v in rep.values():
        assert v["plan"]["rules"] is not None
        if v["spec"] is not None:
            assert {"words", "visual_elements", "relationships", "dictated_words"} <= set(v["properties"])
    assert rep["pictorial"]["model_fit_note"] == "질문 행동은 그림으로 약함"


def test_device_budget_flags_long_formats():
    fake = Fake()
    svc, s, d = decomposed(fake)
    r = run(svc.design(s, 4, "A", d["decomposition_id"], device="minimal"))
    assert r["representations"]["full_response"]["plan"]["status"] == "caution"
    assert "R10_device_budget" in r["representations"]["full_response"]["plan"]["rules"]
    assert DEVICES["minimal"]["max_words"] < DEVICES["phone_overlay"]["max_words"]


def test_model_verification_is_on_demand_and_labelled():
    fake = Fake()
    svc, s, d = decomposed(fake)
    did = d["decomposition_id"]
    with pytest.raises(LookupError):
        run(svc.verify(s, 4, "A", did, "semantic_anchor"))
    run(svc.design(s, 4, "A", did))
    v = run(svc.verify(s, 4, "A", did, "symbolic"))
    assert v["kind"] == "model_judgement" and "정답이 아니" in v["disclaimer"] and v["verdicts"][0]["component"] == "action"
    assert "아이콘" in fake.of("verify")[0]["messages"][1]["content"]


def test_no_conversation_text_in_logs(caplog):
    caplog.set_level(logging.DEBUG)
    fake = Fake()
    svc, s, d = decomposed(fake)
    run(svc.design(s, 4, "A", d["decomposition_id"]))
    assert "부산" not in caplog.text and "러닝" not in caplog.text


# ---------------------------------------------------------------- API


def test_api_decompose_design_verify():
    fake = Fake()
    settings = make_settings(explore_enabled=True)
    app = create_app(settings, ConversationService(SessionStore(5, 60), settings), None, explore=fake.explore())
    with TestClient(app) as c:
        sid = c.post("/api/explore/parse", json={"text": SCRIPT}).json()["id"]
        body = {"script": sid, "turn": 4, "assisted_speaker": "A"}
        assert c.post("/api/explore/design/decompose", json=body | {"suggestion": candidate()}, headers={"origin": "http://evil.example"}).status_code == 403
        assert c.post("/api/explore/design/decompose", json=body | {"suggestion": candidate(ev=("t5",))}).status_code == 422
        d = c.post("/api/explore/design/decompose", json=body | {"suggestion": candidate()}).json()
        did = d["decomposition_id"]
        assert c.post("/api/explore/design/verify", json=body | {"decomposition_id": did, "family": "scaffold"}).status_code == 409
        r = c.post("/api/explore/design/representations", json=body | {"decomposition_id": did, "rules": {"R3_imageable_pictorial": False}, "device": "near_eye"}).json()
        assert r["status"] == "ok" and r["plan"]["rules"]["R3_imageable_pictorial"]["enabled"] is False and r["plan"]["device"] == "near_eye"
        assert c.post("/api/explore/design/representations", json=body | {"decomposition_id": "zz"}).status_code == 422
        assert c.post("/api/explore/design/representations", json=body | {"decomposition_id": "0" * 16}).status_code == 409
        assert c.post("/api/explore/design/verify", json=body | {"decomposition_id": did, "family": "scaffold"}).json()["status"] == "ok"
        st = c.get("/api/explore/status").json()["design"]
        assert st["plan_rules_version"] == "plan-rules-v1" and "question_about" in st["relation_types"]
