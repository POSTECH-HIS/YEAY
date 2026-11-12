"""YouTube search: API client parsing/errors, rate limiting, caching, and the planned -> executed flow.
The YouTube Data API is mocked (no real key was available)."""

import json
import logging

import httpx
import pytest

from app.conversation_service import ConversationService
from app.recommender import output_model
from app.session_store import SessionStore
from app.youtube_search import SearchGate, YouTubeClient, YouTubeSearchService, is_similar, parse_items
from tests.conftest import make_client, make_settings
from tests.test_personalization import PROFILE
from tests.test_recommendation import FakeOllama, make_recommender

API_KEY = "AIza-test-key-not-real"


def yt_item(vid, title, channel="채널", thumb="https://i.ytimg.com/vi/x/mqdefault.jpg"):
    return {"id": {"kind": "youtube#video", "videoId": vid}, "snippet": {"title": title, "channelTitle": channel, "publishedAt": "2026-09-01T00:00:00Z", "thumbnails": {"medium": {"url": thumb}}}}


YT_OK = {
    "items": [
        yt_item("AAAAAAAAAA1", "AI 드라마 제작 과정 &quot;공개&quot;", "테크톡"),
        yt_item("AAAAAAAAAA2", "생성형 AI로 영상 만들기", "AI랩"),
        yt_item("AAAAAAAAAA3", "AI 배우는 어떻게 만들까", "뉴스채널"),
    ]
}


class FakeYouTube:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        item = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(item, Exception):
            raise item
        if isinstance(item, httpx.Response):
            return item
        return httpx.Response(200, json=item)


def make_search(fake: FakeYouTube, min_interval=0, per_day=50, clock=None) -> YouTubeSearchService:
    gate = SearchGate(min_interval, per_day, 3600, **({"clock": clock} if clock else {}))
    return YouTubeSearchService(YouTubeClient(API_KEY, transport=httpx.MockTransport(fake.handler)), gate)


# ---------- parsing / client ----------


def test_parse_items_uses_only_real_well_formed_results():
    payload = {
        "items": [
            yt_item("AAAAAAAAAA1", "Tom &amp; Jerry"),
            yt_item("bad id!", "invalid id"),
            {"id": {"kind": "youtube#channel", "channelId": "UCxxx"}, "snippet": {"title": "a channel"}},
            yt_item("AAAAAAAAAA2", "evil thumb", thumb="https://evil.example/x.jpg"),
            yt_item("AAAAAAAAAA3", "third"),
            yt_item("AAAAAAAAAA4", "fourth"),
        ]
    }
    videos = parse_items(payload, 3)
    assert [v.video_id for v in videos] == ["AAAAAAAAAA1", "AAAAAAAAAA2", "AAAAAAAAAA3"]
    assert videos[0].title == "Tom & Jerry"
    assert videos[0].url == "https://www.youtube.com/watch?v=AAAAAAAAAA1"
    assert videos[1].thumbnail_url is None  # non-YouTube image host dropped


@pytest.mark.parametrize(
    "response,error",
    [
        (httpx.Response(403, json={"error": {"errors": [{"reason": "quotaExceeded"}]}}), "search_quota"),
        (httpx.Response(400, json={"error": {"message": "API key not valid"}}), "search_failed"),
        (httpx.ConnectError("down"), "search_unavailable"),
    ],
)
def test_client_errors(response, error):
    import asyncio

    result = asyncio.run(make_search(FakeYouTube(response)).search("러닝"))
    assert result.status == "error" and result.error_type == error


def test_request_uses_official_endpoint_and_server_key():
    import asyncio

    fake = FakeYouTube(YT_OK)
    asyncio.run(make_search(fake).search("AI 드라마 제작"))
    url = fake.requests[0].url
    assert url.host == "www.googleapis.com" and url.path == "/youtube/v3/search"
    assert url.params["key"] == API_KEY and url.params["type"] == "video" and url.params["maxResults"] == "3"


def test_gate_limits_and_cache():
    import asyncio

    now = [0.0]
    fake = FakeYouTube(YT_OK)
    search = make_search(fake, min_interval=30, per_day=2, clock=lambda: now[0])
    assert asyncio.run(search.search("AI 드라마")).status == "ok"
    cached = asyncio.run(search.search("ai  드라마!"))
    assert cached.cached and len(fake.requests) == 1  # same normalized query -> cache
    assert asyncio.run(search.search("러닝 코스")).error_type == "search_rate_limited"  # too soon
    now[0] = 31
    assert asyncio.run(search.search("러닝 코스")).status == "ok"
    now[0] = 100
    assert asyncio.run(search.search("제주 여행")).error_type == "search_rate_limited"  # daily cap 2


