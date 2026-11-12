"""Conversation Evolution Model tests (Ollama mocked with httpx.MockTransport; no GPU, no network).

Structure and safety only: stable ids, continuity/deepening/transition/return, attribution and uncertainty rules,
no future context, caching (replay and view switching make no extra model calls) and the three suggestion input
conditions. Whether the model's interpretations are *good* is judged by researchers on real-model output
(docs/EVALUATION.md), not here.
"""

import asyncio
import json
import re

import httpx
from fastapi.testclient import TestClient

from app.explore.evolution import CONNECTION_TTL, EvolutionService, LLMEvolutionUpdate, empty_state, reduce
from app.explore.script import parse_script
from app.explore.service import ExploreService
from app.main import create_app
from app.ollama_client import OllamaClient
from tests.conftest import make_settings

SCRIPT = """A: 쉬는 날에는 보통 뭐 하세요?
B: 요즘은 러닝해요. 뛰고 나면 기분이 좋아서요.
A: 저도 가끔 뛰어요. 기록보다는 바깥 구경이 좋더라고요.
B: 특히 여행 가서 아침에 뛰는 걸 좋아해요.
A: 네
B: 지난달에 부산 갔을 때 바다 보면서 뛰었어요.
A: 부산 좋죠. 저는 얼마 전에 혼자 여행 다녀왔어요.
B: 미래 발화: 이 문장은 6턴 시점의 모델에게 보이면 안 됩니다.
"""


def upd(about="", relation="none", earlier="new", interests=(), connections=(), question=(False, ""), resolves=(), directions=(), note="n"):
    return {"topic": {"about": about, "relation": relation, "earlier": earlier}, "interests": list(interests),
            "connections": list(connections), "question": {"open": question[0], "label": question[1]},
            "resolves": list(resolves), "directions": list(directions), "note": note}


# Scripted evolution deltas by utterance id (the fake model answers by the id of <new_utterance>).
EVO = {
    "t1": upd(question=(True, "쉬는 날 하는 일")),
    "t2": upd("러닝", "different", interests=[{"speaker": "B", "label": "러닝", "kind": "stated", "topic": "new", "evidence": ["t2"]}],
              resolves=["Q1"], directions=[{"label": "러닝을 시작한 계기", "kind": "deepen", "topics": ["T1"]}]),
    "t3": upd("뛰기", "same", interests=[{"speaker": "A", "label": "바깥 구경", "kind": "stated", "topic": "T1", "evidence": ["t3"]}],
              directions=[{"label": "러닝 시작 계기", "kind": "deepen", "topics": ["T1"]}]),
    "t4": upd("여행지 아침 러닝", "detail",
              connections=[{"source": "T2", "target": "new", "label": "x", "basis": "observed", "evidence": ["t4"]}],  # T2 = itself
              directions=[]),
    "t6": upd("부산 여행", "different",
              interests=[{"speaker": "A", "label": "바다", "kind": "stated", "topic": "new", "evidence": ["t6"]}],  # t6 is B's
              connections=[{"source": "T1", "target": "new", "label": "부산 러닝", "basis": "inferred", "evidence": ["t6"]}],
              directions=[{"label": "부산에서 뛴 경험", "kind": "connect", "topics": ["T1", "new"]}]),
    "t7": upd("러닝", "different", interests=[{"speaker": "A", "label": "혼자 여행", "kind": "stated", "topic": "", "evidence": ["t7"]}]),
}


class FakeOllama:
    def __init__(self, evo=None, suggestions=None):
        self.evo = dict(EVO if evo is None else evo)
        self.suggestions = suggestions or []
        self.requests: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        props = body["format"].get("properties", {})
        if "topic" in props:
            user = body["messages"][1]["content"]
            uid = re.search(r'<new_utterance>\n\{"id": "(t\d+)"', user).group(1)
            item = self.evo.get(uid, upd())
        else:
            item = self.suggestions.pop(0) if self.suggestions else {"suggestions": []}
        return httpx.Response(200, json={"message": {"content": json.dumps(item, ensure_ascii=False)}, "eval_count": 30, "prompt_eval_count": 400})

    def services(self) -> tuple[ExploreService, EvolutionService]:
        explore = ExploreService(OllamaClient("http://o.test", "fake-qwen", 5, 1, transport=httpx.MockTransport(self.handler)))
        return explore, EvolutionService(explore)

    def evo_requests(self) -> list[dict]:
        return [r for r in self.requests if "topic" in r["format"].get("properties", {})]


