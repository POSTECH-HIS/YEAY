"""Encoding density × modality × granularity (density-v1, picto-v1), Ollama mocked.

Contracts only: densities are coverage subsets of ONE locked decomposition, low texts are not truncations, sentence
counts are realized and checked, the high-density suggestion stays separate from the full-response baseline, icon-only
and pictographic flows carry no text in their specs, arrows appear only where direction is meaning, unsupported
mappings are reported instead of substituted, and omissions are explicit. Whether any of it is understood needs people.
"""

import json
import logging

import pytest
from fastapi.testclient import TestClient

from app.conversation_service import ConversationService
from app.explore.density import (
    DENSITY_PROMPT_VERSION, LLMDensityText, RULES, build_matrix, components, reads_as_response, select, sentence_count,
)
from app.explore.pictograms import ACT_PICTOGRAM, OPERATORS, PICTOGRAMS, build_flow, choose_operator, icon_set
from app.explore.schemas import ICONS, SOCIAL_ACTS
from app.main import create_app
from app.session_store import SessionStore
from tests.conftest import make_settings
from tests.test_explore_design import DECOMP, Fake, dec, decomposed, run, script

GOOD = {
    "medium_phrase": "부산 러닝 더 묻기 · 관심",
    "medium_sentence": "상대의 부산 러닝 이야기에 관심을 보이며 더 물어보세요.",
    "high_sentence": "상대가 부산 바다를 보며 뛰었다고 했으니, 그 러닝 이야기에 관심을 보이며 더 물어보세요.",
    "high_two": ["상대가 부산 바다를 보며 뛰었다고 했으니 그 러닝 이야기를 더 물어보세요.",
                 "더 이야기하고 싶은지는 모르니 부담 없이 관심만 보여도 좋아요."],
}


class DensityFake(Fake):
    def __init__(self, density=None, **kw):
        super().__init__(**kw)
        self.q["density"] = list(density or [GOOD] * 4)

    @staticmethod
    def kind(props: dict) -> str:
        return "density" if "high_two" in props else Fake.kind(props)


def designed(fake: DensityFake, **over):
    svc, s, d = decomposed(fake, **over)
    run(svc.design(s, 4, "A", d["decomposition_id"]))
    return svc, s, d


def matrix(gen: dict | None = GOOD, baseline: str | None = "부산 바다 보면서 뛰면 어땠어요?", **over) -> dict:
    d = dec(**over)
    g = LLMDensityText(**gen) if gen else None
    return build_matrix(d, g, baseline, {"phrase_max_words": 6, "sentence_max_words": 25, "two_sentences_max_words": 40},
                        " ".join(t.text for t in script().upto(4)), "안녕하세요. 많이 기다리셨어요? 쉬는 날에는 보통 뭐 하세요?")


def cell(m: dict, cid: str) -> dict:
    return next(c for c in m["cells"] if c["id"] == cid)


# ---------------------------------------------------------------- density planning


def test_densities_are_nested_selections_from_the_same_decomposition():
    d = dec()
    sel = select(d)
    ids = {c["id"] for c in components(d)}
    low, med, high = (sel[k]["components"] for k in ("low", "medium", "high"))
    assert low == ["action"]
    assert set(low) <= set(med) <= set(high) <= ids
    assert med == ["action", "referent", "secondary_action"]
    assert {"relation", "reason", "uncertainty"} <= set(high)
    assert set(sel["high"]["sentence_1"]) | set(sel["high"]["sentence_2"]) == set(high)
    assert not set(sel["high"]["sentence_1"]) & set(sel["high"]["sentence_2"])
    essential = {c["id"] for c in components(d) if c["essential"]}
    assert {"action", "referent", "relation"} <= essential and "secondary_action" not in essential


def test_every_planning_rule_is_labelled_empirical_hypothesis_or_constraint():
    assert RULES and all(r["kind"] in ("empirical", "design_hypothesis", "implementation_constraint") for r in RULES.values())
    assert {r["kind"] for r in RULES.values()} == {"empirical", "design_hypothesis", "implementation_constraint"}


