"""2026-11-30: a pair with nothing in common, cards that lag behind the talk, topics that are just a private interest's
name, and the two-person study answers (card feedback, study summary). LLM mocked (FakeOllama)."""

import asyncio
import json

from app.access import mobile_decision
from app.chat.devices import Principal
from app.chat.participants import Participant, PairSource, pair_state
from app.chat.service import ConversationService
from app.chat.session_store import SessionStore
from app.topics import rank as trank
from app.topics import rationale as twhy
from app.topics import semantic
from app.topics.retrieval import InterestLink
from app.usermodel.schemas import UserModel
from tests.conftest import make_settings
from tests.test_recommendation import FakeOllama, make_recommender
from tests.test_semantic import FakeEmbedder
from tests.test_shared import app_with
from tests.test_topics import NOW, TRIP, FakeSource, interest, turns

RUN = interest("i_00000001", "러닝", ["hobbies_activities"], ["r1", "r2", "r3"], ["마라톤", "러닝화"], "activity_interest")
PHOTO = interest("i_00000002", "사진", ["hobbies_activities"], ["p1", "p2", "p3"], ["카메라", "야경"])
KPOP = interest("i_00000003", "케이팝", ["cultural", "entertainment_media"], ["k1", "k2"], ["아이돌"])


def model(*interests) -> UserModel:
    return UserModel(created_at=NOW, updated_at=NOW, sources=[], build={}, interests=list(interests))


def llm(candidates, common=()):
    return {"analysis": {"current_topic": "일본 여행", "recent_topics": [], "entities": [], "expressed_interests": [],
                         "direction": "여행 이야기", "open_threads": [], "common_ground": list(common), "opportunities": []},
            "should_suggest": True,
            "candidates": [{"topic": t, "type": ty, "interest_id": iid, "context_turns": ts} for t, ty, ts, iid in candidates]}


def pair_service(a: UserModel | None, b: UserModel | None, *responses):
    fake = FakeOllama(*responses)
    svc = ConversationService(SessionStore(5, 60), make_settings(), make_recommender(fake))
    session = svc.create_session()
    for s, m in (("A", a), ("B", b)):
        session.participants[s] = Participant(speaker=s, kind="imported", ref=f"slot_{s}", label=f"사람 {s}",
                                              source=FakeSource(m) if m is not None else None)
    session.condition = "context_youtube"
    return svc, session, fake


def run(svc, session, pairs):
    for sp, text in pairs:
        asyncio.run(svc.add_turn(session.id, sp, text))


# ---------- pair state ----------


def test_pair_state_tells_shared_none_and_missing_profiles():
    def state(a, b):
        src = PairSource({s: Participant(speaker=s, kind="imported", ref=s, label=s, source=FakeSource(m) if m else None)
                          for s, m in (("A", a), ("B", b))})
        return src.state()

    assert state(model(RUN, PHOTO), model(RUN)) == "shared"          # the same interest
    assert state(model(RUN, PHOTO), model(KPOP)) == "none"           # nothing in common (not even a top category)
    assert state(model(RUN), None) == "one_profile"
    assert state(None, None) == "no_profiles"
    assert pair_state({}, []) == "no_profiles"
    # a same top category alone is not common ground
    assert pair_state({"A": model(RUN), "B": model(PHOTO)}, [{"kind": "category"}]) == "none"


def test_no_common_ground_adds_rules_and_is_reported():
    svc, session, fake = pair_service(model(RUN, PHOTO), model(KPOP),
                                      llm([("여행지 아침 러닝", "bridging", [1, 3], "A:i_00000001"), ("가장 기대되는 일정", "deepening", [3], "")]))
    run(svc, session, TRIP)
    system = fake.requests[-1]["messages"][0]["content"]
    assert "두 사람의 관심사 사용 규칙" in system and "공통점이 없을 때" in system
    assert session.recommendation.pair_state == "none"
    assert session.traces[-1]["pair_state"] == "none"


def test_shared_pair_prompt_is_unchanged():
    svc, session, fake = pair_service(model(RUN, PHOTO), model(RUN),
                                      llm([("여행지 아침 러닝", "bridging", [1, 3], "A:i_00000001")]))
    run(svc, session, TRIP)
    system = fake.requests[-1]["messages"][0]["content"]
    assert "두 사람의 관심사 사용 규칙" in system and "공통점이 없을 때" not in system
    assert session.recommendation.pair_state == "shared"


