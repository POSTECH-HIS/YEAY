"""Why a suggestion was made (topics/rationale.py, 2026-11-20): a second model call writes a grounded reason per card
after the cards are shown; the model refers to turns / interests / records by tokens only; the server checks them,
turns copied names back into tokens and fills them in per viewer (the phone never names a private interest)."""
import json
from types import SimpleNamespace

from app.chat.schemas import Suggestion, Turn
from app.chat.session_store import utcnow
from app.topics import rationale as twhy
from app.usermodel.schemas import Evidence, Interest
from tests.test_recommendation import GOOD, RUNNING, FakeOllama, api_with, post_turns


def _turns(lines):
    return [Turn(speaker=s, text=t, timestamp=utcnow(), source="text") for s, t in lines]


def _ctx(partner_visibility="shareable"):
    now = utcnow()
    run2 = Interest(interest_id="B:run2", canonical_name="러닝", categories=["hobbies_activities"], evidence_ids=[],
                    confidence=0.8, inferred_at=now, updated_at=now, visibility=partner_visibility)
    run = Interest(interest_id="A:run", canonical_name="러닝 크루", categories=["hobbies_activities"], evidence_ids=["A:e1", "A:e2"],
                   confidence=0.8, inferred_at=now, updated_at=now)
    link = SimpleNamespace(interest_id="A:run", name="러닝 크루", matched_terms=["러닝"], connection_type="direct")
    ev = [Evidence(evidence_id="A:e1", source_type="watch_history", title="새벽 10km", channel_title="달리는채널", active_days=12),
          Evidence(evidence_id="A:e2", source_type="watch_history", title="러닝화 리뷰", channel_title="신발연구소", active_days=4)]
    return SimpleNamespace(
        turns=_turns(RUNNING), user_model=SimpleNamespace(interests=[run, run2]), links=[link], evidence=ev,
        pair_connections=[{"kind": "same", "a": "A:run", "b": "B:run2", "a_name": "러닝 크루", "b_name": "러닝"}], trace_id="t")


def test_the_prompt_offers_tokens_for_turns_interests_and_youtube_evidence():
    s = Suggestion(topic="여행지 러닝", type="bridging", id="s1", context_turns=[2, 4], related_interest_ids=["A:run"])
    messages, refs = twhy.build(_ctx(), [s])
    user = messages[1]["content"]
    assert "{T2}" in user and "{T4}" in user and "{A:run}" in user and "{E1}" in user and "{E2}" in user
    assert "12일 시청" in user and "상대(B)에게도 같은 관심사" in user  # evidence and the partner link reach the model
    assert refs["E1"]["label"] == "달리는채널" and refs["A:run"]["participant"] == "A" and refs["T2"]["n"] == 2
    assert "토큰" in messages[0]["content"]


def test_a_link_to_the_partners_private_interest_is_not_mentioned_to_the_reason_model():
    # the reason is written once and shown on the phone too: "B에게도 같은 관심사" would reveal B's private interest
    s = Suggestion(topic="여행지 러닝", type="bridging", id="s1", context_turns=[2, 4], related_interest_ids=["A:run"])
    user = twhy.build(_ctx(partner_visibility="private"), [s])[0][1]["content"]
    assert "{A:run}" in user and "상대(B)" not in user and "같은 관심사" not in user


def test_copied_names_become_tokens_and_invented_tokens_are_dropped():
    s = Suggestion(topic="여행지 러닝", type="bridging", id="s1", context_turns=[2], related_interest_ids=["A:run"])
    _, refs = twhy.build(_ctx(), [s])
    raw = twhy.LLMReasons(reasons=[twhy.LLMReason(card=1, conversation="{T2}에서 B가 러닝을 말했어요. {T99}에서 A가 일정을 물어봐요.",
                                                  interests="러닝 크루를 좋아하는 A가 달리는채널을 12일 봤어요 {E1} {B:ghost}",
                                                  why_now="지금 여행 이야기와 이어져요.")])
    out = twhy.parse(raw, [s], refs)["s1"]
    assert "{T99}" not in out["conversation"] and "{T2}" in out["conversation"]
    # the sentence about a turn that was never offered (here: one that has not happened) is dropped, not reworded
    assert out["conversation"] == "{T2}에서 B가 러닝을 말했어요." and "다음 발화" not in json.dumps(out, ensure_ascii=False)
    assert "러닝 크루" not in out["interests"] and "{A:run}" in out["interests"]
    assert "달리는채널" not in out["interests"] and out["interests"].count("{E1}") == 2 and "{B:ghost}" not in out["interests"]
    assert set(out["refs"]) == {"T2", "A:run", "E1"}  # only what is used is stored


def test_rendering_names_on_the_dashboard_and_hides_private_ones_on_the_phone():
    s = Suggestion(topic="여행지 러닝", type="bridging", id="s1", context_turns=[2], related_interest_ids=["A:run"])
    _, refs = twhy.build(_ctx(), [s])
    raw = twhy.LLMReasons(reasons=[twhy.LLMReason(card=1, conversation="{T2}", interests="{A:run} · {E1}", why_now="지금")])
    stored = twhy.parse(raw, [s], refs)["s1"]
    op = twhy.render(stored, lambda who, iid: False)
    phone = twhy.render(stored, lambda who, iid: True)
    assert "‘러닝 크루’" in op["interests"] and "‘달리는채널’(12일 봄)" in op["interests"]
    assert "러닝 크루" not in phone["interests"] and "달리는채널" not in phone["interests"]
    assert "A의 YouTube 관심사" in phone["interests"] and "A의 시청 기록" in phone["interests"]
    assert "B의 2번 발화" in op["conversation"] and "refs" not in op and "refs" not in phone
    assert twhy.render({"status": "pending"}, lambda *a: False) == {"status": "pending"}