def run(coro):
    return asyncio.run(coro)


def script():
    return parse_script(SCRIPT, "evo.txt")


def build(fake=None, turn=7):
    fake = fake or FakeOllama()
    _, evo = fake.services()
    s = script()
    snaps = [run(evo.snapshot(s, t)) for t in range(0, turn + 1)]
    return fake, evo, s, snaps


def topic(snap, tid):
    return next(t for t in snap["topics"] if t["id"] == tid)


def test_topic_continuity_updates_one_node_and_deepening_adds_a_child():
    _, _, _, snaps = build()
    s3 = snaps[3]
    assert [t["id"] for t in s3["topics"]] == ["T1"]  # "same" (in other words) did not create a node
    t1 = topic(s3, "T1")
    assert t1["mentions"] == [2, 3] and t1["status"] == "active" and t1["support"] == "observed" and t1["parent"] is None
    s4 = snaps[4]
    t2 = topic(s4, "T2")
    # lexical heuristic: only 1 of 3 words ("아침") occurs in "여행 가서 아침에 뛰는 걸" -> inferred
    assert (t2["label"], t2["parent"], t2["support"]) == ("여행지 아침 러닝", "T1", "inferred")
    assert topic(s4, "T1")["status"] == "context"  # the parent of the active topic
    assert s4["transitions"][-1]["kind"] == "deepen"
    assert any(e["type"] == "topic_deepened" for e in s4["events"])


def test_transition_creates_a_topic_and_a_shift_record():
    _, _, _, snaps = build()
    s6 = snaps[6]
    assert s6["active_topic"] == "T3" and topic(s6, "T3")["label"] == "부산 여행" and topic(s6, "T3")["parent"] is None
    assert s6["transitions"][-1] | {"id": None} == {"id": None, "from": "T2", "to": "T3", "turn": 6, "kind": "shift"}
    assert topic(s6, "T2")["status"] == "recent"


def test_returning_to_an_earlier_topic_reactivates_it_instead_of_duplicating():
    _, _, _, snaps = build()
    s7 = snaps[7]
    # the model called it "new" with the same label: matched to T1, recorded as a return
    assert [t["id"] for t in s7["topics"]] == ["T1", "T2", "T3"]
    assert s7["active_topic"] == "T1" and topic(s7, "T1")["returns"] == [7]
    assert s7["transitions"][-1]["kind"] == "return"
    assert any(e["type"] == "topic_returned" for e in s7["events"])
    assert s7["update"]["dropped"][0]["reason"] == "label_matched_existing_topic"


def test_ids_are_stable_across_turns():
    _, _, _, snaps = build()
    for prev, cur in zip(snaps[1:], snaps[2:]):
        for kind in ("topics", "interests", "connections", "threads", "directions"):
            before = {x["id"]: x.get("label", x.get("source")) for x in prev[kind]}
            after = {x["id"]: x.get("label", x.get("source")) for x in cur[kind]}
            assert set(before) <= set(after), kind  # nothing disappears (removed items keep their id and a status)
            if kind != "directions":  # directions may be refined (label history kept)
                assert all(after[i] == before[i] for i in before), kind


def test_interests_are_attributed_by_evidence_and_labelled_stated_or_inferred():
    _, _, _, snaps = build()
    s7 = snaps[7]
    by_label = {(i["speaker"], i["label"]): i for i in s7["interests"]}
    assert by_label[("B", "러닝")]["kind"] == "stated"
    assert by_label[("A", "바깥 구경")]["kind"] == "stated"
    assert ("A", "바다") not in by_label  # cited utterance t6 was said by B
    assert any(d["reason"] == "no_evidence_from_that_speaker" for d in snaps[6]["update"]["dropped"])
    # "혼자 여행" is in A's own words at t7 -> stays stated
    assert by_label[("A", "혼자 여행")]["kind"] == "stated"


def test_stated_interest_without_lexical_support_is_downgraded():
    evo = {"t2": upd("러닝", "different", interests=[{"speaker": "B", "label": "마라톤 대회", "kind": "stated", "topic": "new", "evidence": ["t2"]}])}
    _, _, _, snaps = build(FakeOllama(evo), 2)
    assert snaps[2]["interests"][0]["kind"] == "inferred"
    assert snaps[2]["update"]["dropped"][0]["reason"] == "stated_without_lexical_support_downgraded"