def test_density_and_modality_are_independent_dimensions_with_each_combination_once():
    m = matrix()
    ids = [c["id"] for c in m["cells"]]
    assert len(ids) == len(set(ids))
    combos = {(c["modality"], c["density"], c["granularity"]) for c in m["cells"]}
    for density in ("low", "medium", "high"):
        assert ("icon_only", density, None) in combos and ("pictographic_flow", density, None) in combos
        for gran in ("phrase", "one_sentence", "two_sentences"):
            assert ("text", density, gran) in combos
    # the same density means the same intended components, whatever the modality
    by_density: dict = {}
    for c in m["cells"]:
        if c["density"]:
            by_density.setdefault(c["density"], set()).add(tuple(c["intended"]))
    assert all(len(v) == 1 for v in by_density.values())
    for c in m["cells"]:
        if c["status"] == "unsupported":
            assert c["reason"] and c["spec"] is None and c["coverage"] is None  # nothing filled in for completeness


def test_granularity_validity_and_unsupported_reasons():
    m = matrix()
    assert cell(m, "text:low:one_sentence")["status"] == "unsupported"
    assert cell(m, "text:medium:two_sentences")["status"] == "unsupported"
    assert cell(m, "text:high:phrase")["status"] == "unsupported"
    assert cell(m, "icon_only:high:-")["status"] == "unsupported" and "흐름" in cell(m, "icon_only:high:-")["reason"]
    assert cell(m, "pictographic_flow:low:-")["status"] == "unsupported"
    assert cell(m, "icon_only:low:-")["granularity"] is None  # linguistic granularity does not apply to icon-only
    # without a second group of components, a second sentence would be padding
    m2 = matrix(secondary_action="none", uncertainty=[], does_not_prescribe=[], constraints=[])
    two = cell(m2, "text:high:two_sentences")
    assert two["status"] == "unsupported" and "DR5" in two["reason"]


# ---------------------------------------------------------------- text realization


def test_low_text_is_the_fixed_act_label_not_a_truncated_sentence():
    m = matrix()
    low = cell(m, "text:low:phrase")
    assert low["spec"]["text"] == SOCIAL_ACTS["ask_more"] and low["generator"].startswith("deterministic")
    assert low["status"] == "ok" and low["coverage"]["included_components"] == ["action"]
    assert not any(w.startswith("prefix_of") for c in m["cells"] for w in c["warnings"])
    # a "lower" text that is the start of a denser one is flagged as truncation-like
    cut = matrix(GOOD | {"medium_phrase": "상대가 부산 바다를"})
    assert any(w.startswith("prefix_of:text:high") for w in cell(cut, "text:medium:phrase")["warnings"])


def test_one_and_two_sentence_realizations_are_counted_and_the_second_sentence_must_add_meaning():
    m = matrix()
    one, two = cell(m, "text:high:one_sentence"), cell(m, "text:high:two_sentences")
    assert one["status"] == "ok" and one["properties"]["sentence_count"] == 1
    assert two["status"] == "ok" and two["properties"]["sentence_count"] == 2
    s1, s2 = two["spec"]["sentences"]
    assert set(s2["components"]) - set(s1["components"])  # the second sentence carries new components
    assert "uncertainty" in s2["components"]
    rep = matrix(GOOD | {"high_two": [GOOD["high_two"][0], "상대가 부산 바다를 보며 뛰었다고 했으니 더 물어보세요."]})
    bad = cell(rep, "text:high:two_sentences")
    assert bad["status"] == "invalid" and "second_sentence_adds_nothing" in bad["errors"]
    assert sentence_count("부산 러닝 더 묻기 · 관심") == 0 and sentence_count("하나예요. 둘이에요.") == 2
    phrase = matrix(GOOD | {"medium_phrase": "더 물어보세요"})
    assert "phrase_is_a_sentence" in cell(phrase, "text:medium:phrase")["errors"]


