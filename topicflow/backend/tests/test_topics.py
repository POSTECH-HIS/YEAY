"""Recommendation pipeline: context model, interest retrieval, filtering/ranking, conditions, triggering.
LLM mocked (FakeOllama); User Model synthetic."""

import asyncio
import json
from datetime import datetime, timedelta, timezone

from app.chat.schemas import Turn
from app.chat.service import ConversationService
from app.chat.session_store import SessionStore, utcnow
from app.topics import context as tctx
from app.topics import rank, retrieval, trigger
from app.usermodel.confidence import compute
from app.usermodel.schemas import Evidence, Interest, UserModel
from tests.conftest import make_client, make_settings
from tests.test_recommendation import FakeOllama, make_recommender, output

NOW = datetime(2026, 10, 1, tzinfo=timezone.utc)


def ev(eid, title, channel, days=5, source="liked_video"):
    return Evidence(evidence_id=eid, source_type=source, title=title, channel_title=channel, timestamp=NOW - timedelta(days=days))


EVIDENCE = [
    ev("r1", "초보 러닝 훈련법", "러닝코치"), ev("r2", "마라톤 페이스 조절", "런랩"), ev("r3", "러닝화 리뷰", "장비랩"),
    ev("p1", "도쿄 야경 사진 찍기", "포토스쿨"), ev("p2", "필름카메라 입문", "카메라맨"), ev("p3", "인물 사진 구도", "포토스쿨"),
    ev("k1", "아이돌 무대 직캠", "직캠채널"), ev("k2", "아이돌 무대 직캠 2", "직캠채널"),
    ev("o1", "옛날 우쿨렐레 강좌", "악기", days=900),
]


def interest(iid, name, cats, ev_ids, related=(), engagement="content_consumption", status="active", confirmed=False):
    items = [e for e in EVIDENCE if e.evidence_id in ev_ids]
    score, br = compute(name, items, NOW, confirmed)
    return Interest(interest_id=iid, canonical_name=name, categories=cats, related_topics=list(related), evidence_ids=list(ev_ids),
                    evidence_count=len(items), confidence=score, confidence_breakdown=br, engagement_type=engagement, status=status,
                    user_confirmed=confirmed, inferred_at=NOW, updated_at=NOW)


def user_model(**overrides) -> UserModel:
    interests = overrides.get("interests") or [
        interest("i_00000001", "러닝", ["hobbies_activities"], ["r1", "r2", "r3"], ["마라톤", "러닝화"], "activity_interest"),
        interest("i_00000002", "사진", ["hobbies_activities"], ["p1", "p2", "p3"], ["카메라", "야경"]),
        interest("i_00000003", "케이팝", ["cultural", "entertainment_media"], ["k1", "k2"], ["아이돌"]),
        interest("i_00000004", "우쿨렐레", ["hobbies_activities"], ["o1"], ["악기"]),
    ]
    return UserModel(created_at=NOW, updated_at=NOW, sources=[], build={}, interests=interests)


class FakeSource:
    def __init__(self, model):
        self.m = model
        self.calls = 0

    def model(self, slot=None):
        self.calls += 1
        return self.m

    def evidence_by_ids(self, ids):
        return [e for e in EVIDENCE if e.evidence_id in ids]

    def active_name(self):
        return "사람 A"


def turns(*pairs):
    return [Turn(speaker=s, text=t, timestamp=utcnow()) for s, t in pairs]


TRIP = [("B", "다음 달에 일본 여행 가려고 해요."), ("A", "어디로 갈 생각이에요?"), ("B", "도쿄나 오사카를 생각 중이에요.")]


# ---------- context model ----------


