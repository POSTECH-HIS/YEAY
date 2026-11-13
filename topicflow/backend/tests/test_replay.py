"""Scenario Replay (D33): sample personas, scripts, runs through the real ConversationService, checks; flow policy;
previous-topic link exclusion; exam-period bridge. LLM mocked (FakeOllama)."""

from app.chat.schemas import Turn
from app.chat.session_store import utcnow
from app.replay.samples import samples, summary
from app.replay.scenarios import scenarios
from app.replay.service import evaluate_checks
from app.topics import flow, retrieval
from app.topics import context as tctx
from tests.conftest import make_client, make_settings
from tests.test_recommendation import FakeOllama, make_recommender, output


def T(*pairs):
    return [Turn(speaker=s, text=t, timestamp=utcnow()) for s, t in pairs]


def test_samples_are_synthetic_and_scored_with_conf_v1():
    pool = samples()
    assert set(pool) >= {"jimin", "seojun", "harin"}
    jimin = pool["jimin"].model()
    assert all(i.confidence_breakdown is not None and 0 < i.confidence <= 1 for i in jimin.interests)
    s = summary(pool["jimin"])
    assert s["synthetic"] is True and "합성" in s["description"]
    assert "브이로그" not in str(s["interests"])  # interest summaries carry no evidence titles
    # watching is not doing: the marathon persona has no confirmed participation
    run = next(i for i in pool["seojun"].model().interests if i.canonical_name == "러닝")
    assert run.engagement_type == "content_consumption" and not run.user_confirmed


def test_scripts_cover_scenarios_a_to_g():
    lib = scenarios()
    assert sorted(s.letter for s in lib.values()) == list("ABCDEFG")
    for s in lib.values():
        assert 6 <= len(s.turns) <= 10 and s.checks and s.expected
    assert [lane["id"] for lane in lib["G_two_users"].lanes] == ["context", "personal", "partner"]


def test_exam_period_bridges_to_cooking_but_lunch_does_not():
    model = samples()["jimin"].model()
    links, _ = retrieval.retrieve(model, T(("A", "다음 주 중간고사라 걱정돼요."), ("B", "저도 시험기간엔 밥을 대충 먹어요.")), None)
    cook = [link for link in links if link.name == "요리"]
    assert cook and cook[0].connection_type == "thematic_bridge" and cook[0].bridge == "시험 기간 간단한 끼니"
    links, _ = retrieval.retrieve(model, T(("A", "점심 뭐 드셨어요?"), ("B", "김치찌개 먹었어요.")), None)
    assert not [link for link in links if link.name == "요리"]


def test_links_from_a_left_topic_are_excluded():
    model = samples()["jimin"].model()
    trip = [("A", "부산 여행 어땠어요?"), ("B", "바다가 좋았어요."), ("A", "사진 많이 찍었어요?"), ("B", "아 근데 조별과제 발표 준비하셨어요?")]
    links, considered = retrieval.retrieve(model, T(*trip), None)
    assert not links and {c.name: c.excluded_reason for c in considered}["여행"] == "topic_shifted"
    later = T(*trip, ("A", "아직이요. 자료 조사만 했어요."), ("B", "역할 분담부터 해야겠어요."))
    links, considered = retrieval.retrieve(model, later, None)
    assert not links and {c.name: c.excluded_reason for c in considered}["여행"] == "previous_topic"
    # the model renaming the topic is not a shift: no marker, the link stays
    same = T(("B", "저 지난달에 하프 마라톤 뛰었어요."), ("A", "얼마나 걸렸어요?"), ("B", "2시간 조금 넘게요."), ("A", "다들 힘들어하더라고요."))
    ctx = tctx.ConversationContext(topic_history=[tctx.TopicSpan(topic="마라톤", from_turn=1, to_turn=2),
                                                  tctx.TopicSpan(topic="마라톤 경험이나 준비", from_turn=3, to_turn=3)], based_on_turn_count=3)
    links, _ = retrieval.retrieve(samples()["seojun"].model(), same, ctx)
    assert [link.name for link in links] == ["러닝"]


def test_mid_turn_contrast_is_not_a_topic_shift():
    base = [("A", "교토는 어땠어요?"), ("B", "골목이 예뻤어요. 숙소도 좋았고요."), ("A", "몇 박 묵었어요?")]
    assert not retrieval.topic_shifted(T(*base, ("B", "4박 5일이요. 근데 일정이 너무 빡빡해서 좀 아쉬웠어요.")))
    assert retrieval.topic_shifted(T(*base, ("B", "아 근데 다음 주 조별과제 발표 준비는 하셨어요?")))


def test_flow_states():
    assert flow.assess(T(("A", "안녕하세요"))).state == "warming_up"
    assert flow.assess(T(("A", "교토는 어땠어요?"), ("B", "좋았어요."), ("A", "아 그렇구나."), ("B", "네..."))).state == "needs_help"
    rich = ("B", "4박 5일이요. 근데 일정이 너무 빡빡해서 좀 아쉬웠어요.")
    assert flow.assess(T(("A", "몇 박 하셨어요?"), rich, ("A", "아 그렇구나."))).as_dict() == {"state": "needs_help", "reason": "backchannel"}
    assert flow.assess(T(("A", "방학 때 뭐 하셨어요?"), ("B", "그냥요."))).as_dict() == {"state": "needs_help", "reason": "terse_answer"}
    flowing = T(("A", "연습은 일주일에 몇 번 정도 하세요?"), ("B", "보통 화요일이랑 목요일 저녁에 두 번 모여서 합주해요."),
                ("A", "정기 공연 무대는 학교 강당에서 하나요?"), ("B", "네 학생회관 대강당에서 하고 작년에 관객이 많이 왔어요."))
    assert flow.assess(flowing).state == "flowing"