def test_high_density_suggestion_stays_separate_from_the_full_response_baseline():
    m = matrix()
    base = cell(m, "text:-:full_response")
    assert base["baseline"] is True and base["density"] is None and base["spec"]["form"] == "utterance"
    assert base["coverage"]["contradicted_components"] == ["no_exact_wording"]
    assert cell(m, "text:high:one_sentence")["spec"]["text"] != base["spec"]["text"]
    assert cell(m, "text:high:one_sentence")["baseline"] is False
    # a high-density text written as the user's own line is rejected as a response, not accepted as advice
    resp = matrix(GOOD | {"high_sentence": "저도 부산에서 뛰어 봤는데 정말 좋았어요."})
    h = cell(resp, "text:high:one_sentence")
    assert h["status"] == "invalid" and "reads_as_response" in h["errors"]
    assert "no_exact_wording" in h["coverage"]["contradicted_components"]
    assert reads_as_response("“어땠어요?”라고 물어보세요.") and not reads_as_response(GOOD["high_sentence"])
    assert cell(matrix(baseline=None), "text:-:full_response")["status"] == "unavailable"


def test_omissions_are_explicit_and_coverage_is_labelled_a_heuristic():
    m = matrix()
    med = cell(m, "text:medium:phrase")
    assert med["coverage"]["kind"] == "deterministic_check" and med["coverage"]["basis"] == "lexical_heuristic"
    flow = cell(m, "pictographic_flow:high:-")
    omitted = {o["component"]: o["reason"] for o in flow["coverage"]["omitted_components"]}
    assert "reason" in omitted and "글 없이" in omitted["reason"]
    assert all(r for r in omitted.values())
    assert set(flow["coverage"]["included_components"]) | set(flow["coverage"]["partially_included"]) | set(omitted) == set(flow["intended"])


# ---------------------------------------------------------------- icons and flows


def test_icon_only_and_icon_text_use_the_same_allowlisted_icons_and_only_icon_text_has_text():
    m = matrix()
    for density in ("low", "medium"):
        only, both = cell(m, f"icon_only:{density}:-"), cell(m, f"icon_text:{density}:phrase")
        assert only["spec"]["text_free"] is True and only["spec"]["label"] is None
        assert only["properties"]["visible_text"] is False and only["properties"]["chars"] == 0
        assert [i["id"] for i in only["spec"]["icons"]] == [i["id"] for i in both["spec"]["icons"]]
        assert both["spec"]["label"] and both["properties"]["visible_text"]
        for i in only["spec"]["icons"]:
            assert (i["set"] == "picto" and i["id"] in PICTOGRAMS) or (i["set"] == "topic" and i["id"] in ICONS)
            assert i["familiarity"] == "untested"
        assert "icon_familiarity_untested" in only["warnings"]
    assert len(cell(m, "icon_only:low:-")["spec"]["icons"]) == 1 and len(cell(m, "icon_only:medium:-")["spec"]["icons"]) == 2
    # an icon's reading is untested: icons count as at most partially included
    assert cell(m, "icon_only:low:-")["coverage"]["partially_included"] == ["action"]


def test_pictogram_allowlist_covers_every_act_and_unsupported_mappings_are_reported():
    assert set(ACT_PICTOGRAM) == set(SOCIAL_ACTS)
    assert all(v is None or v in PICTOGRAMS for v in ACT_PICTOGRAM.values())
    for p in PICTOGRAMS.values():
        assert p["asset"] and p["ko"] and p["ambiguities"] and p["contexts"]
    m = matrix(action="compliment", secondary_action="none")
    for cid in ("icon_only:low:-", "icon_text:low:phrase", "pictographic_flow:medium:-"):
        c = cell(m, cid)
        assert c["status"] == "unsupported" and "대체하지 않음" in c["reason"]
    assert icon_set(dec(action="compliment"), "low")["icons"] == []


def test_flow_operators_follow_the_relation_and_arrows_mean_direction():
    directed_ops = {k for k, v in OPERATORS.items() if v["directed"]}
    assert directed_ops == {"sequence", "direction", "return", "clarification_target"}
    cases = {
        "question_about": ("direction", True),
        "similar_experience": ("connection", False),
        "contrast": ("contrast", False),
    }
    for rel_type, (op, directed) in cases.items():
        d = dec(relation={"type": rel_type, "source": "부산 바다 러닝", "target": "러닝 이야기"})
        assert choose_operator(d)[0] == op
        f = build_flow(d, "medium")
        assert f["operator"] == op and f["status"] in ("ok", "ambiguous")
        main = [r for r in f["relations"] if r["op"] == op]
        assert main and all(r["directed"] is directed for r in main)
    for c in matrix()["cells"]:
        for r in (c["properties"] or {}).get("relationships", []):
            assert r["directed"] == (r["op"] in directed_ops)  # no arrow without direction or order