def test_context_tracks_transitions_returns_and_questions():
    ts = turns(*TRIP)
    c1 = tctx.update(None, tctx.Analysis(current_topic="일본 여행"), ts)
    assert c1.topic_transition == "start" and c1.recent_questions[0].turn == 2
    c2 = tctx.update(c1, tctx.Analysis(current_topic="일본 여행 계획"), ts + turns(("A", "좋네요")))
    assert c2.topic_transition == "continue" and len(c2.topic_history) == 1 and c2.topic_history[0].to_turn == 4
    c3 = tctx.update(c2, tctx.Analysis(current_topic="회사 생활"), ts + turns(("A", "좋네요"), ("B", "요즘 회사 바빠요")))
    assert c3.topic_transition == "shift" and c3.recent_topics[:2] == ["회사 생활", "일본 여행"]
    c4 = tctx.update(c3, tctx.Analysis(current_topic="일본 여행"), ts)
    assert c4.topic_transition == "return"


def test_expressed_interests_keep_their_speaker():
    a = tctx.Analysis(expressed=[tctx.ExpressedInterest(name="러닝", speaker="B")])
    c = tctx.update(None, a, turns(*TRIP))
    assert c.expressed_interests[0].speaker == "B"


# ---------- retrieval ----------


def keys(*pairs):
    return retrieval._turn_keys(turns(*pairs))


def test_exact_semantic_bridge_and_no_link():
    m = user_model()
    run = m.interests[0]
    assert retrieval.link_interest(run, keys(("A", "요즘 달리기 해요")), None).connection_type == "exact"  # synonym
    assert retrieval.link_interest(run, keys(("A", "마라톤 나가 봤어요?")), None).connection_type == "semantic"
    photo = m.interests[1]
    link = retrieval.link_interest(photo, keys(*TRIP), None)
    assert link.connection_type == "thematic_bridge" and link.bridge == "여행지에서 사진 찍기"
    assert retrieval.link_interest(photo, keys(("A", "점심 뭐 드셨어요?")), None) is None
    assert retrieval.link_interest(m.interests[2], keys(*TRIP), None) is None  # no forced personalization


def test_false_friend_is_not_a_match():
    assert retrieval.link_interest(user_model().interests[0], keys(("A", "머신러닝 공부해요")), None) is None


def test_shared_entity_from_context():
    ctx = tctx.ConversationContext(mentioned_entities=[tctx.Entity(text="야경", kind="other")])
    link = retrieval.link_interest(user_model().interests[1], keys(("B", "어제 야경 보러 갔어요")), ctx)
    assert link.connection_type == "shared_entity" and link.mentioned_by == ["B"]


def test_low_confidence_old_interest_is_not_eligible_and_disabled_is_skipped():
    m = user_model()
    links, considered = retrieval.retrieve(m, turns(("A", "우쿨렐레 쳐 보셨어요?"), ("B", "아니요")), None)
    assert links == [] and considered[0].excluded_reason == "low_confidence"
    m.interests[0].status = "disabled"
    links, considered = retrieval.retrieve(m, turns(("A", "러닝 하세요?"), ("B", "네")), None)
    assert all(link.name != "러닝" for link in considered)


def test_youtube_only_picks_diverse_confident_interests():
    links = retrieval.youtube_only_interests(user_model())
    names = [link.name for link in links]
    assert "우쿨렐레" not in names and names[0] in ("러닝", "사진") and "케이팝" in names


# ---------- filtering / ranking ----------


def run_rank(cands, links, condition="context_youtube", history=(), model=None):
    model = model or user_model()
    cs = [rank.Candidate(topic=t, type=ty, interest_id=iid, context_turns=[3]) for t, ty, iid in cands]
    return rank.rank(cs, links=links, model=model, evidence=EVIDENCE, ctx=tctx.ConversationContext(current_topic="일본 여행"),
                     history=list(history), n_turns=3, condition=condition)


def links_for(*names):
    m = user_model()
    return [retrieval.InterestLink(interest_id=i.interest_id, name=i.canonical_name, connection_type="thematic_bridge", strength=0.6,
                                   confidence=i.confidence, eligible=True, bridge="b") for i in m.interests if i.canonical_name in names]


