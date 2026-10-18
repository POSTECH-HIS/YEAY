"""Generation Inspector, information-type strategies and Fresh Inference runs (Ollama mocked; no GPU, no network).

Checks that traces show what was really sent (the captured request IS the request body), that cache hits and fresh
runs are labelled truthfully, that cancellation stops further model calls, that every strategy carries the same
suggestion and that model-generated explanations are separate from the execution trace. Whether the strategies are
*useful* is a question for people (docs/EVALUATION.md), not for these tests.
"""

import asyncio
import json
import logging
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from app.conversation_service import ConversationService
from app.explore.evolution import EvolutionService
from app.explore.schemas import SuggestionIn
from app.explore.script import parse_script
from app.explore.service import ExploreService
from app.explore.trace import Trace, TraceStore
from app.main import create_app
from app.ollama_client import OllamaClient
from app.session_store import SessionStore
from tests.conftest import make_settings
from tests.test_explore import SCRIPT, candidate, reps
from tests.test_explore_evolution import EVO, SCRIPT as EVO_SCRIPT

STRATEGIES = {
    "anchor": "부산 러닝", "acts": ["ask_more", "express_interest"], "context": "상대: 부산 바다 보며 뛰었다고 함",
    "relational": {"applicable": True, "structure": "question_direction", "structure_reason": "상대의 경험을 묻는 방향이 핵심",
                   "left": "", "right": "", "center": "부산 러닝", "relation": "어땠는지", "options": [], "limitation": ""},
    "scaffold": "부산에서 뛸 때", "ready_response": "부산 바다 보면서 뛰면 어땠어요? 저도 궁금하네요.",
}
FORMAT_EXPLANATION = {"communicates": "개념만 전달", "preserves": "부산 러닝이라는 대상", "omits": "묻는 행동",
                      "ambiguity": "무엇을 할지 모호함", "agency_note": "말은 사용자가 정함"}
SUGGESTION_EXPLANATION = {"observed_evidence": "t4에서 부산 바다를 보며 뛰었다고 말함", "interpretation": "경험을 더 말하고 싶어 할 수 있음",
                          "why_now": "상대가 방금 경험을 꺼냄", "uncertainty": "더 묻기를 원하는지는 알 수 없음"}


class Fake:
    """Answers by the requested schema; records the exact JSON bodies the transport received."""

    def __init__(self, **queues):
        self.queues = {k: list(v) for k, v in queues.items()}
        self.requests: list[dict] = []
        self.on_request = None

    def kind(self, props: dict) -> str:
        for key, name in (("suggestions", "suggestions"), ("anchor", "strategies"), ("observed_evidence", "explain_s"),
                          ("communicates", "explain_f"), ("topic", "evo"), ("keyword", "represent")):
            if key in props:
                return name
        raise AssertionError(props)

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        if self.on_request:
            self.on_request(body)
        kind = self.kind(body["format"].get("properties", {}))
        if kind == "evo":
            uid = re.search(r'<new_utterance>\n\{"id": "(t\d+)"', body["messages"][1]["content"]).group(1)
            from tests.test_explore_evolution import upd
            item = EVO.get(uid, upd())
        else:
            q = self.queues.get(kind, [])
            item = q.pop(0) if q else {"suggestions": []} if kind == "suggestions" else {}
        content = item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)
        return httpx.Response(200, json={"message": {"content": content}, "eval_count": 20, "prompt_eval_count": 300})

    def service(self, capture: bool = True) -> ExploreService:
        client = OllamaClient("http://ollama.secret.test:11435", "fake-qwen", 5, 1, transport=httpx.MockTransport(self.handler))
        return ExploreService(client, capture_prompts=capture)

    def of(self, kind: str) -> list[dict]:
        return [r for r in self.requests if self.kind(r["format"].get("properties", {})) == kind]


def run(coro):
    return asyncio.run(coro)


def script():
    return parse_script(SCRIPT, "date.txt")


def sug(**over) -> SuggestionIn:
    return SuggestionIn(**(candidate() | over))


# ---------------------------------------------------------------- prompt capture