def test_no_common_ground_note_reaches_the_reason_prompt_only_then():
    class Ctx:
        def __init__(self, state):
            self.turns, self.user_model, self.links, self.evidence, self.pair_state = turns(*TRIP), None, [], [], state

    class Card:
        topic, type, context_turns, related_interest_ids = "가장 기대되는 일정", "deepening", [3], []

    none, _ = twhy.build(Ctx("none"), [Card()])
    shared, _ = twhy.build(Ctx("shared"), [Card()])
    assert "<pair>" in none[1]["content"] and "<pair>" not in shared[1]["content"]


# ---------- ranking: owner balance, names, flow fit ----------


def link(iid, name, turns_, owner="A"):
    return InterestLink(interest_id=iid, name=name, connection_type="exact", strength=1.0, confidence=0.9, eligible=True,
                        matched_terms=[name], matched_turns=turns_, owner=owner)


def merged(*pairs) -> UserModel:
    return model(*[i.model_copy(update={"interest_id": f"{o}:{i.interest_id}"}) for o, i in pairs])


def rank(cands, links, m, n_turns=6, said="", fit=None, state=None):
    return trank.rank(cands, links=links, model=m, evidence=[], ctx=None, history=[], n_turns=n_turns,
                      condition="context_youtube", said=said, topic_fit=fit, pair_state=state)


def test_nothing_in_common_one_persons_interests_do_not_take_both_interest_cards():
    m = merged(("A", RUN), ("A", PHOTO))
    links = [link("A:i_00000001", "러닝", [5]), link("A:i_00000002", "사진", [6])]

    def cands():
        return [trank.Candidate("여행지 아침 러닝", "bridging", "A:i_00000001", [5, 6]),
                trank.Candidate("여행 사진 명소", "deepening", "A:i_00000002", [6]),
                trank.Candidate("가장 기대되는 일정", "deepening", "", [6])]

    picked, considered = rank(cands(), links, m, state="none")
    assert len([c for c in picked if c.link]) == 1 and any(not c.link for c in picked)
    assert [c.rejected for c in considered if c.link and c not in picked] == ["owner_limit"]
    picked, _ = rank(cands(), links, m, state="shared")
    assert len([c for c in picked if c.link]) == 2


def test_topic_that_is_just_a_private_interest_name_is_not_shown():
    m = merged(("A", KPOP))
    links = [link("A:i_00000003", "케이팝", [6])]

    def verdict(topic, said="", m=m):
        _, considered = rank([trank.Candidate(topic, "deepening", "", [6])], links, m, said=said)
        return considered[0].rejected

    assert verdict("케이팝 이야기") == "names_interest"
    assert verdict("좋아하는 케이팝") == "names_interest"
    assert verdict("케이팝 안무 연습") is None             # words of its own: builds on the interest
    assert verdict("케이팝 이야기", said=trank.said_text(turns(("B", "요즘 케이팝 들어요")))) is None  # someone said it
    shareable = model(KPOP.model_copy(update={"interest_id": "A:i_00000003", "visibility": "shareable"}))
    assert verdict("케이팝 이야기", m=shareable) is None   # the person allowed the phone to name it
    assert trank._rest_words("More about K-pop", "K-pop") == [] and trank._rest_words("여행지 아침 러닝", "러닝") == ["여행지", "아침"]


def test_old_interest_link_far_from_the_last_turns_is_off_flow():
    m = merged(("A", RUN))

    def verdict(matched, fit, n_turns=10, topic="러닝 코스 추천", type_="deepening", iid="A:i_00000001", cited=(9,)):
        _, considered = rank([trank.Candidate(topic, type_, iid, list(cited))], [link("A:i_00000001", "러닝", matched)], m,
                             n_turns=n_turns, said="러닝", fit=fit)
        return considered[0].rejected, considered[0].factors.get("fit")

    assert verdict([3], {"러닝 코스 추천": 0.1}) == ("off_flow", 0.3)   # matched 7 turns back, unrelated to the last turns
    assert verdict([3], {"러닝 코스 추천": 0.5}) == (None, 1.0)         # old link, but the talk is still close to it
    assert verdict([8], {"러닝 코스 추천": 0.1}) == (None, 1.0)         # fresh link
    assert verdict([3], None) == (None, 0.6)                          # no embedding model: kept
    # a conversation card: the turns it cites count; a conversation 'transition' is a new topic by design
    assert verdict([], {"옛 이야기": 0.1}, topic="옛 이야기", iid="", cited=(2,))[0] == "off_flow"
    assert verdict([], {"새 이야기": 0.1}, topic="새 이야기", iid="", cited=(2,), type_="transition")[0] is None