def test_shared_interests_need_both_speakers_on_one_topic():
    _, _, _, snaps = build()
    shared = snaps[3]["shared_interests"]
    assert shared == [{"basis": "same_topic", "topic": "T1", "a": ["I2"], "b": ["I1"], "kind": "stated"}]


def test_connections_without_evidence_are_uncertain_and_speculation_expires():
    _, _, _, snaps = build()
    assert snaps[4]["connections"] == []  # "new" at t4 is T2 itself: no self-connection
    assert any(d["reason"] == "unknown_or_same_topic" for d in snaps[4]["update"]["dropped"])
    r = snaps[6]["connections"][0]
    assert (r["source"], r["target"], r["status"]) == ("T1", "T3", "inferred")
    # an inferred connection that is never re-proposed is removed after CONNECTION_TTL turns
    s = script()
    prev = snaps[7]
    turns = s.turns + [type(s.turns[0])(i, f"t{i}", "A", "네") for i in range(9, 9 + CONNECTION_TTL)]
    for i in range(8, 6 + CONNECTION_TTL + 1):
        prev = reduce(prev, turns[:i], None, "carry_forward")
    assert prev["connections"][0]["status"] == "removed"
    assert any(e["type"] == "connection_removed" for e in prev["events"])
    # observed claim without evidence -> uncertain
    u = LLMEvolutionUpdate.model_validate(upd("부산", "same", connections=[{"source": "T1", "target": "T3", "label": "x", "basis": "observed", "evidence": []}]))
    out = reduce(snaps[6], s.turns[:7], u, "model")
    assert out["connections"][0]["status"] == "inferred"  # existing R1 kept its status; the new claim adds nothing
    out2 = reduce(snaps[5], s.turns[:6], LLMEvolutionUpdate.model_validate(
        upd("부산 여행", "different", connections=[{"source": "T1", "target": "new", "label": "x", "basis": "observed", "evidence": ["t99"]}])), "model")
    assert out2["connections"][0]["status"] == "uncertain"


def test_threads_open_and_resolve_only_by_the_other_speaker():
    _, _, _, snaps = build()
    assert snaps[1]["threads"][0] | {} == {"id": "Q1", "speaker": "A", "label": "쉬는 날 하는 일", "status": "open", "opened_turn": 1,
                                           "topic": None, "evidence": ["t1"]}
    assert snaps[2]["threads"][0]["status"] == "resolved" and snaps[2]["threads"][0]["resolved_by"] == "t2"


def test_directions_appear_get_refined_weaken_and_disappear():
    _, _, _, snaps = build()
    d2 = snaps[2]["directions"][0]
    assert d2["id"] == "D1" and d2["strength"] == "new"
    d3 = snaps[3]["directions"][0]  # same kind + topics, new wording -> same id, label history kept
    assert d3["id"] == "D1" and d3["label"] == "러닝 시작 계기" and d3["history"][0]["label"] == "러닝을 시작한 계기" and d3["strength"] == "steady"
    assert snaps[4]["directions"][0]["strength"] == "weak"
    assert snaps[5]["directions"][0]["strength"] == "weak"  # t5 "네": no model call, no ageing
    assert snaps[6]["directions"][0]["status"] == "removed"
    assert snaps[6]["directions"][1]["kind"] == "connect" and snaps[6]["directions"][1]["topics"] == ["T1", "T3"]


def test_unknown_ids_are_dropped_and_reported_not_guessed():
    out = reduce(empty_state(), script().turns[:1], LLMEvolutionUpdate.model_validate(upd("", "different", "T9", resolves=["Q7"])), "model")
    assert out["topics"] == [] and out["active_topic"] is None
    assert {d["reason"] for d in out["update"]["dropped"]} == {"about_invalid", "not_an_open_question"}