def test_similarity():
    assert is_similar("AI 드라마 제작", "ai 드라마 제작 방법")
    assert is_similar("러닝 코스 추천", "러닝 코스")
    assert not is_similar("러닝 코스", "제주 맛집")


# ---------- flow ----------

TOPICS = {
    "interests": ["AI 드라마"],
    "current_topic": "AI 드라마",
    "should_suggest": True,
    "suggestions": [{"topic": "AI 배우", "type": "deepening", "reason": "r"}],
}
DECIDE = {**TOPICS, "search_needed": True, "search_query": "AI 드라마 제작 방법"}
GROUNDED = {
    **TOPICS,
    "suggestions": [
        {"topic": "AI 영상 제작 과정", "type": "deepening", "reason": "영상 1", "video_index": 1},
        {"topic": "가짜 영상", "type": "transition", "reason": "없는 번호", "video_index": 7},
        {"topic": "생성형 AI로 영상 만들기", "type": "deepening", "reason": "제목 복사", "video_index": 2},
    ],
}
DIALOGUE = [("A", "요즘 AI 드라마가 인기라던데."), ("B", "실제로 어떻게 만드는 건지 궁금하네요.")]


def flow_client(llm_responses, yt: FakeYouTube | None, profile=None, min_interval=0, **settings):
    fake = FakeOllama(*llm_responses)
    s = make_settings(youtube_search_enabled=yt is not None, youtube_api_key=API_KEY if yt else None, **settings)
    search = make_search(yt, min_interval=min_interval) if yt else YouTubeSearchService(None, SearchGate(0, 0, 0))
    service = ConversationService(SessionStore(5, 60), s, make_recommender(fake), lambda: profile, search)
    return make_client(s, service=service), fake


def talk(client, sid, turns):
    body = None
    for speaker, text in turns:
        body = client.post(f"/api/sessions/{sid}/turns", json={"speaker": speaker, "text": text}).json()
    return body


def test_search_disabled_by_default_keeps_normal_recommendation():
    client, fake = flow_client([TOPICS], None)
    assert client.get("/api/health").json()["search_enabled"] is False
    sid = client.post("/api/sessions").json()["session_id"]
    body = talk(client, sid, DIALOGUE)
    assert body["search"] is None and body["suggestions"][0]["topic"] == "AI 배우"
    assert "search_needed" not in json.dumps(fake.requests[-1]["format"])
    assert client.post(f"/api/sessions/{sid}/search").status_code == 409


def test_planned_then_executed_with_grounded_topics(caplog):
    yt = FakeYouTube(YT_OK)
    client, fake = flow_client([DECIDE, GROUNDED], yt)
    assert client.get("/api/health").json()["search_enabled"] is True
    sid = client.post("/api/sessions").json()["session_id"]
    with caplog.at_level(logging.DEBUG):
        body = talk(client, sid, DIALOGUE)
        # decided but not executed: must not look like a successful search
        assert body["search"]["status"] == "planned" and body["search"]["videos"] == []
        assert yt.requests == []

        body = client.post(f"/api/sessions/{sid}/search").json()
    assert len(yt.requests) == 1 and yt.requests[0].url.params["q"] == "AI 드라마 제작 방법"
    search = body["search"]
    assert search["status"] == "ok" and [v["video_id"] for v in search["videos"]] == ["AAAAAAAAAA1", "AAAAAAAAAA2", "AAAAAAAAAA3"]
    assert search["videos"][0]["title"] == 'AI 드라마 제작 과정 "공개"'
    grounded_prompt = fake.requests[-1]["messages"][1]["content"]
    assert "<search_results>" in grounded_prompt and "video_index" in json.dumps(fake.requests[-1]["format"])
    by_topic = {s["topic"]: s for s in body["suggestions"]}
    assert by_topic["AI 영상 제작 과정"]["basis"] == "search" and by_topic["AI 영상 제작 과정"]["video_id"] == "AAAAAAAAAA1"
    assert by_topic["가짜 영상"]["basis"] == "conversation" and by_topic["가짜 영상"]["video_id"] is None
    assert "생성형 AI로 영상 만들기" not in by_topic  # copied video title dropped
    # executing twice is not possible
    assert client.post(f"/api/sessions/{sid}/search").status_code == 409
    # the key never reaches the client or the logs; the query is not logged
    assert API_KEY not in json.dumps(body) and API_KEY not in client.get("/api/health").text
    logged = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("topicflow"))
    assert API_KEY not in logged and "AI 드라마 제작 방법" not in logged