def _api(fake, **kw):
    rec = make_recommender(fake)
    return make_client(make_settings(max_turn_chars=200, max_sessions=20, **kw), rec, rec.client.health)


def test_replay_api_runs_every_lane_through_the_pipeline():
    fake = FakeOllama(output(current="일본 여행", candidates=[("교토 골목 산책", "deepening", [3]), ("다음 여행 계획", "transition", [3])]))
    c = _api(fake)
    lib = c.get("/api/replay/scenarios").json()
    assert lib["profile_available"] is False and len(lib["scenarios"]) == 7
    detail = c.get("/api/replay/scenarios/A_direct").json()
    assert detail["owner_model"]["synthetic"] is True and detail["expected"]
    assert c.post("/api/replay/runs", json={"scenario_id": "A_direct", "model": "profile"}).status_code == 409
    run = c.post("/api/replay/runs", json={"scenario_id": "A_direct"}).json()
    assert [lane["id"] for lane in run["lanes"]] == ["context", "personal"] and run["lanes"][1]["model_label"].startswith("샘플")
    state = c.post(f"/api/replay/runs/{run['run_id']}/step").json()
    first = state["steps"][0]["lanes"]
    assert all(x["held"] and not x["ran"] and x["trigger"] == "held:too_short" for x in first)  # one turn: no round yet
    for _ in range(len(detail["turns"]) - 1):
        state = c.post(f"/api/replay/runs/{run['run_id']}/step").json()
    assert state["finished"] and state["checks"]
    assert c.post(f"/api/replay/runs/{run['run_id']}/step").status_code == 409
    personal = [x for st in state["steps"] for x in st["lanes"] if x["lane_id"] == "personal" and x["ran"]]
    assert personal and any(link["name"] == "여행" and link["eligible"] for x in personal for link in x["links"])
    # the context-only lane never sends interests; the personalized lane does (and never evidence titles)
    bodies = [r["messages"][1]["content"] for r in fake.requests]
    assert any("<user_interests>" in b for b in bodies) and any("<user_interests>" not in b for b in bodies)
    assert not any("브이로그" in b for b in bodies)
    assert "candidates" in personal[0]  # debug mode (settings default) shows ranked candidates + rejections
    assert c.delete(f"/api/replay/runs/{run['run_id']}").status_code == 204
    assert c.get(f"/api/replay/runs/{run['run_id']}").status_code == 404


def test_two_user_scenario_uses_each_persons_model_only_in_their_lane():
    fake = FakeOllama(output(current="겨울방학 계획", candidates=[("후쿠오카 일정", "deepening", [2])]))
    c = _api(fake)
    run = c.post("/api/replay/runs", json={"scenario_id": "G_two_users"}).json()
    for _ in range(4):
        state = c.post(f"/api/replay/runs/{run['run_id']}/step").json()
    lanes = {x["lane_id"]: x for x in state["steps"][-1]["lanes"]}
    names = lambda lane: {link["name"] for link in lanes[lane]["links"]}  # noqa: E731
    assert "일본어 공부" in names("partner") and "일본어 공부" not in names("personal")
    assert not names("context")
    partner_prompts = [r for r in fake.requests if "B 화자" in r["messages"][0]["content"] or "speaker B" in r["messages"][0]["content"]]
    assert all("여행" not in r["messages"][1]["content"].split("<user_interests>")[1] for r in partner_prompts if "<user_interests>" in r["messages"][1]["content"])


def test_candidates_are_debug_only():
    c = _api(FakeOllama(output(candidates=[("교토 골목 산책", "deepening", [2])])), debug=False)
    run = c.post("/api/replay/runs", json={"scenario_id": "A_direct"}).json()
    for _ in range(2):
        state = c.post(f"/api/replay/runs/{run['run_id']}/step").json()
    assert all("candidates" not in x for x in state["steps"][-1]["lanes"])


def test_session_out_carries_flow():
    fake = FakeOllama(output(candidates=[("러닝 코스", "deepening", [2])]))
    c = _api(fake)
    sid = c.post("/api/sessions").json()["session_id"]
    r = c.post(f"/api/sessions/{sid}/turns", json={"speaker": "A", "text": "안녕하세요"}).json()
    assert r["flow"] == {"state": "warming_up", "reason": "too_short"}


def test_checks_are_mechanical():
    s = scenarios()["C_none"]
    row = {"lane_id": "personal", "ran": True, "status": "ok", "personalization": "no_relevant_interest", "links": [],
           "suggestions": [{"topic": "룸메이트와 규칙", "source": "context"}], "flow": {"state": "steady"}, "transition": "start"}
    result = {c["check"]: c["passed"] for c in evaluate_checks(s, [{"lanes": [row]}])}
    assert result == {"personalization_all:no_relevant_interest": True, "no_youtube_source": True, "no_model_errors": True}
