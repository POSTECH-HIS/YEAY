"""Midterm feedback round (2026-12-14): a common-interest card gets a place, a lull never stays empty (fallback topic),
the card display style is chosen with the session, and every round's stages are visible on the demo screen."""

import asyncio

from app.chat.participants import Participant
from app.chat.service import ConversationService
from app.chat.session_store import SessionStore
from app.topics import fallback
from app.topics import rank as trank
from tests.conftest import make_settings
from tests.test_common_ground import KPOP, PHOTO, RUN, link, llm, merged, model, pair_service, run
from tests.test_recommendation import FakeOllama, make_recommender
from tests.test_session_flow import flow_app
from tests.test_topics import TRIP, FakeSource, turns

LULL = [*TRIP, ("A", "아 그렇구나.")]  # the last turn is only a backchannel: topics/flow "needs_help"


def shareable(i):
    return i.model_copy(update={"visibility": "shareable"})


# ---------- common-interest slot ----------


def ranked(cands, common):
    m = merged(("A", RUN), ("A", PHOTO))
    links = [link("A:i_00000001", "러닝", [5]), link("A:i_00000002", "사진", [6])]
    return trank.rank(cands, links=links, model=m, evidence=[], ctx=None, history=[], n_turns=6,
                      condition="context_youtube", common_ids=common)


def three():
    # the conversation cards score higher (more recent turns) than the interest card built on the shared interest
    return [trank.Candidate("가장 기대되는 일정", "deepening", "", [6]),
            trank.Candidate("숙소 고르는 법", "deepening", "", [6]),
            trank.Candidate("공항 가는 길", "deepening", "", [6]),
            trank.Candidate("여행지 아침 러닝", "bridging", "A:i_00000001", [1])]


def test_a_common_interest_card_that_lost_on_score_still_gets_a_place():
    picked, considered = ranked(three(), None)
    assert "여행지 아침 러닝" not in [c.topic for c in picked]  # without the slot: three conversation cards
    picked, considered = ranked(three(), {"A:i_00000001"})
    topics = [c.topic for c in picked]
    assert len(picked) == 3 and "여행지 아침 러닝" in topics
    run_card = next(c for c in picked if c.link)
    assert run_card.factors["common_slot"] == 1.0
    assert [c.rejected for c in considered if c not in picked] == ["common_slot"]


def test_the_slot_does_nothing_when_a_common_card_is_already_shown_or_none_passed_the_filters():
    picked, _ = ranked([trank.Candidate("여행지 아침 러닝", "bridging", "A:i_00000001", [6])], {"A:i_00000001"})
    assert [c.topic for c in picked] == ["여행지 아침 러닝"]
    # a filtered candidate (the bare interest name) is never brought back
    picked, considered = ranked([*three()[:3], trank.Candidate("러닝", "bridging", "A:i_00000001", [6])], {"A:i_00000001"})
    assert all(c.link is None for c in picked) and considered[-1].rejected == "bare_interest"


def test_common_rules_reach_the_prompt_only_when_a_common_interest_is_offered():
    svc, session, fake = pair_service(model(RUN, PHOTO), model(RUN),
                                      llm([("여행지 아침 러닝", "bridging", [1, 3], "A:i_00000001")]))
    run(svc, session, TRIP)
    assert "공통 관심사가 지금 대화와 연결됐을 때" in fake.requests[-1]["messages"][0]["content"]
    assert any(t.get("common_slot", {}).get("shown") for t in session.traces)
    svc, session, fake = pair_service(model(RUN, PHOTO), model(KPOP), llm([("가장 기대되는 일정", "deepening", [3], "")]))
    run(svc, session, TRIP)
    assert "공통 관심사가 지금 대화와 연결됐을 때" not in fake.requests[-1]["messages"][0]["content"]


# ---------- fallback topic ----------