def test_cards_come_first_and_their_reasons_follow_in_the_same_round():
    fake = FakeOllama(GOOD)
    client = api_with(fake)
    sid = client.post("/api/shared").json()["session_id"]
    body = post_turns(client, sid, RUNNING)
    cards = body["suggestions"]
    assert cards and fake.reason_requests  # the second call ran after the round
    for c in cards:
        r = c["rationale"]
        assert r["status"] == "ready" and r["why_now"] and "‘" in r["conversation"]  # {T1} rendered as a quoted turn
    stored = client.get(f"/api/shared/{sid}/history").json()["recommendations"]
    shown = [r for r in stored if r["status"] == "shown"]
    assert shown and all(r["suggestion"]["rationale"]["status"] == "ready" for r in shown)  # stored with the card (upsert)
    assert all("refs" not in r["suggestion"]["rationale"] for r in shown)  # rendered per viewer; the token table stays on the server


def test_a_failed_reason_call_keeps_the_cards():
    fake = FakeOllama(GOOD)
    fake.reasons = RuntimeError("model down")
    client = api_with(fake)
    sid = client.post("/api/shared").json()["session_id"]
    body = post_turns(client, sid, RUNNING)
    assert body["suggestions"] and all(c["rationale"]["status"] == "failed" for c in body["suggestions"])


def test_copied_turn_text_is_removed_and_a_word_people_said_is_kept():
    s = Suggestion(topic="여행지 러닝", type="bridging", id="s1", context_turns=[2], related_interest_ids=["A:run"])
    ctx = _ctx()
    ctx.links[0].name = "러닝"  # an interest name the conversation itself contains
    _, refs = twhy.build(ctx, [s])
    refs["A:run"]["name"] = "러닝"
    said = refs["T2"]["text"]
    raw = twhy.LLMReasons(reasons=[twhy.LLMReason(card=1, conversation=f"{{T2}} B: {said} 그래서 이어져요.",
                                                  interests="{A:run} · · {E1}", why_now="지금")])
    out = twhy.parse(raw, [s], refs)["s1"]
    assert said not in out["conversation"] and out["conversation"].startswith("{T2}")
    assert " · · " not in out["interests"]
    if "러닝" in said:
        assert "러닝" in twhy._scrub("A는 러닝을 좋아해요", refs)  # said by someone: not private, not replaced


ENGLISH_TALK = [("A", "Have you seen the new Pokemon episodes?"), ("B", "Not yet, I mostly stream music these days."),
                ("A", "Same, I listen to a lot of K-pop on Spotify."), ("B", "Nice, which groups do you like?")]


def test_an_english_talk_asks_for_english_and_a_korean_talk_is_unchanged():
    from app.topics import recommender as trec
    en = SimpleNamespace(**{**vars(_ctx()), "turns": _turns(ENGLISH_TALK)})
    s = Suggestion(topic="K-pop groups", type="deepening", id="s1", context_turns=[3], related_interest_ids=["A:run"])
    assert twhy.ENGLISH_NOTE in twhy.build(en, [s])[0][1]["content"]
    assert twhy.ENGLISH_NOTE not in twhy.build(_ctx(), [s])[0][1]["content"]
    assert trec.ENGLISH_NOTE not in "".join(m["content"] for m in trec.build_messages(_rec_ctx(_turns(RUNNING)), 12))
    assert trec.ENGLISH_NOTE in trec.build_messages(_rec_ctx(_turns(ENGLISH_TALK)), 12)[1]["content"]


def _rec_ctx(turns):
    return SimpleNamespace(turns=turns, suggested_history=[], interest_memory=[], previous_context=None, links=[])


def test_english_reasons_are_rendered_in_english_and_hidden_records_once():
    en = SimpleNamespace(**{**vars(_ctx()), "turns": _turns(ENGLISH_TALK)})
    s = Suggestion(topic="K-pop groups", type="deepening", id="s1", context_turns=[3], related_interest_ids=["A:run"])
    _, refs = twhy.build(en, [s])
    raw = twhy.LLMReasons(reasons=[twhy.LLMReason(card=1, conversation="In {T3} A said they listen to K-pop.",
                                                  interests="A's {A:run}: A watched {E1}, {E2}, and {E1} on several days.", why_now="{B} may like it")])
    stored = twhy.parse(raw, [s], refs)["s1"]
    assert stored["lang"] == "en" and stored["why_now"] == "B may like it"
    op = twhy.render(stored, lambda who, iid: False)
    phone = twhy.render(stored, lambda who, iid: True)
    assert "A's turn 3 ‘Same, I listen to a lot of …’" in op["conversation"]
    assert "A's interest ‘러닝 크루’" in op["interests"] and "A's A's" not in op["interests"]
    assert "‘달리는채널’ (watched on 12 days)" in op["interests"]
    assert phone["interests"].count("A's watch history") == 1 and "러닝 크루" not in phone["interests"]