def test_optional_secondary_action_is_dashed_and_never_an_obligatory_sequence():
    f = build_flow(dec(), "high")
    opt = [n for n in f["nodes"] if n["component"] == "secondary_action"]
    assert opt and all(n["optional"] for n in opt)
    links = [r for r in f["relations"] if "action2" in (r["from"], r["to"])]
    assert links and not any(r["directed"] for r in links)
    assert not any(r["op"] == "sequence" for r in f["relations"])


def test_explicit_choice_becomes_an_alternative_with_both_options_optional():
    d = dec(relation={"type": "none", "source": "", "target": ""}, does_not_prescribe=["더 묻기 또는 관심만 표현하기 중 하나"])
    f = build_flow(d, "medium")
    assert f["operator"] == "alternative" and all(n["optional"] for n in f["nodes"] if n["role"] == "action")
    assert all(not r["directed"] for r in f["relations"])


def test_flows_report_unsupported_or_ambiguous_instead_of_forcing_a_picture():
    abstract = dec(referent="주도권", relation={"type": "none", "source": "", "target": ""})
    f = build_flow(abstract, "medium")
    assert f["status"] == "ambiguous" and any("대상" in a for a in f["ambiguities"])
    shared = build_flow(dec(referent="주도권", relation={"type": "shared_interest", "source": "주도권", "target": "주도권 고민"}), "medium")
    assert shared["status"] == "unsupported" and "겹침" in shared["reason"]
    qualified = dec(constraints=["서두르지 않기", "평가하지 않기"], uncertainty_essential=True, uncertainty=["비판인지 질문인지 모름", "기분을 모름"])
    assert build_flow(qualified, "medium")["status"] == "unsupported"
    bare = dec(secondary_action="none", uncertainty=[])
    assert build_flow(bare, "high")["status"] == "unsupported"  # nothing to add beyond medium: not padded
    seq = build_flow(dec(relation={"type": "none", "source": "", "target": ""}, sequence=["주도권 묻기", "실험 설명"]), "medium")
    assert seq["status"] == "unsupported" and "단계" in seq["reason"]


def test_uncertainty_is_a_pictogram_marker_and_flow_specs_carry_no_display_text():
    f = build_flow(dec(), "high")
    marker = [n for n in f["nodes"] if n["component"] == "uncertainty"]
    assert marker and marker[0]["glyph"]["id"] == "uncertainty" and marker[0]["glyph"]["set"] == "picto"
    shown_keys = {"text", "label", "caption", "title"}

    def walk(x):
        if isinstance(x, dict):
            assert not (shown_keys & set(x)), f"display text key in flow spec: {shown_keys & set(x)}"
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk({k: f[k] for k in ("nodes", "relations", "groups")})


# ---------------------------------------------------------------- service, locking, trace, API


def test_density_needs_a_locked_decomposition_and_is_cached_per_decomposition_limits_and_run():
    fake = DensityFake()
    svc, s, d = designed(fake)
    did = d["decomposition_id"]
    r = run(svc.density(s, 4, "A", did))
    assert r["status"] == "ok" and r["prompt_version"] == DENSITY_PROMPT_VERSION and r["baseline_available"] is True
    assert r["suggestion"]["action"] == d["suggestion"]["action"]  # the locked suggestion, unchanged
    assert len(fake.of("density")) == 1
    again = run(svc.density(s, 4, "A", did))
    assert again["cache_status"] == "hit" and len(fake.of("density")) == 1
    run(svc.density(s, 4, "A", did, {"phrase_max_words": 3}))
    assert len(fake.of("density")) == 2 and "3어절 이하" in fake.of("density")[-1]["messages"][0]["content"]
    run(svc.density(s, 4, "A", did, run="fresh-d"))
    assert len(fake.of("density")) == 3
    with pytest.raises(LookupError):
        run(svc.density(s, 4, "A", "0" * 16))
    with pytest.raises(ValueError):
        run(svc.density(s, 3, "A", did))  # a decomposition belongs to its turn