def test_hard_filters_disclosure_experience_unsupported_sensitive():
    picked, all_ = run_rank([
        ("유튜브 러닝 영상", "bridging", "i_00000001"),     # disclosure word
        ("러닝화 리뷰", "bridging", "i_00000001"),           # evidence title
        ("포토스쿨 수업", "transition", "i_00000002"),       # channel name
        ("내 러닝 기록", "bridging", "i_00000001"),          # experience assumption
        ("아이돌 이야기", "transition", "i_00000003"),       # interest not offered by retrieval
        ("여행 중 종교 체험", "transition", ""),             # sensitive
        ("여행지 아침 러닝", "bridging", "i_00000001"),      # fine
    ], links_for("러닝", "사진"))
    reasons = {c.topic: c.rejected for c in all_}
    assert reasons["유튜브 러닝 영상"] == "disclosure" and reasons["러닝화 리뷰"] == "disclosure" and reasons["포토스쿨 수업"] == "disclosure"
    assert reasons["내 러닝 기록"] == "experience" and reasons["여행 중 종교 체험"] == "sensitive"
    # an interest the model was not given: link dropped, topic kept as a conversation topic
    idol = next(c for c in all_ if c.topic == "아이돌 이야기")
    assert idol.rejected in (None, "lower_rank") and idol.link is None and idol.link_stripped
    assert "여행지 아침 러닝" in [c.topic for c in picked] and all(c.link is None or c.link.interest_id == "i_00000001" for c in picked)


def test_bare_interest_name_is_not_a_topic():
    _, all_ = run_rank([("사진", "transition", "i_00000002")], links_for("사진"))
    assert all_[0].rejected == "bare_interest"


def test_sensitive_interest_is_never_offered():
    m = user_model()
    m.interests.append(interest("i_00000009", "정치 토론", ["learning"], ["p1", "p2", "p3"], ["토론"]))
    links, considered = retrieval.retrieve(m, turns(("A", "토론 프로그램 보세요?"), ("B", "가끔요")), None)
    assert all(link.name != "정치 토론" for link in considered)
    assert all(link.name != "정치 토론" for link in retrieval.youtube_only_interests(m, limit=10))


def test_topic_shift_drops_links_from_the_previous_topic():
    shifted = turns(*TRIP, ("A", "아 근데 내일 회사 발표 준비는 다 하셨어요?"))
    assert retrieval.topic_shifted(shifted)
    links, considered = retrieval.retrieve(user_model(), shifted, None)
    assert links == [] and {link.excluded_reason for link in considered} == {"topic_shifted"}
    assert not retrieval.topic_shifted(turns(*TRIP, ("A", "오사카에서 뭐 하실 거예요?")))
    # a continuation without shared words is not a shift (evaluation run 2: S11 lost its links this way)
    marathon = turns(("B", "마라톤 나가 보신 적 있어요?"), ("A", "아직요. 관심은 있어요."), ("B", "저는 작년에 하프 뛰었어요."))
    assert not retrieval.topic_shifted(marathon)
    assert retrieval.retrieve(user_model(), marathon, None)[0]


def test_youtube_only_is_not_capped_at_two_personal_topics():
    picked, _ = run_rank([("주말 러닝 코스", "transition", "i_00000001"), ("요즘 찍고 싶은 풍경", "transition", "i_00000002"),
                          ("좋아하는 아이돌 무대", "transition", "i_00000003")],
                         retrieval.youtube_only_interests(user_model()), condition="youtube_only")
    assert len(picked) == 3


def test_confirmed_participation_allows_first_person_topic():
    m = user_model()
    m.interests[0].engagement_type = "confirmed_participation"
    picked, _ = run_rank([("내 러닝 루틴", "bridging", "i_00000001")], links_for("러닝"), model=m)
    assert [c.topic for c in picked] == ["내 러닝 루틴"]


def test_personalized_does_not_always_win_and_is_limited_to_two():
    picked, all_ = run_rank([
        ("여행지 아침 러닝", "bridging", "i_00000001"), ("여행지 야경 사진", "bridging", "i_00000002"),
        ("여행 사진 명소", "bridging", "i_00000002"), ("가장 기대되는 일정", "deepening", ""),
    ], links_for("러닝", "사진"))
    assert len(picked) == 3 and sum(1 for c in picked if c.link) == 2  # 러닝 + 사진, never two of one interest
    assert len({c.link.interest_id for c in picked if c.link}) == 2
    assert any(c.link is None for c in picked)  # a context-only topic made the cut
    assert next(c for c in all_ if c.topic == "가장 기대되는 일정").factors["support"] == 0.0


