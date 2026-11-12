"""Personalized mode: relevant-interest selection, prompt content, basis validation, mode/compare API."""

import json
from datetime import datetime, timezone

import httpx

from app.conversation_service import ConversationService, RecommendationContext
from app.personalization import select_relevant_interests
from app.profile_schemas import Interest, Profile, ProfileSummary
from app.recommender import build_messages
from app.schemas import Turn
from app.session_store import SessionStore, utcnow
from tests.conftest import make_client, make_settings
from tests.test_recommendation import FakeOllama, make_recommender

NOW = datetime(2026, 9, 30, tzinfo=timezone.utc)


def interest(id_, name, keywords, category="", confidence=0.5, evidence=()):
    return Interest(id=id_, name=name, category=category, keywords=keywords, confidence=confidence, evidence=list(evidence))


PROFILE = Profile(
    created_at=NOW,
    updated_at=NOW,
    model="m",
    summary=ProfileSummary(watch_count=1, search_count=0, subscription_count=0, first_time=None, last_time=None, analyzed_items=1, llm_chunks=1, failed_chunks=0),
    top_channels=[],
    interests=[
        interest("aaaa0001", "러닝", ["달리기", "마라톤", "러닝화"], "운동", 0.8, ["초보 러닝 10km 훈련법"]),
        interest("aaaa0002", "제주 여행", ["여행", "제주", "숙소"], "여행", 0.6),
        interest("aaaa0003", "AI 영상 제작", ["AI", "딥러닝"], "기술", 0.5),
        interest("aaaa0004", "홈쿠킹", ["요리", "레시피"], "요리", 0.9),
    ],
)


def turns(*texts):
    return [Turn(speaker="AB"[i % 2], text=t, timestamp=utcnow()) for i, t in enumerate(texts)]


def names(hints):
    return [h.name for h in hints]


# ---------- selection ----------


def test_selects_only_interests_related_to_the_conversation():
    hints = select_relevant_interests(PROFILE, turns("요즘 러닝을 시작했어요", "여행 가서도 달리기 하고 싶어요"))
    assert names(hints) == ["러닝", "제주 여행"]
    assert hints[0].examples == ["초보 러닝 10km 훈련법"]


def test_unrelated_conversation_selects_nothing():
    assert select_relevant_interests(PROFILE, turns("오늘 날씨 좋네요", "네 산책하기 좋아요")) == []
    assert select_relevant_interests(None, turns("러닝")) == []


def test_category_alone_is_not_enough_and_ascii_needs_word_boundary():
    # "운동" is only the category of 러닝; "said" contains "ai" but is not the word AI
    assert select_relevant_interests(PROFILE, turns("운동 좋아하세요?", "He said hello")) == []
    assert names(select_relevant_interests(PROFILE, turns("AI 드라마 봤어요?", "네"))) == ["AI 영상 제작"]


def test_relevance_uses_recent_turns_only():
    old = ["러닝 얘기"] + ["오늘 날씨 좋네요"] * 6
    assert select_relevant_interests(PROFILE, turns(*old)) == []


# ---------- prompt ----------


def ctx(hints, mode="personalized"):
    return RecommendationContext(
        trace_id="t", turns=turns("러닝 시작했어요", "어디서 뛰세요?"), interest_memory=[], suggested_history=[],
        mode=mode, profile_speaker="B", interest_hints=hints,
    )


def test_prompt_contains_only_selected_interests():
    hints = select_relevant_interests(PROFILE, turns("러닝 시작했어요"))
    system, user = (m["content"] for m in build_messages(ctx(hints), 12))
    assert "<user_interests>" in user and "러닝" in user
    assert "홈쿠킹" not in user and "제주" not in user  # unrelated interests never reach the model
    assert "화자 B의 YouTube 활동" in system and "억지로 연결하지 마세요" in system


def test_no_personal_block_without_relevant_interests():
    system, user = (m["content"] for m in build_messages(ctx([]), 12))
    assert "<user_interests>" not in user and "개인 관심사 사용 규칙" not in system


# ---------- service / API ----------