def test_topic_fit_uses_the_embedding_model_when_loaded():
    semantic.set_embedder(FakeEmbedder())
    try:
        ts = turns(("A", "Do you listen to the radio?"), ("B", "Yes, mostly music radio."))
        fit = trank.topic_fit([trank.Candidate("Radio and music", "deepening"), trank.Candidate("마라톤 기록", "deepening")], ts)
        assert fit["Radio and music"] > fit["마라톤 기록"]
    finally:
        semantic.set_embedder(None)
    assert trank.topic_fit([trank.Candidate("x", "deepening")], ts) is None


# ---------- two-person study: card feedback and summary ----------


def test_card_feedback_and_study_summary(tmp_path):
    fake = FakeOllama(llm([("가장 기대되는 일정", "deepening", [3], ""), ("오사카 맛집", "transition", [3], "")]))
    client, _ = app_with(fake, tmp_path)
    sid = client.post("/api/shared").json()["session_id"]
    for sp, text in TRIP:
        body = client.post(f"/api/shared/{sid}/turns", json={"speaker": sp, "text": text}).json()
    cards = body["suggestions"]
    assert cards and all(c["condition"] == "context_youtube" for c in cards)
    first, second = cards[0]["id"], cards[1]["id"]
    r = client.post(f"/api/shared/{sid}/suggestions/{first}/feedback?viewer=phone", json={"value": "talked"})
    assert r.status_code == 200 and r.json()["suggestions"][0]["feedback"] == "talked"
    client.post(f"/api/shared/{sid}/suggestions/{second}/feedback", json={"value": "skip"})
    assert client.post(f"/api/shared/{sid}/suggestions/0123456789/feedback", json={"value": "talked"}).status_code == 404
    assert client.post(f"/api/shared/{sid}/suggestions/{first}/feedback", json={"value": "great"}).status_code == 422
    study = client.get(f"/api/shared/{sid}/study").json()
    row = study["by_condition"]["context_youtube"]
    assert row["talked"] == 1 and row["skip"] == 1 and row["talked_rate"] == 0.5 and row["talked_conversation"] == 1
    assert study["feedback_events"] == 2 and study["turns"] == 3
    assert "일정" not in str(study)  # counts only: no topics, no transcript
    # cleared answers are recorded as such
    client.post(f"/api/shared/{sid}/suggestions/{first}/feedback", json={"value": None})
    assert client.get(f"/api/shared/{sid}/study").json()["by_condition"]["context_youtube"]["talked"] == 0


def test_phone_may_answer_only_for_its_own_session_and_cannot_read_the_study():
    phone = Principal(role="mobile", session_id="sess_00000001")
    assert mobile_decision(phone, "POST", "/api/shared/sess_00000001/suggestions/0123456789/feedback") == "allow"
    assert mobile_decision(phone, "POST", "/api/shared/sess_00000002/suggestions/0123456789/feedback") == "other_session"
    assert mobile_decision(phone, "GET", "/api/shared/sess_00000001/study") == "forbidden"


def test_bridge_label_from_the_partners_private_interest_is_not_offered():
    # a bridge label ("여행지 러닝") is built from the partner's interest, and a topic reaches the phone as written:
    # the prompt carries it only when that interest is shareable; the kind of link is offered either way
    travel = interest("i_00000009", "여행", ["lifestyle"], ["t1", "t2", "t3"], ["항공권", "숙소"])

    def partner(visibility):
        b = model(travel.model_copy(update={"visibility": visibility}))
        svc, session, fake = pair_service(model(RUN), b, llm([("가장 기대되는 일정", "deepening", [3], "")]))
        run(svc, session, TRIP)
        user = next(r for r in fake.requests if "<user_interests>" in r["messages"][1]["content"])["messages"][1]["content"]
        block = user[user.index("<user_interests>"): user.index("</user_interests>")]
        item = next(json.loads(x) for x in block.splitlines() if x.startswith("{") and '"A:i_00000001"' in x)
        return item.get("partner")

    assert partner("private") == {"kind": "bridge"}
    assert partner("shareable") == {"kind": "bridge", "bridge": "여행지에서 달리기"}