def test_one_interest_never_fills_a_round():
    picked, all_ = run_rank([("여행지 야경 사진", "bridging", "i_00000002"), ("여행 사진 명소", "bridging", "i_00000002"),
                             ("현지 음식 탐방", "transition", "")], links_for("사진"))
    assert sum(1 for c in picked if c.link) == 1 and "현지 음식 탐방" in [c.topic for c in picked]
    assert next(c for c in all_ if c.topic in ("여행지 야경 사진", "여행 사진 명소") and c.rejected).rejected == "same_interest"


def test_context_only_strips_interest_links():
    picked, _ = run_rank([("여행지 아침 러닝", "bridging", "i_00000001")], [], condition="context_only")
    assert picked[0].link is None and picked[0].interest_id == ""


def test_explanation_uses_counts_not_titles():
    picked, _ = run_rank([("여행지 아침 러닝", "bridging", "i_00000001")], links_for("러닝"))
    text = rank.explanation(picked[0], tctx.ConversationContext(current_topic="일본 여행"), user_model())
    assert "러닝" in text and "근거 3개" in text and "채널 3곳" in text and "훈련법" not in text


# ---------- conditions through the service ----------


CANDS = [("여행지 아침 러닝", "bridging", [1, 3]), ("가장 기대되는 일정", "deepening", [3])]


def personal_output(iid="i_00000001"):
    o = output(current="일본 여행", candidates=CANDS, expressed=())
    o["candidates"][0]["interest_id"] = iid
    return o


def service_with(model, *responses, condition="context_youtube"):
    fake = FakeOllama(*responses)
    s = make_settings()
    svc = ConversationService(SessionStore(5, 60), s, make_recommender(fake), FakeSource(model))
    session = svc.create_session()
    session.condition = condition
    return svc, session, fake


def add(svc, session, pairs):
    for sp, text in pairs:
        asyncio.run(svc.add_turn(session.id, sp, text))


def test_context_youtube_uses_only_connected_interests():
    svc, session, fake = service_with(user_model(), personal_output())
    add(svc, session, TRIP)
    user = fake.requests[-1]["messages"][1]["content"]
    block = user.split("<user_interests>")[1]
    assert '"러닝"' in block and '"사진"' in block and "케이팝" not in block and "우쿨렐레" not in block
    assert "훈련법" not in user  # no evidence titles in the prompt
    sug = {s.topic: s for s in session.suggestions}
    assert sug["여행지 아침 러닝"].source == "youtube" and sug["여행지 아침 러닝"].related_interest_ids == ["i_00000001"]
    assert sug["가장 기대되는 일정"].source == "context"
    assert session.recommendation.personalization == "used"


def test_no_association_gives_context_only_prompt():
    svc, session, fake = service_with(user_model(), output(current="점심", candidates=[("회사 근처 맛집", "transition", [2])]))
    add(svc, session, [("A", "점심 뭐 드셨어요?"), ("B", "김치찌개요.")])
    assert "<user_interests>" not in fake.requests[-1]["messages"][1]["content"]
    assert session.recommendation.personalization == "no_relevant_interest"


def test_insufficient_or_missing_user_data_falls_back():
    weak = user_model(interests=[interest("i_00000004", "우쿨렐레", ["hobbies_activities"], ["o1"])])
    svc, session, fake = service_with(weak, output(candidates=CANDS))
    add(svc, session, TRIP)
    assert session.recommendation.personalization == "insufficient_data" and "<user_interests>" not in fake.requests[-1]["messages"][1]["content"]
    svc, session, _ = service_with(None, output(candidates=CANDS))
    add(svc, session, TRIP)
    assert session.recommendation.personalization == "no_profile" and session.suggestions