def test_trace_captures_the_exact_request_body_before_it_is_sent():
    fake = Fake(suggestions=[{"suggestions": [candidate()]}])
    svc = fake.service()
    r = run(svc.suggest(script(), 4, "A"))
    full = svc.traces.get(r["trace_id"])
    [call] = full["calls"]
    assert call["stage"] == "llm:suggestion" and call["schema_id"] == "LLMSuggestions"
    [attempt] = call["attempts"]
    assert attempt["request"] == fake.requests[0]  # identical to what the transport received, not a reconstruction
    assert attempt["schema_valid"] is True and json.loads(attempt["raw_output"]) == {"suggestions": [candidate()]}
    assert attempt["options"] == {"temperature": 0.5, "num_ctx": 4096, "num_predict": 420}
    # stages in execution order, each with a duration
    assert [s["stage"] for s in r["trace"]["stages"]] == ["cache_lookup", "context", "llm:suggestion", "validation:grounding"]
    assert r["cache_status"] == "miss" and r["generated_at"] and r["trace"]["stages"][2]["status"] == "ok"


def test_prompt_matches_the_input_range_and_never_contains_future_turns_or_endpoint():
    fake = Fake(suggestions=[{"suggestions": [candidate()]}])
    svc = fake.service()
    r = run(svc.suggest(script(), 4, "A"))
    full = svc.traces.get(r["trace_id"])
    user = full["calls"][0]["attempts"][0]["request"]["messages"][1]["content"]
    ids = re.findall(r'"id": "(t\d+)"', user)
    assert ids == r["context_ids"] == ["t1", "t2", "t3", "t4"]
    dump = json.dumps(full, ensure_ascii=False)
    assert "미래 발화" not in dump  # turn 5
    assert "secret.test" not in dump and "11435" not in dump and "http" not in dump  # no endpoint / service config


def test_retries_and_validation_errors_are_recorded_per_attempt():
    fake = Fake(suggestions=['{"suggestions": "nope"}', {"suggestions": [candidate()]}])
    svc = fake.service()
    r = run(svc.suggest(script(), 4, "A"))
    attempts = svc.traces.get(r["trace_id"])["calls"][0]["attempts"]
    assert [a["schema_valid"] for a in attempts] == [False, True]
    assert attempts[0]["validation_errors"][0]["loc"] == "suggestions"
    assert attempts[1]["options"]["temperature"] == pytest.approx(0.7)  # retry is warmer, as configured
    stage = next(s for s in r["trace"]["stages"] if s["stage"] == "llm:suggestion")
    assert stage["attempts"] == 2 and stage["retried"] is True


def test_prompt_capture_can_be_disabled_keeping_stages_and_timings():
    fake = Fake(suggestions=[{"suggestions": [candidate()]}])
    svc = fake.service(capture=False)
    r = run(svc.suggest(script(), 4, "A"))
    attempt = svc.traces.get(r["trace_id"])["calls"][0]["attempts"][0]
    assert "request" not in attempt and "raw_output" not in attempt and attempt["ms"] >= 0
    assert r["trace"]["prompts_captured"] is False and len(r["trace"]["stages"]) == 4


def test_trace_store_is_bounded_and_clearable():
    store = TraceStore(limit=3)
    traces = [Trace("x", None) for _ in range(5)]
    for t in traces:
        store.put(t)
    assert len(store) == 3 and store.get(traces[0].id) is None and store.get(traces[-1].id) is not None
    assert store.clear() == 3 and len(store) == 0


# ---------------------------------------------------------------- cache labelling and fresh runs


def test_cache_hit_is_labelled_and_points_to_the_original_generation():
    fake = Fake(suggestions=[{"suggestions": [candidate()]}])
    svc = fake.service()
    first = run(svc.suggest(script(), 4, "A"))
    again = run(svc.suggest(script(), 4, "A"))
    assert len(fake.requests) == 1
    assert again["cached"] is True and again["cache_status"] == "hit"
    assert again["trace_id"] == first["trace_id"] and again["generated_at"] == first["generated_at"]
    assert [s["stage"] for s in again["request_trace"]["stages"]] == ["cache_lookup"]
    assert again["request_trace"]["stages"][0]["status"] == "hit"


def test_fresh_runs_reuse_nothing_from_the_shared_cache_or_other_runs():
    fake = Fake(suggestions=[{"suggestions": [candidate()]}] * 4)
    svc = fake.service()
    shared = run(svc.suggest(script(), 4, "A"))
    r1 = run(svc.suggest(script(), 4, "A", run="fresh-1"))
    r1_again = run(svc.suggest(script(), 4, "A", run="fresh-1"))  # revisiting a turn inside the run
    r2 = run(svc.suggest(script(), 4, "A", run="fresh-2"))
    assert len(fake.requests) == 3
    assert (shared["cache_status"], r1["cache_status"], r1_again["cache_status"], r2["cache_status"]) == ("miss", "miss", "hit", "miss")
    assert r1["run"] == "fresh-1" and r1_again["trace_id"] == r1["trace_id"] and r2["trace_id"] != r1["trace_id"]
    assert run(svc.suggest(script(), 4, "A"))["trace_id"] == shared["trace_id"]  # the shared cache is untouched
    assert svc.runs.info("fresh-1")["llm_calls"] == 1