def test_no_future_context_reaches_the_model_and_prefix_states_do_not_depend_on_later_turns():
    fake, evo, s, snaps = build(turn=6)
    for r in fake.evo_requests():
        assert "미래 발화" not in json.dumps(r, ensure_ascii=False)
        new_id = int(re.search(r'<new_utterance>\n\{"id": "t(\d+)"', r["messages"][1]["content"]).group(1))
        assert not any(f'"id": "t{k}"' in r["messages"][1]["content"] for k in range(new_id + 1, 9))
    # same prefix inside a longer, different script -> same state at that turn
    other = parse_script(SCRIPT.replace("미래 발화: 이 문장은 6턴 시점의 모델에게 보이면 안 됩니다.", "완전히 다른 마지막 말"), "x.txt")
    fake2 = FakeOllama()
    _, evo2 = fake2.services()
    a = run(evo2.snapshot(other, 6))
    provenance = ("trace_id", "trace", "generated_at", "latency_ms")  # per-run execution metadata (ids, timestamps, timing), not state
    strip = lambda x: {k: ({j: w for j, w in v.items() if j not in provenance} if k == "update" else v) for k, v in x.items()
                       if k not in ("script_id", "cached", "computed_steps", "cache_status")}
    assert strip(a) == strip(snaps[6])


def test_backchannel_turns_carry_the_state_forward_without_a_model_call():
    fake, _, _, snaps = build(turn=5)
    assert snaps[5]["update"]["source"] == "carry_forward"
    assert len(fake.evo_requests()) == 4  # t1-t4; t5 "네" skipped


def test_replay_backward_and_forward_and_speaker_switch_make_no_new_calls():
    fake, evo, s, snaps = build()
    n = len(fake.requests)
    for t in (3, 7, 1, 6, 0, 7):
        r = run(evo.snapshot(s, t))
        assert r["cached"] is True and r["turn"] == t
    assert len(fake.requests) == n
    assert run(evo.snapshot(s, 4))["topics"] == snaps[4]["topics"]


def test_jumping_ahead_computes_missing_prefixes_in_order_once():
    fake = FakeOllama()
    _, evo = fake.services()
    s = script()
    r = run(evo.snapshot(s, 4))
    assert r["computed_steps"] == 4 and r["topics"][1]["parent"] == "T1"
    ids = [re.search(r'"id": "(t\d+)"', x["messages"][1]["content"].split("<new_utterance>")[1]).group(1) for x in fake.evo_requests()]
    assert ids == ["t1", "t2", "t3", "t4"]
    assert run(evo.snapshot(s, 6))["computed_steps"] == 2


def test_transport_errors_are_not_cached():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(500, json={"error": "down"})

    explore = ExploreService(OllamaClient("http://o.test", "m", 5, 1, transport=httpx.MockTransport(handler)))
    evo = EvolutionService(explore)
    r = run(evo.snapshot(script(), 2))
    assert r["status"] == "error" and r["turn"] == 1
    run(evo.snapshot(script(), 2))
    assert calls["n"] >= 2  # retried, not served from cache


def cand(action, refs=(), ev=("t6",), terms=("부산",)):
    return {"action": action, "category": "follow_up_question", "key_terms": list(terms), "evidence_utterance_ids": list(ev),
            "rationale": "r", **({"state_refs": list(refs)} if refs is not None else {})}


def test_three_conditions_use_documented_inputs_and_state_refs_are_validated():
    fake = FakeOllama(suggestions=[
        {"suggestions": [cand("상대가 부산 바다를 보며 뛴 경험을 더 물어본다.", refs=None)]},  # current_turn
        {"suggestions": [cand("러닝과 여행을 이어 부산 러닝 경험을 묻는다.", refs=("T1", "T3", "R1", "Z9"))]},  # evolution
    ])
    _, evo = fake.services()
    s = script()
    cur = run(evo.suggest(s, 6, "A", "current_turn"))
    assert cur["input"]["turn_ids"] == ["t6"] and cur["input"]["state"] is None and cur["status"] == "ok"
    sent = fake.requests[-1]["messages"][1]["content"]
    assert '"id": "t5"' not in sent and "<state>" not in sent
    full = run(evo.suggest(s, 6, "A", "evolution"))
    assert full["input"]["turn_ids"] == [f"t{i}" for i in range(1, 7)] and "T1" in full["input"]["state"]["ids"]
    c = full["candidates"][0]
    assert c["state_refs"] == ["T1", "T3", "R1"] and c["state_refs_dropped"] == ["Z9"] and c["condition"] == "evolution"
    assert "<state>" in fake.requests[-1]["messages"][1]["content"]
    assert '"role": "user"' in fake.requests[-1]["messages"][1]["content"]  # interests are relative to the assisted user
    fake.suggestions.append({"suggestions": [cand("상대의 부산 러닝 이야기를 더 듣는다.", refs=None)]})
    win = run(evo.suggest(s, 6, "A", "window"))  # the existing Exploration Mode request, tagged with its condition
    assert win["condition"] == "window" and win["candidates"][0]["condition"] == "window"
    assert "condition" not in run(evo.explore.suggest(s, 6, "A"))["candidates"][0]  # its cached result is not mutated
    # cached per condition: asking again makes no call
    n = len(fake.requests)
    assert run(evo.suggest(s, 6, "A", "evolution"))["cached"] is True and len(fake.requests) == n