def test_duplicate_query_is_not_searched_again():
    yt = FakeYouTube(YT_OK)
    client, _ = flow_client([DECIDE, GROUNDED, {**DECIDE, "search_query": "ai 드라마 제작"}], yt)
    sid = client.post("/api/sessions").json()["session_id"]
    talk(client, sid, DIALOGUE)
    client.post(f"/api/sessions/{sid}/search")
    body = talk(client, sid, [("A", "배우도 AI로 만든대요.")])
    assert body["search"]["status"] == "ok"  # previous results kept, nothing new planned


def test_search_failure_keeps_recommendations_and_conversation():
    yt = FakeYouTube(httpx.Response(500))
    client, _ = flow_client([DECIDE], yt)
    sid = client.post("/api/sessions").json()["session_id"]
    before = talk(client, sid, DIALOGUE)
    body = client.post(f"/api/sessions/{sid}/search").json()
    assert body["search"]["status"] == "error" and body["search"]["error_type"] == "search_failed"
    assert body["search"]["videos"] == [] and body["search"]["message"]
    assert body["suggestions"] == before["suggestions"] and len(body["turns"]) == 2


def test_rate_limited_search_is_not_planned():
    yt = FakeYouTube(YT_OK)
    client, _ = flow_client([DECIDE, GROUNDED, {**DECIDE, "search_query": "러닝 코스 추천"}], yt, min_interval=3600)
    sid = client.post("/api/sessions").json()["session_id"]
    talk(client, sid, DIALOGUE)
    client.post(f"/api/sessions/{sid}/search")
    body = talk(client, sid, [("A", "러닝 코스도 궁금해요.")])
    assert body["search"]["query"] == "AI 드라마 제작 방법"  # the new query was not planned


def test_profile_terms_never_leak_into_search_queries():
    yt = FakeYouTube(YT_OK)
    leaking = {**DECIDE, "search_query": "마라톤 러닝화 추천"}  # profile keywords not said in the conversation
    client, _ = flow_client([leaking], yt, profile=PROFILE)
    sid = client.post("/api/sessions").json()["session_id"]
    client.post(f"/api/sessions/{sid}/mode", json={"mode": "personalized"})
    body = talk(client, sid, [("A", "요즘 운동으로 러닝 하세요?"), ("B", "네 뭐 신고 뛰는지 궁금하네요.")])
    assert body["search"] is None and yt.requests == []


def test_output_model_variants():
    plain = output_model()
    full = output_model(True, True, True).model_json_schema()
    assert "search_needed" not in json.dumps(plain.model_json_schema())
    assert {"search_needed", "search_query"} <= set(full["properties"])
    assert "video_index" in json.dumps(full) and "interest_id" in json.dumps(full)


def test_grounded_regeneration_never_wipes_existing_topics():
    yt = FakeYouTube(YT_OK)
    all_filtered = {**TOPICS, "suggestions": [{"topic": "생성형 AI로 영상 만들기", "type": "deepening", "reason": "copy", "video_index": 2}]}
    client, _ = flow_client([DECIDE, all_filtered], yt)
    sid = client.post("/api/sessions").json()["session_id"]
    before = talk(client, sid, DIALOGUE)
    body = client.post(f"/api/sessions/{sid}/search").json()
    assert body["search"]["status"] == "ok"
    assert body["suggestions"] == before["suggestions"]  # nothing usable -> keep previous


def test_grounded_topics_are_merged_with_previous_ones():
    yt = FakeYouTube(YT_OK)
    one = {**TOPICS, "suggestions": [{"topic": "AI 영상 제작 과정", "type": "deepening", "reason": "r", "video_index": 1}]}
    client, _ = flow_client([DECIDE, one], yt)
    sid = client.post("/api/sessions").json()["session_id"]
    talk(client, sid, DIALOGUE)
    body = client.post(f"/api/sessions/{sid}/search").json()
    assert [s["topic"] for s in body["suggestions"]] == ["AI 영상 제작 과정", "AI 배우"]
    assert body["suggestions"][0]["basis"] == "search"