def test_density_prompt_sees_only_the_decomposition_and_coverage_plan_and_is_traced():
    fake = DensityFake()
    svc, s, d = designed(fake)
    r = run(svc.density(s, 4, "A", d["decomposition_id"]))
    body = fake.of("density")[0]
    user = body["messages"][1]["content"]
    assert "<coverage_plan>" in user and "<decomposition>" in user
    assert "미래 발화" not in user and "많이 기다리셨어요" not in user  # no conversation turns at all
    trace = svc.x.traces.get(r["trace_id"])
    assert trace["calls"][0]["attempts"][0]["request"] == body  # the exact body as sent
    assert [st["stage"] for st in trace["stages"]][:4] == ["plan:coverage", "cache_lookup", "context", "llm:density_text"]


def test_text_failure_keeps_deterministic_cells_and_reports_the_error():
    fake = DensityFake(density=["{not json"] * 3)
    svc, s, d = designed(fake)
    r = run(svc.density(s, 4, "A", d["decomposition_id"]))
    assert r["status"] == "partial" and r["text_error"] == "llm_invalid_output"
    cells = {c["id"]: c for c in r["cells"]}
    assert cells["text:low:phrase"]["status"] == "ok" and cells["icon_only:low:-"]["status"] == "ok"
    assert cells["text:medium:phrase"]["status"] == "error"


def test_density_api_requires_origin_and_logs_no_conversation_text(caplog):
    fake = DensityFake()
    settings = make_settings(cue_enabled=True, explore_enabled=True)
    app = create_app(settings, ConversationService(SessionStore(5, 60), settings), None, explore=fake.explore())
    client = TestClient(app)
    h = {"Origin": "http://127.0.0.1:5173"}
    sid = client.post("/api/explore/parse", json={"text": open_script(), "name": "d.txt"}, headers=h).json()["id"]
    sug = {"action": "상대가 말한 부산 러닝 경험에 관심을 보이며 더 물어본다.", "category": "follow_up_question",
           "key_terms": ["부산", "러닝"], "evidence_utterance_ids": ["t4"], "rationale": "r"}
    base = {"script": sid, "turn": 4, "assisted_speaker": "A"}
    d = client.post("/api/explore/design/decompose", json=base | {"suggestion": sug}, headers=h).json()
    body = base | {"decomposition_id": d["decomposition_id"]}
    assert client.post("/api/explore/design/density", json=body, headers={"Origin": "http://evil.test"}).status_code == 403
    assert client.post("/api/explore/design/density", json=base | {"decomposition_id": "f" * 16}, headers=h).status_code == 409
    with caplog.at_level(logging.INFO, logger="topicflow.explore"):
        r = client.post("/api/explore/design/density", json=body | {"limits": {"sentence_max_words": 99}}, headers=h)
    assert r.status_code == 200
    out = r.json()
    assert out["config"]["limits"]["sentence_max_words"] == 40  # clamped to the documented range
    assert out["baseline_available"] is False  # representations were not generated in this session
    assert "러닝" not in caplog.text and "부산" not in caplog.text


def open_script() -> str:
    from tests.test_explore import SCRIPT
    return SCRIPT


# ---------------------------------------------------------------- found in the first real-model run (EVALUATION §11)


def test_optional_guidance_does_not_block_flows_only_essential_qualifications_do():
    # picto-v1 counted every constraint and model flag: all four real decompositions (4–6 each) got no flow
    guided = dec(constraints=["너무 벗어나지 않기", "평가하지 않기", "서두르지 않기"], constraint_flags=["no_exact_wording", "no_assumed_emotion"])
    assert build_flow(guided, "medium")["status"] in ("ok", "ambiguous")
    tied = dec(constraints=["평가하지 않기", "서두르지 않기"], essential_meaning=["평가하지 않기", "서두르지 않기"])
    assert build_flow(tied, "medium")["status"] == "unsupported"