def test_youtube_only_sends_no_conversation_text():
    o = {"should_suggest": True, "candidates": [{"topic": "좋아하는 러닝 코스", "type": "transition", "interest_id": "i_00000001", "context_turns": [], "reason": "r"},
                                                {"topic": "요즘 듣는 음악", "type": "transition", "interest_id": "", "context_turns": [], "reason": "r"}]}
    svc, session, fake = service_with(user_model(), o, condition="youtube_only")
    add(svc, session, TRIP)
    msgs = fake.requests[-1]["messages"]
    assert all("오사카" not in m["content"] for m in msgs) and "<conversation_data>" not in msgs[1]["content"]
    assert [s.topic for s in session.suggestions] == ["좋아하는 러닝 코스"]  # unlinked topic rejected in this condition


def test_partner_mentions_never_change_the_user_model():
    model = user_model()
    before = model.model_dump_json()
    svc, session, _ = service_with(model, output(candidates=CANDS, expressed=(("요가", "B"),)))
    add(svc, session, [("B", "저는 요가를 정말 좋아해요."), ("A", "요가 좋죠. 언제부터 하셨어요?")])
    assert model.model_dump_json() == before
    assert session.context.expressed_interests[0].speaker == "B"


def test_compare_runs_three_conditions_with_same_options():
    svc, session, fake = service_with(user_model(), personal_output())
    add(svc, session, TRIP)
    n = len(fake.requests)
    out = asyncio.run(svc.compare(session.id))
    assert set(out) == {"context_only", "youtube_only", "context_youtube"}
    reqs = fake.requests[n:]
    assert len(reqs) == 3 and len({json.dumps(r["options"], sort_keys=True) for r in reqs}) == 1
    assert len({r["model"] for r in reqs}) == 1
    assert session.condition == "context_youtube"  # unchanged


def test_condition_api_and_debug_traces():
    m = user_model()
    fake = FakeOllama(personal_output())
    s = make_settings(debug=True)
    svc = ConversationService(SessionStore(5, 60), s, make_recommender(fake), FakeSource(m))
    client = make_client(s, service=svc)
    sid = client.post("/api/sessions").json()["session_id"]
    r = client.post(f"/api/sessions/{sid}/condition", json={"condition": "context_youtube", "profile_speaker": "B"})
    assert r.status_code == 200 and r.json()["condition"] == "context_youtube" and r.json()["profile_speaker"] == "B"
    for sp, text in TRIP:
        body = client.post(f"/api/sessions/{sid}/turns", json={"speaker": sp, "text": text}).json()
    tr = next(t for t in body["traces"] if t.get("final"))
    assert tr["prompt_version"] == "rec-v2" and tr["links"] and tr["ranking"] and tr["final"] and "generation" in tr["stages_ms"]
    assert body["profile_name"] == "사람 A"
    assert client.post(f"/api/sessions/{sid}/condition", json={"condition": "nope"}).status_code == 422
    assert client.post(f"/api/sessions/{sid}/mode", json={"mode": "conversation"}).json()["condition"] == "context_only"


# ---------- trigger ----------


def test_trigger_policy():
    ts = turns(("A", "요즘 뭐 하고 지내세요?"), ("B", "러닝 시작했어요."))
    assert trigger.decide(ts[:1], 0, None, None).reason == "too_short"
    assert trigger.decide(ts, 0, None, None).reason == "first"
    more = ts + turns(("A", "응 그렇구나"))
    assert trigger.decide(more, 2, None, None).reason == "no_new_content"
    assert trigger.decide(ts + turns(("A", "어디서 뛰세요?")), 2, None, None).reason == "question"
    assert trigger.decide(ts + turns(("A", "강변 코스 추천받았어요 진짜 예쁘더라고요")), 2, None, None).reason == "new_content"
    assert trigger.decide(more, 2, ("i_1",), ()).reason == "new_interest_link"
    gap = ts + turns(("A", "응"), ("B", "네"), ("A", "그렇구나"), ("B", "맞아요"))
    assert trigger.decide(gap, 2, None, None).reason == "max_gap"
    assert trigger.decide(more, 2, None, None, policy="every_turn").run
    assert trigger.decide(more, 2, None, None, forced=True).reason == "forced"