def test_condition_suggestions_of_a_fresh_run_are_not_served_from_the_shared_cache():
    """Fresh Inference (D22) reuses nothing: the same condition, turn and speaker in a run is a new model call."""
    fake = FakeOllama(suggestions=[{"suggestions": [cand("상대가 부산 바다를 보며 뛴 경험을 더 물어본다.", refs=None)]} for _ in range(3)])
    _, evo = fake.services()
    s = script()
    shared = run(evo.suggest(s, 6, "A", "current_turn"))
    n = len(fake.requests)
    fresh = run(evo.suggest(s, 6, "A", "current_turn", run="fresh-l"))
    assert len(fake.requests) == n + 1 and fresh["cache_status"] == "miss" and fresh["run"] == "fresh-l"
    assert fresh["key"] != shared["key"]
    assert run(evo.suggest(s, 6, "A", "current_turn"))["cache_status"] == "hit"  # the shared namespace is unchanged
    assert run(evo.suggest(s, 6, "A", "current_turn", run="fresh-l"))["cache_status"] == "hit"  # revisiting inside the run


def test_current_turn_condition_rejects_evidence_and_terms_it_did_not_see():
    fake = FakeOllama(suggestions=[{"suggestions": [cand("러닝 이야기를 이어간다.", refs=None, ev=("t2",), terms=("러닝",))]}])
    _, evo = fake.services()
    r = run(evo.suggest(script(), 7, "B", "current_turn"))
    assert r["candidates"] == [] and r["dropped"][0]["reason"] == "evidence_not_in_visible_context"


def test_no_forced_suggestion_without_meaningful_context():
    fake = FakeOllama()
    _, evo = fake.services()
    s = script()
    r = run(evo.suggest(s, 5, "A", "current_turn"))  # "네"
    assert r["status"] == "insufficient_context" and not any("suggestions" in x["format"].get("properties", {}) for x in fake.requests)
    r = run(evo.suggest(s, 1, "B", "evolution"))  # no topic yet
    assert r["status"] == "insufficient_context"


def make_client(fake: FakeOllama):
    explore, _ = fake.services()
    return TestClient(create_app(make_settings(), explore=explore))


def test_api_builds_state_switching_speaker_or_view_needs_no_new_calls():
    fake = FakeOllama()
    client = make_client(fake)
    h: dict = {}  # no Origin = non-browser client (allowed); a foreign Origin is rejected
    with client:
        sid = client.get("/api/explore/library/blind_date").json()["id"]
        assert client.post("/api/explore/evolution", json={"script": sid, "turn": 0}, headers=h).json()["topics"] == []
        loaded = client.post("/api/explore/parse", json={"text": SCRIPT, "name": "evo.txt"}, headers=h).json()["id"]
        for t in range(1, 7):
            r = client.post("/api/explore/evolution", json={"script": loaded, "turn": t}, headers=h)
            assert r.status_code == 200 and r.json()["turn"] == t
        n = len(fake.requests)
        again = client.post("/api/explore/evolution", json={"script": loaded, "turn": 4}, headers=h).json()
        assert again["cached"] is True and len(fake.requests) == n
        assert client.post("/api/explore/evolution", json={"script": loaded, "turn": 99}, headers=h).status_code == 422
        assert client.post("/api/explore/evolution", json={"script": loaded, "turn": 2}, headers={"origin": "http://evil.example"}).status_code == 403
        st = client.get("/api/explore/status").json()
        assert st["evolution"]["prompt_version"] == "evo-v1"