def test_fallback_uses_a_shareable_interest_common_first_and_never_a_private_one():
    a, b = model(shareable(RUN), KPOP), model(shareable(PHOTO))
    card = fallback.pick({"A": a, "B": b}, [], [], turns(*LULL), personalized=True)
    assert card.topic == "러닝의 매력" and card.source == "fallback" and card.provenance["verified"]["interest"]["participant"] == "A"
    assert "B가 알아갈 수 있는" in card.explanation
    common = [{"kind": "same", "a": "A:i_00000001", "b": "B:i_00000002", "a_name": "러닝", "b_name": "사진"}]
    card = fallback.pick({"A": model(RUN), "B": b}, common, [], turns(*LULL), personalized=True)
    assert card.topic == "사진의 매력" and "함께 관심 있는" in card.explanation  # A's 러닝 is private: never named
    assert card.provenance["verified"]["interest"]["partner_link"]["kind"] == "same"
    # the same interest on both sides comes before one only bridged to the other person's
    a2, b2 = model(shareable(RUN), shareable(PHOTO)), model(shareable(KPOP))
    pcs = [{"kind": "bridge", "a": "A:i_00000002", "b": "B:i_00000003", "a_name": "사진", "b_name": "케이팝", "bridge": "x"},
           {"kind": "same", "a": "A:i_00000001", "b": "B:i_00000003", "a_name": "러닝", "b_name": "케이팝"}]
    picked = fallback.pick({"A": a2, "B": b2}, pcs, [], turns(*LULL), personalized=True)
    assert picked.topic == "러닝의 매력"
    bridged = fallback.pick({"A": a2, "B": b2}, pcs[:1], [], turns(*LULL), personalized=True)
    assert bridged.topic == "사진의 매력" and "B의 관심사와도 이어져요" in bridged.explanation
    assert bridged.provenance["verified"]["interest"]["partner_link"] is None
    # all private, or personalization off: a universal icebreaker; a recent one is not repeated
    card = fallback.pick({"A": model(RUN)}, [], [], turns(*LULL), personalized=True)
    assert card.topic == fallback.ICEBREAKERS_KO[0] and card.basis == "conversation"
    card = fallback.pick({"A": a}, [], ["러닝의 매력", fallback.ICEBREAKERS_KO[0]], turns(*LULL), personalized=False)
    assert card.topic == fallback.ICEBREAKERS_KO[1]


def lull_service(response):
    fake = FakeOllama(response)
    svc = ConversationService(SessionStore(5, 60), make_settings(), make_recommender(fake))
    session = svc.create_session()
    session.participants["A"] = Participant(speaker="A", kind="imported", ref="slot_A", label="사람 A",
                                            source=FakeSource(model(shareable(RUN))))
    session.condition = "context_youtube"
    return svc, session, fake


def test_a_lull_with_no_card_gets_one_fallback_card_without_another_model_call():
    nothing = llm([("러닝", "bridging", [1], "A:i_00000001")])  # filtered (bare interest name): no card
    svc, session, fake = lull_service(nothing)
    run(svc, session, LULL[:2])
    calls = len(fake.requests)
    run(svc, session, LULL[2:])
    assert [s.topic for s in session.suggestions] == ["러닝의 매력"]
    assert session.suggestions[0].rationale is None  # no reason call for it
    assert len(fake.requests) - calls <= 2  # only the rounds the trigger ran; the fallback itself calls nothing
    assert session.progress["fallback"] is True


def test_round_progress_tells_each_stage_and_its_time():
    svc, session, _ = lull_service(llm([("가장 기대되는 일정", "deepening", [3], "")]))
    run(svc, session, TRIP[:2])  # the first round runs at two turns
    p = session.progress
    assert p["stage"] == "done" and p["status"] == "ok" and p["cards"] == 1 and p["turn_count"] == 2
    assert isinstance(p["generation_ms"], int) and isinstance(p["explain_ms"], int) and p["started_at"] and p["turn_at"]
    asyncio.run(svc.add_turn(session.id, "A", "응"))  # held by the trigger policy
    assert session.progress["stage"] == "held" and session.progress["reason"] == "no_new_content"
    # a result the talk has moved past (condition switched while the model ran) never leaves "generating" behind
    real = svc.recommender.recommend

    async def switch_then_answer(ctx):
        session.condition = "context_only"
        return await real(ctx)
    svc.recommender.recommend = switch_then_answer
    asyncio.run(svc.refresh(session.id))
    assert session.progress["stage"] == "done" and session.progress["status"] == "dropped"


# ---------- display style ----------


def test_display_style_is_chosen_with_the_session_remembered_and_stored(tmp_path):
    client, _, service, _, _ = flow_app(tmp_path)
    first = client.post("/api/shared", json={"display": "notify"}).json()
    assert first["display"] == "notify"
    second = client.post("/api/shared").json()  # left out: the one chosen last
    assert second["display"] == "notify"
    assert [e["detail"] for e in service.store.db.events(second["session_id"]) if e["kind"] == "display"] == ["notify"]
    assert client.post("/api/shared", json={"display": "loud"}).status_code == 422
    reloaded = SessionStore(5, 600, db=service.store.db)._load(second["session_id"])  # the stored state keeps it
    assert reloaded.display == "notify"