def test_fresh_evolution_run_starts_from_a_clean_state_and_recomputes_every_step():
    fake = Fake()
    explore = fake.service()
    evo = EvolutionService(explore)
    s = parse_script(EVO_SCRIPT, "evo.txt")
    cached = run(evo.snapshot(s, 6))
    n = len(fake.of("evo"))
    fresh = run(evo.snapshot(s, 6, run="fresh-a"))
    assert len(fake.of("evo")) == 2 * n  # nothing reused: the run's chain starts from the empty state
    assert fresh["run"] == "fresh-a" and fresh["cache_status"] == "miss" and fresh["computed_steps"] == 6
    assert [t["label"] for t in fresh["topics"]] == [t["label"] for t in cached["topics"]]
    # every step has its own trace; trivial turns are recorded as skipped, not invented as model calls
    t5 = run(evo.snapshot(s, 5, run="fresh-a"))
    assert t5["cached"] is True and [st["stage"] for st in t5["update"]["trace"]["stages"]] == ["skip:carry_forward", "reduce"]
    assert [st["stage"] for st in fresh["update"]["trace"]["stages"]] == ["context", "llm:state_update", "reduce"]


def test_cancelled_run_sends_no_further_requests_and_is_not_cached():
    fake = Fake(suggestions=[{"suggestions": [candidate()]}])
    svc = fake.service()
    svc.runs.cancel("fresh-x")
    r = run(svc.suggest(script(), 4, "A", run="fresh-x"))
    assert r["status"] == "error" and r["error"] == "cancelled" and fake.requests == []
    assert r["trace"]["stages"][-1] == r["trace"]["stages"][-1] | {"stage": "llm:suggestion", "status": "cancelled"}
    assert run(svc.suggest(script(), 4, "A", run="fresh-y"))["status"] == "ok"  # another run is unaffected


def test_cancelling_during_an_evolution_chain_stops_before_the_next_step():
    fake = Fake()
    explore = fake.service()
    evo = EvolutionService(explore)
    s = parse_script(EVO_SCRIPT, "evo.txt")

    def cancel_after_two(_body):
        if len(fake.of("evo")) == 2:
            explore.runs.cancel("fresh-c")

    fake.on_request = cancel_after_two
    out = run(evo.snapshot(s, 7, run="fresh-c"))
    assert out["status"] == "error" and out["update"]["error"] == "cancelled"
    assert len(fake.of("evo")) == 2 and out["turn"] == 3  # t1, t2 sent; nothing after the cancellation
    fake.on_request = None
    retry = run(evo.snapshot(s, 2, run="fresh-c"))
    assert retry["cached"] is True  # finished steps stay inspectable


# ---------------------------------------------------------------- strategies: one suggestion, many information types


def test_strategies_and_representations_carry_the_same_suggestion_block():
    fake = Fake(represent=[reps()], strategies=[STRATEGIES])
    svc = fake.service()
    s = sug()
    rep = run(svc.represent(script(), 4, "A", s))
    strat = run(svc.strategies(script(), 4, "A", s))
    assert rep["suggestion"] == strat["suggestion"] == s.model_dump()
    block = lambda body: re.search(r"<suggestion>\n(.*)\n</suggestion>", body["messages"][1]["content"]).group(1)
    assert block(fake.of("represent")[0]) == block(fake.of("strategies")[0])
    st = strat["strategies"]
    assert st["semantic_anchor"]["text"] == "부산 러닝" and st["semantic_anchor"]["status"] == "ok"
    assert st["social_action"]["text"] == "더 묻기 · 관심 표현" and st["social_action"]["action_kept"] is True
    assert st["relational"]["structure"] == "question_direction" and st["relational"]["status"] == "ok"
    assert st["scaffold"]["status"] == "ok" and st["ready_response"]["status"] == "ok"
    levels = st["progressive"]["levels"]
    assert [lv["kind"] for lv in levels] == ["compact", "context", "action"]
    assert levels[0]["text"] == "부산 러닝" and levels[2]["text"] == s.action and levels[1]["evidence"] == ["t4"]
    assert strat["prompt_version"] == "strategy-v2" and [x["stage"] for x in strat["trace"]["stages"]] == [
        "input_check", "cache_lookup", "llm:strategies", "validation:strategies", "compose:progressive"]