PERSONAL = {
    "interests": ["러닝"],
    "current_topic": "러닝",
    "should_suggest": True,
    "suggestions": [
        {"topic": "마라톤 대회", "type": "deepening", "reason": "러닝 관심사", "interest_id": "aaaa0001"},
        {"topic": "요리 이야기", "type": "transition", "reason": "x", "interest_id": "aaaa0004"},  # not sent -> ignored
        {"topic": "러닝 코스", "type": "deepening", "reason": "대화", "interest_id": ""},
    ],
}


def personal_client(responses, profile=PROFILE, **settings):
    fake = FakeOllama(*responses)
    s = make_settings(**settings)
    service = ConversationService(SessionStore(5, 60), s, make_recommender(fake), lambda: profile)
    return make_client(s, service=service), fake


def add(client, sid, *texts):
    body = None
    for i, t in enumerate(texts):
        body = client.post(f"/api/sessions/{sid}/turns", json={"speaker": "AB"[i % 2], "text": t}).json()
    return body


def test_mode_switch_reruns_with_personal_context_and_validates_basis():
    client, fake = personal_client([PERSONAL])
    sid = client.post("/api/sessions").json()["session_id"]
    add(client, sid, "요즘 러닝 시작했어요", "어디서 뛰세요?")
    assert "<user_interests>" not in fake.requests[-1]["messages"][1]["content"]  # default: conversation-only

    body = client.post(f"/api/sessions/{sid}/mode", json={"mode": "personalized", "profile_speaker": "A"}).json()
    assert body["mode"] == "personalized"
    assert "<user_interests>" in fake.requests[-1]["messages"][1]["content"]
    assert "interest_id" in json.dumps(fake.requests[-1]["format"])
    by_topic = {s["topic"]: s for s in body["suggestions"]}
    assert by_topic["마라톤 대회"]["basis"] == "interest" and by_topic["마라톤 대회"]["interest"] == "러닝"
    assert by_topic["요리 이야기"]["basis"] == "conversation" and by_topic["요리 이야기"]["interest"] is None
    assert body["recommendation"]["personalization"] == "used"
    assert body["recommendation"]["used_interests"] == ["러닝"]
    # later turns keep the mode
    add(client, sid, "마라톤도 나가보고 싶어요")
    assert "<user_interests>" in fake.requests[-1]["messages"][1]["content"]


def test_personalized_without_profile_falls_back_to_conversation_only():
    client, fake = personal_client([PERSONAL], profile=None)
    sid = client.post("/api/sessions").json()["session_id"]
    client.post(f"/api/sessions/{sid}/mode", json={"mode": "personalized"})
    body = add(client, sid, "러닝 시작했어요", "좋네요")
    assert body["recommendation"]["personalization"] == "no_profile"
    assert "<user_interests>" not in fake.requests[-1]["messages"][1]["content"]
    assert all(s["basis"] == "conversation" for s in body["suggestions"])


def test_compare_runs_both_modes_without_changing_session():
    client, fake = personal_client([PERSONAL])
    sid = client.post("/api/sessions").json()["session_id"]
    before = add(client, sid, "요즘 러닝 시작했어요", "어디서 뛰세요?")
    n = len(fake.requests)
    r = client.post(f"/api/sessions/{sid}/compare")
    assert r.status_code == 200
    body = r.json()
    assert len(fake.requests) == n + 2
    assert "<user_interests>" not in fake.requests[n]["messages"][1]["content"]
    assert "<user_interests>" in fake.requests[n + 1]["messages"][1]["content"]
    assert body["conversation"]["recommendation"]["mode"] == "conversation"
    assert body["personalized"]["recommendation"]["mode"] == "personalized"
    assert any(s["basis"] == "interest" for s in body["personalized"]["suggestions"])
    assert client.get(f"/api/sessions/{sid}").json() == before


def test_debug_off_hides_personal_basis():
    client, _ = personal_client([PERSONAL], debug=False)
    sid = client.post("/api/sessions").json()["session_id"]
    add(client, sid, "요즘 러닝 시작했어요", "어디서 뛰세요?")
    body = client.post(f"/api/sessions/{sid}/mode", json={"mode": "personalized"}).json()
    assert all(s["interest"] is None and s["reason"] is None for s in body["suggestions"])
    assert body["recommendation"]["used_interests"] is None


def test_invalid_mode_rejected():
    client, _ = personal_client([PERSONAL])
    sid = client.post("/api/sessions").json()["session_id"]
    assert client.post(f"/api/sessions/{sid}/mode", json={"mode": "other"}).status_code == 422