def test_depth_is_capped_and_transition_like_connection_labels_are_dropped():
    s = script()
    state = empty_state()
    chain = [("러닝", "different"), ("아침 러닝", "detail"), ("여행지 아침 러닝", "detail"), ("부산 바다 러닝", "detail")]
    for i, (about, rel) in enumerate(chain, 1):
        conns = [{"source": "T1", "target": "new", "label": "러닝에서 아침 러닝으로", "basis": "observed", "evidence": [f"t{i}"]}] if i == 2 else []
        conns += [{"source": "T1", "target": "new", "label": "주제 전환", "basis": "inferred", "evidence": []}] if i == 3 else []
        state = reduce(state, s.turns[:i], LLMEvolutionUpdate.model_validate(upd(about, rel, connections=conns)), "model")
        if i == 2:
            assert state["update"]["dropped"][0]["reason"] == "generic_label_not_a_relationship"
    parents = {t["label"]: t["parent"] for t in state["topics"]}
    assert parents == {"러닝": None, "아침 러닝": "T1", "여행지 아침 러닝": "T2", "부산 바다 러닝": "T2"}  # 4th level -> sibling
    out = reduce(state, s.turns[:5], LLMEvolutionUpdate.model_validate(
        upd("러닝", "different", connections=[{"source": "T1", "target": "T3", "label": "러닝", "basis": "observed", "evidence": ["t5"]}])), "model")
    assert out["connections"] == [] and out["update"]["dropped"][-1]["reason"] == "label_repeats_a_topic"
    assert state["connections"] == []
    assert any(d["reason"] == "depth_cap_made_sibling" for d in state["update"]["dropped"])


def test_evolution_condition_grounds_key_terms_in_earlier_turns_and_observed_state_labels_only():
    fake = FakeOllama(suggestions=[{"suggestions": [
        cand("러닝 이야기를 다시 꺼낸다.", refs=("T1",), ev=("t7",), terms=("러닝",)),  # observed topic label / earlier turns
        cand("마라톤 대회 이야기를 꺼낸다.", refs=("T1",), ev=("t7",), terms=("마라톤 대회",)),  # nowhere in the conversation
    ]}])
    _, evo = fake.services()
    s = parse_script("\n".join(["A: 요즘 러닝해요."] + [f"{'B' if i % 2 else 'A'}: 다른 이야기 {i}번째예요" for i in range(1, 18)]), "long.txt")
    for i in range(1, 19):
        evo._put(evo.chain_keys(s, i)[-1], {**empty_state(), "turn": i, "topics": [
            {"id": "T1", "label": "러닝", "parent": None, "support": "observed", "status": "dormant", "first_turn": 1, "last_turn": 1,
             "mentions": [1], "returns": [], "evidence": ["t1"]}], "counters": {"T": 1, "R": 0, "I": 0, "Q": 0, "D": 0, "X": 0}})
    r = run(evo.suggest(s, 18, "A", "evolution"))
    assert "t1" not in r["input"]["turn_ids"]  # outside the 16-turn window, but summarised by the state
    assert [c["action"] for c in r["candidates"]] == ["러닝 이야기를 다시 꺼낸다."]
    assert r["dropped"][0]["reason"] == "key_terms_not_in_conversation"


def test_evolution_call_counter_counts_every_model_response_including_retries():
    """The status counter is research instrumentation: a retried step costs two model calls, not one."""
    fake = FakeOllama()
    invalid_once = {"t2"}
    handler = fake.handler

    def flaky(request: httpx.Request) -> httpx.Response:
        user = json.loads(request.content)["messages"][1]["content"]
        m = re.search(r'<new_utterance>\n\{"id": "(t\d+)"', user)
        if m and m.group(1) in invalid_once:
            invalid_once.discard(m.group(1))
            fake.requests.append(json.loads(request.content))
            return httpx.Response(200, json={"message": {"content": "{}"}})  # schema-invalid: the step retries
        return handler(request)

    explore = ExploreService(OllamaClient("http://o.test", "fake-qwen", 5, 1, transport=httpx.MockTransport(flaky)))
    evo = EvolutionService(explore)
    r = run(evo.snapshot(script(), 2))
    assert r["update"]["source"] == "model"
    assert evo.calls == len(fake.evo_requests()) == explore.calls == 3  # t1 once, t2 twice