def test_strategy_limitations_are_reported_not_rewritten():
    bad = STRATEGIES | {
        "anchor": "상대에게 더 묻기", "acts": ["change_topic"], "scaffold": "부산 바다 정말 좋았어요",
        "relational": STRATEGIES["relational"] | {"structure": "action_choice", "center": "부산", "options": ["묻기"]},
    }
    fake = Fake(strategies=[bad, STRATEGIES | {"relational": STRATEGIES["relational"] | {"applicable": False, "limitation": "관계가 없음"}}])
    svc = fake.service()
    st = run(svc.strategies(script(), 4, "A", sug()))["strategies"]
    assert any("행동이 섞임" in w for w in st["semantic_anchor"]["warnings"]) and st["semantic_anchor"]["text"] == "상대에게 더 묻기"
    assert st["social_action"]["action_kept"] is False and st["social_action"]["warnings"]
    assert st["scaffold"]["status"] == "invalid" and st["scaffold"]["error"] == "scaffold_is_complete_sentence"
    assert st["relational"]["status"] == "invalid" and st["relational"]["error"] == "relational_needs_2_to_3_options"
    na = run(svc.strategies(script(), 4, "B", sug()))["strategies"]["relational"]
    assert na["status"] == "not_applicable" and na["model_limitation"] == "관계가 없음"


@pytest.mark.parametrize("structure,slots,error", [
    ("concept_link", {"left": "어려움", "right": "", "relation": "공감"}, "relational_missing_right"),
    ("shared_overlap", {"left": "러닝", "right": "여행", "center": ""}, "relational_missing_center"),
    ("topic_bridge", {"left": "러닝", "right": "부산", "relation": "바다"}, None),
])
def test_relational_structures_require_their_own_slots(structure, slots, error):
    rel = STRATEGIES["relational"] | {"structure": structure, "left": "", "right": "", "center": "", "relation": ""} | slots
    fake = Fake(strategies=[STRATEGIES | {"relational": rel}])
    out = run(fake.service().strategies(script(), 4, "A", sug()))["strategies"]["relational"]
    assert out["error"] == error and out["status"] == ("invalid" if error else "ok")


def test_strategies_reject_future_evidence_and_are_cached_per_run():
    fake = Fake(strategies=[STRATEGIES, STRATEGIES])
    svc = fake.service()
    with pytest.raises(ValueError):
        run(svc.strategies(script(), 3, "A", sug()))  # evidence t4 is after turn 3
    run(svc.strategies(script(), 4, "A", sug()))
    assert run(svc.strategies(script(), 4, "A", sug()))["cache_status"] == "hit"
    assert run(svc.strategies(script(), 4, "A", sug(), run="fresh-s"))["cache_status"] == "miss"
    assert len(fake.of("strategies")) == 2


# ---------------------------------------------------------------- model-generated explanation


def test_explanation_is_on_demand_labelled_and_built_from_the_generated_output():
    fake = Fake(strategies=[STRATEGIES], explain_f=[FORMAT_EXPLANATION], explain_s=[SUGGESTION_EXPLANATION])
    svc = fake.service()
    with pytest.raises(LookupError):
        run(svc.explain(script(), 4, "A", sug(), "semantic_anchor"))  # nothing generated yet: nothing to explain
    assert fake.requests == []
    run(svc.strategies(script(), 4, "A", sug()))
    e = run(svc.explain(script(), 4, "A", sug(), "semantic_anchor"))
    assert e["kind"] == "model_generated_explanation" and "실제 실행 기록" in e["disclaimer"]
    assert e["explanation"] == FORMAT_EXPLANATION and e["trace"]["stages"][-1]["stage"] == "llm:explanation"
    user = fake.of("explain_f")[0]["messages"][1]["content"]
    shown = json.loads(re.search(r"<representation [^>]*>\n(.*)\n</representation>", user).group(1))
    assert shown == {"text": "부산 러닝"}  # the generated content only, no heuristic flags or statuses
    s = run(svc.explain(script(), 4, "A", sug(), "suggestion"))
    assert s["explanation"]["observed_evidence"].startswith("t4") and "<representation" not in fake.of("explain_s")[0]["messages"][1]["content"]
    assert "단계별 사고" in fake.of("explain_s")[0]["messages"][0]["content"]  # asks NOT to write step-by-step reasoning