def test_a_question_addressed_to_the_partner_is_a_response_not_advice():
    assert reads_as_response("당신이 사회적 제안을 어떻게 이해하나요?")  # measured: written as a medium "suggestion"
    assert reads_as_response("상대의 생각을 물어보세요. 사회적 제안은 구체적으로 어떤 행동을 말하나요?")
    assert not reads_as_response("상대가 사회적 제안을 어떻게 이해하는지 물어보세요.")


def test_a_shared_first_sentence_is_not_reported_as_truncation():
    shared = GOOD | {"medium_sentence": GOOD["high_two"][0]}
    w = cell(matrix(shared), "text:medium:one_sentence")["warnings"]
    assert any(x.startswith("same_first_sentence_as:text:high:two_sentences") for x in w)
    assert not any(x.startswith("prefix_of:") for x in w)


def test_full_response_baseline_keeps_the_existing_validity_checks():
    cut = cell(matrix(baseline="관련 주제를 끌어와"), "text:-:full_response")  # measured: a cut instruction
    assert cut["status"] == "invalid" and cut["errors"] == ["full_response_not_a_sentence"]
    assert cell(matrix(baseline="좋아요"), "text:-:full_response")["errors"] == ["full_response_too_short"]
    invented = cell(matrix(baseline="저는 부산에 혼자 다녀왔어요. 정말 좋았어요."), "text:-:full_response")
    assert "no_invented_experience" in invented["coverage"]["contradicted_components"]


def test_direction_arrows_start_at_the_actor_never_point_at_me():
    # measured: picto-v1 drew response_to as partner -> me with the user's own action icon ("the partner asks me")
    for rel_type in ("response_to", "question_about", "none"):
        d = dec(relation={"type": rel_type, "source": "부산 바다 러닝", "target": "러닝 이야기"} if rel_type != "none"
                else {"type": "none", "source": "", "target": ""})
        f = build_flow(d, "medium")
        for r in f["relations"]:
            if r["op"] == "direction":
                assert r["to"] != "me" and r["from"] in ("me", "from"), (rel_type, r)
    rt = build_flow(dec(relation={"type": "response_to", "source": "부산 바다 러닝", "target": "러닝 이야기"}), "medium")
    assert any("응답" in a for a in rt["ambiguities"]) and "relation" not in rt["components"]
    assert any(o["component"] == "relation" and "구별" in o["reason"] for o in rt["omitted"])


def test_spoken_endings_count_as_sentences():
    # measured in the third real run: "나누자" / "알아보자" phrases passed as phrases and baselines were called fragments
    assert sentence_count("부산 여행 경험 나누자") == 1 and sentence_count("공통 관심사에 대해 더 자세히 알아보자") == 1
    assert sentence_count("연구자 · 참가자 모집") == 0  # nouns ending in 자 are not sentences
    assert "phrase_is_a_sentence" in cell(matrix(GOOD | {"medium_phrase": "공통 관심사 더 알아보자"}), "text:medium:phrase")["errors"]
    assert cell(matrix(baseline="부산 여행 경험 나누자"), "text:-:full_response")["status"] == "ok"


def test_similar_experience_flow_draws_the_referent_as_the_partners_experience():
    d = dec(action="share_experience", secondary_action="none", referent="부산 여행",
            relation={"type": "similar_experience", "source": "부산 여행 경험", "target": "비슷한 여행"})
    f = build_flow(d, "medium")
    partner = next(n for n in f["nodes"] if n["role"] == "person_partner")
    assert partner["badge"]["id"] == "travel" and "referent" in f["components"] and f["status"] == "ok"


def test_icon_text_label_inherits_the_form_errors_of_its_phrase():
    m = matrix(GOOD | {"medium_phrase": "공통 관심사 더 알아보자"})
    c = cell(m, "icon_text:medium:phrase")
    assert c["status"] == "invalid" and c["errors"] == ["label:phrase_is_a_sentence"]
    assert cell(m, "icon_only:medium:-")["status"] == "ok"  # the icons alone are unaffected