def test_no_conversation_text_in_logs(caplog):
    caplog.set_level(logging.DEBUG)
    fake = Fake(suggestions=[{"suggestions": [candidate()]}], represent=[reps()], strategies=[STRATEGIES], explain_s=[SUGGESTION_EXPLANATION])
    svc = fake.service()
    run(svc.suggest(script(), 4, "A"))
    run(svc.represent(script(), 4, "A", sug()))
    run(svc.strategies(script(), 4, "A", sug()))
    run(svc.explain(script(), 4, "A", sug(), "suggestion"))
    for text in ("부산", "러닝", "바다", "안녕하세요"):
        assert text not in caplog.text


# ---------------------------------------------------------------- API


def client_for(fake: Fake) -> TestClient:
    settings = make_settings(explore_enabled=True)
    app = create_app(settings, ConversationService(SessionStore(5, 60), settings), None, explore=fake.service())
    return TestClient(app)


def test_api_traces_runs_strategies_and_explanations():
    fake = Fake(suggestions=[{"suggestions": [candidate()]}] * 2, strategies=[STRATEGIES], explain_s=[SUGGESTION_EXPLANATION])
    with client_for(fake) as c:
        sid = c.post("/api/explore/parse", json={"text": SCRIPT}).json()["id"]
        body = {"script": sid, "turn": 4, "assisted_speaker": "A"}
        r = c.post("/api/explore/suggestions", json=body).json()
        full = c.get(f"/api/explore/traces/{r['trace_id']}").json()
        assert full["calls"][0]["attempts"][0]["request"]["messages"][0]["role"] == "system"
        assert c.get(f"/api/explore/traces/{r['trace_id']}", headers={"origin": "http://evil.example"}).status_code == 403
        assert c.get("/api/explore/traces/../../etc").status_code == 404
        assert c.get("/api/explore/traces/" + "0" * 16).status_code == 404
        st = c.post("/api/explore/strategies", json=body | {"suggestion": r["candidates"][0]}).json()
        assert st["strategies"]["semantic_anchor"]["text"] == "부산 러닝"
        assert c.post("/api/explore/explain", json=body | {"suggestion": r["candidates"][0], "target": "keyword"}).status_code == 409
        ex = c.post("/api/explore/explain", json=body | {"suggestion": r["candidates"][0], "target": "suggestion"}).json()
        assert ex["status"] == "ok"
        assert c.post("/api/explore/suggestions", json=body | {"run": "bad run!"}).status_code == 422
        assert c.post("/api/explore/runs/fresh-1/cancel", headers={"origin": "http://evil.example"}).status_code == 403
        assert c.post("/api/explore/runs/fresh-1/cancel").json()["cancelled"] is True
        assert c.post("/api/explore/suggestions", json=body | {"run": "fresh-1"}).json()["error"] == "cancelled"
        fresh = c.post("/api/explore/suggestions", json=body | {"run": "fresh-2"}).json()
        assert fresh["cache_status"] == "miss" and c.get("/api/explore/runs/fresh-2").json()["llm_calls"] == 1
        status = c.get("/api/explore/status").json()
        assert status["traces"]["stored"] >= 4 and "question_direction" in status["relational_structures"]
        assert c.delete("/api/explore/traces").json()["cleared"] >= 4
        assert c.get(f"/api/explore/traces/{r['trace_id']}").status_code == 404


@pytest.mark.parametrize("scaffold,error", [
    ("부산에서 뛸 때", None), ("예를 들어", None), ("러닝 방식에 대해", None), ("저도 처음엔 힘들었는데", None), ("부산 바다는…", None),
    ("러닝을 어떻게 하시나요?", "scaffold_is_complete_sentence"), ("로봇 연구하고 계시네", "scaffold_is_complete_sentence"),
    ("부산에서 뛰었다", "scaffold_is_complete_sentence"), ("부산 바다 보면서 뛰면 정말 좋을 것 같은데", "scaffold_too_long"),
])
def test_scaffold_must_be_an_unfinished_opening(scaffold, error):
    fake = Fake(strategies=[STRATEGIES | {"scaffold": scaffold}])
    out = run(fake.service().strategies(script(), 4, "A", sug()))["strategies"]["scaffold"]
    assert out["error"] == error and out["status"] == ("invalid" if error else "ok")


def test_strategy_prompt_asks_for_a_connective_or_particle_ending():
    fake = Fake(strategies=[STRATEGIES])
    r = run(fake.service().strategies(script(), 4, "A", sug()))
    system = fake.of("strategies")[0]["messages"][0]["content"]
    assert r["prompt_version"] == "strategy-v2" and "연결 어미" in system and "나쁜 예" in system
