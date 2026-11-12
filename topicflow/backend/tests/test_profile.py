"""Interest profile tests with a mocked Ollama and synthetic extract data."""

import asyncio
import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app.conversation_service import ConversationService
from app.main import create_app
from app.ollama_client import OllamaClient
from app.profile_builder import CHUNK_SIZE, ProfileBuilder, select_items
from app.profile_schemas import ExtractIn
from app.profile_service import ProfileBusy, ProfileService
from app.profile_store import ProfileLibrary
from app.session_store import SessionStore
from tests.conftest import make_settings

TOKEN = "test-token-123"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
NEWEST = datetime(2026, 9, 30, tzinfo=timezone.utc)


def t(days_ago: int) -> str:
    return (NEWEST - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def synthetic_extract(n_extra_watch: int = 0) -> dict:
    watch = [
        {"title": "초보 러닝 10km 훈련법", "channel": "러닝코치", "time": t(1)},
        {"title": "마라톤 페이스 조절", "channel": "러닝코치", "time": t(3)},
        {"title": "트레일 러닝화 리뷰", "channel": "장비랩", "time": t(200)},
        {"title": "제주 3박4일 여행 코스", "channel": "여행가", "time": t(10)},
        {"title": "AI로 드라마 만드는 법", "channel": "테크톡", "time": t(5)},
        {"title": "알 수 없는 영상 asdf", "channel": "", "time": t(7)},
    ]
    watch += [{"title": f"러닝 브이로그 {i}", "channel": "러닝코치", "time": t(20 + i)} for i in range(n_extra_watch)]
    return {
        "format": "topicflow-youtube-extract",
        "version": 1,
        "watch": watch,
        "searches": [
            {"query": "마라톤 대회 일정", "time": t(2)},
            {"query": "마라톤 대회 일정", "time": t(40)},
            {"query": "제주 숙소", "time": t(11)},
        ],
        "subscriptions": [{"channel": "러닝코치"}, {"channel": "여행가"}],
    }


def keyword_label(text: str) -> str | None:
    if re.search(r"러닝|마라톤|러닝화", text):
        return "마라톤 훈련" if "마라톤" in text else "러닝"
    if re.search(r"제주|여행|숙소", text):
        return "제주 여행"
    if "AI" in text:
        return "AI 영상 제작"
    return None


class FakeLLM:
    """Answers label requests by keyword and groups '러닝'+'마라톤 훈련' into one interest."""

    def __init__(self, fail_labeling: bool = False, bogus_ids: bool = False):
        self.calls: list[str] = []
        self.fail_labeling = fail_labeling
        self.bogus_ids = bogus_ids

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen2.5:7b-instruct"}]})
        body = json.loads(request.content)
        user = body["messages"][1]["content"]
        props = body["format"]["properties"]
        if "topics" in props:
            self.calls.append("label")
            if self.fail_labeling:
                return httpx.Response(200, json={"message": {"content": "{broken"}})
            topics: dict[str, list[int]] = {}
            for line in user.splitlines():
                if line.startswith("{"):
                    item = json.loads(line)
                    label = keyword_label(item["text"])
                    if label:
                        topics.setdefault(label, []).append(item["id"])
            out = [{"label": k, "item_ids": v + ([9999] if self.bogus_ids else [])} for k, v in topics.items()]
            content = {"topics": out}
        else:
            self.calls.append("group")
            labels = re.findall(r"^(.+) \(\d+\)$", user, re.M)
            groups = []
            run = [lb for lb in labels if lb in ("러닝", "마라톤 훈련")]
            if run:
                groups.append({"name": "러닝", "category": "운동", "keywords": ["달리기", "마라톤", "운동", "Ẩm thực", "跑步"], "labels": run})
            for lb in labels:
                if lb not in run:
                    groups.append({"name": lb, "category": "기타", "keywords": [], "labels": [lb, "없는 라벨"]})
            content = {"interests": groups}
        return httpx.Response(200, json={"message": {"content": json.dumps(content, ensure_ascii=False)}})


def make_builder(fake: FakeLLM) -> ProfileBuilder:
    client = OllamaClient("http://ollama.test", "qwen2.5:7b-instruct", 5, 2, transport=httpx.MockTransport(fake.handler))
    return ProfileBuilder(client, max_retries=1)


def build(fake: FakeLLM, data: dict | None = None):
    return asyncio.run(make_builder(fake).build(ExtractIn.model_validate(data or synthetic_extract()), now=NEWEST))


# ---------- selection ----------


def test_select_items_is_bounded_and_deduplicated():
    data = synthetic_extract(n_extra_watch=1000)
    data["watch"] += data["watch"][:2]  # exact repeats
    items = select_items(ExtractIn.model_validate(data))
    texts = [i.text for i in items]
    assert len(texts) == len(set(texts))  # dedupe
    assert len([i for i in items if i.source == "watch"]) <= 220 + 30 * 3
    search = [i for i in items if i.source == "search"]
    assert [s.text for s in search] == ["마라톤 대회 일정", "제주 숙소"]
    assert search[0].weight == 2  # repeated query is weighted, not duplicated


# ---------- builder ----------


def test_build_groups_labels_and_scores_interests():
    fake = FakeLLM()
    profile = build(fake)
    assert fake.calls == ["label", "group"]
    names = [i.name for i in profile.interests]
    assert "러닝" in names and "제주 여행" in names and "AI 영상 제작" in names
    run = next(i for i in profile.interests if i.name == "러닝")
    assert run.category == "운동"
    assert {"달리기", "마라톤", "러닝", "마라톤 훈련"} <= set(run.keywords)
    assert "Ẩm thực" not in run.keywords and "跑步" not in run.keywords  # other scripts filtered
    assert run.signals.watch == 3 and run.signals.search == 2 and run.signals.subscription == 1
    assert run.confidence_label == "높음"  # three sources agree + frequent
    assert 0 < run.recent_ratio < 1  # one old item (200 days)
    assert run.evidence and len(run.evidence) <= 3
    assert run.top_channels[0] == "러닝코치"
    ai = next(i for i in profile.interests if i.name == "AI 영상 제작")
    assert ai.confidence < run.confidence  # single source, single item
    assert profile.top_channels[0].name == "러닝코치" and profile.top_channels[0].subscribed
    assert profile.summary.watch_count == 6 and profile.summary.failed_chunks == 0
    assert "선호의 확정적 증거가 아닙니다" in profile.note


def test_llm_sees_chunks_not_whole_history():
    fake = FakeLLM()
    profile = build(fake, synthetic_extract(n_extra_watch=200))
    assert fake.calls.count("label") == profile.summary.llm_chunks > 1
    assert profile.summary.analyzed_items <= profile.summary.llm_chunks * CHUNK_SIZE


def test_hallucinated_ids_and_unknown_labels_are_ignored():
    profile = build(FakeLLM(bogus_ids=True))
    total = sum(i.signals.watch + i.signals.search + i.signals.subscription for i in profile.interests)
    assert total <= 6 + 3 + 2


def test_invalid_label_output_fails_cleanly():
    fake = FakeLLM(fail_labeling=True)
    with pytest.raises(ValueError, match="no_labels"):
        build(fake)
    assert fake.calls == ["label", "label"]  # one bounded retry


# ---------- API ----------


def make_app(tmp_path, fake: FakeLLM | None, token: str | None = TOKEN):
    settings = make_settings(access_token=token, profile_dir=tmp_path / "data", profile_max_upload_bytes=200_000)
    service = ConversationService(SessionStore(5, 60), settings)
    profiles = ProfileService(ProfileLibrary(settings.profile_dir), make_builder(fake) if fake else None)
    return TestClient(create_app(settings, service, None, profiles=profiles), raise_server_exceptions=False), profiles


def wait_done(client) -> dict:
    for _ in range(200):
        body = client.get("/api/profile", headers=AUTH).json()
        if body["job"]["status"] != "running":
            return body
        time.sleep(0.01)
    raise AssertionError("profile job did not finish")


def test_profile_disabled_without_access_token(tmp_path):
    client, _ = make_app(tmp_path, None, token=None)
    assert client.get("/api/health").json()["profile_enabled"] is False
    assert client.get("/api/profile").json()["enabled"] is False
    r = client.post("/api/profile/import", content=json.dumps(synthetic_extract()))
    assert r.status_code == 403 and r.json()["detail"] == "profile_disabled"
    assert not (tmp_path / "data").exists()


def test_token_required_for_all_api_routes_except_health(tmp_path):
    client, _ = make_app(tmp_path, FakeLLM())
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/health").json()["auth_required"] is True
    for method, path in [("GET", "/api/profile"), ("POST", "/api/sessions"), ("DELETE", "/api/profile")]:
        assert client.request(method, path).status_code == 401
        assert client.request(method, path, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.post("/api/sessions", headers=AUTH).status_code == 201


def test_import_build_edit_delete_flow(tmp_path, caplog):
    fake = FakeLLM()
    with caplog.at_level(logging.DEBUG):
        client, profiles = make_app(tmp_path, fake)
        with client:
            r = client.post("/api/profile/import", content=json.dumps(synthetic_extract()), headers=AUTH)
            assert r.status_code == 202 and r.json()["job"]["status"] in ("running", "done")
            body = wait_done(client)
            assert body["job"]["status"] == "done" and body["has_extract"]
            interests = body["profile"]["interests"]
            run = next(i for i in interests if i["name"] == "러닝")

            # files are private
            data = tmp_path / "data"
            slot = data / "profiles" / body["active_id"]
            assert [p["name"] for p in body["profiles"]] == ["프로필 1"]  # created on first import
            for d in (data, data / "profiles", slot):
                assert oct(d.stat().st_mode & 0o777) == "0o700"
            for f in (data / "profiles.json", slot / "profile.json", slot / "youtube_extract.json"):
                assert oct(f.stat().st_mode & 0o777) == "0o600"

            # edit
            r = client.patch(f"/api/profile/interests/{run['id']}", json={"name": "달리기", "keywords": ["러닝", " 러닝 ", "트랙"]}, headers=AUTH)
            edited = next(i for i in r.json()["profile"]["interests"] if i["id"] == run["id"])
            assert edited["name"] == "달리기" and edited["keywords"] == ["러닝", "트랙"] and edited["user_edited"]
            assert client.patch("/api/profile/interests/deadbeef", json={"name": "x"}, headers=AUTH).status_code == 404
            assert client.patch(f"/api/profile/interests/{run['id']}", json={"evil": 1}, headers=AUTH).status_code == 422

            # delete one
            r = client.delete(f"/api/profile/interests/{run['id']}", headers=AUTH)
            assert run["id"] not in [i["id"] for i in r.json()["profile"]["interests"]]

            # refresh rebuilds from the stored extract
            assert client.post("/api/profile/refresh", headers=AUTH).status_code == 202
            assert "러닝" in [i["name"] for i in wait_done(client)["profile"]["interests"]]

            # delete everything
            r = client.delete("/api/profile", headers=AUTH)
            assert r.json()["profile"] is None and not r.json()["has_extract"]
            assert r.json()["profiles"] == [] and r.json()["active_id"] is None
            assert list((data / "profiles").iterdir()) == []
            assert client.post("/api/profile/refresh", headers=AUTH).status_code == 409
    logged = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("topicflow"))
    assert "러닝 10km" not in logged and "마라톤 대회" not in logged


def test_invalid_or_oversized_upload(tmp_path):
    client, _ = make_app(tmp_path, FakeLLM())
    r = client.post("/api/profile/import", content='{"format":"other","secret":"내 기록"}', headers=AUTH)
    assert r.status_code == 422 and "내 기록" not in r.text
    big = json.dumps(synthetic_extract(n_extra_watch=3000))
    assert len(big) > 200_000
    assert client.post("/api/profile/import", content=big, headers=AUTH).status_code == 413
    # other routes keep the small default limit
    assert client.post("/api/sessions", content="x" * 20_000, headers=AUTH).status_code == 413


def test_llm_down_marks_job_error_and_server_survives(tmp_path):
    def refuse(request):
        raise httpx.ConnectError("down")

    settings = make_settings(access_token=TOKEN, profile_dir=tmp_path / "data")
    builder = ProfileBuilder(OllamaClient("http://x", "m", 5, 1, transport=httpx.MockTransport(refuse)))
    profiles = ProfileService(ProfileLibrary(settings.profile_dir), builder)
    with TestClient(create_app(settings, ConversationService(SessionStore(5, 60), settings), None, profiles=profiles)) as client:
        client.post("/api/profile/import", content=json.dumps(synthetic_extract()), headers=AUTH)
        body = wait_done(client)
        assert body["job"]["status"] == "error" and "연결할 수 없어" in body["job"]["error"]
        assert body["profile"] is None
        assert client.get("/api/health").status_code == 200


def test_two_profiles_stored_separately_and_switchable(tmp_path):
    fake = FakeLLM()
    client, profiles = make_app(tmp_path, fake)
    other = synthetic_extract()
    other["watch"][0] = {"title": "홈베이킹 식빵 만들기", "channel": "빵집", "time": t(1)}
    with client:
        a = client.post("/api/profiles", json={"name": "사람 A"}, headers=AUTH)
        assert a.status_code == 201
        a_id = a.json()["active_id"]
        client.post("/api/profile/import", content=json.dumps(synthetic_extract()), headers=AUTH)
        assert wait_done(client)["profile"] is not None

        b = client.post("/api/profiles", json={"name": "사람 B"}, headers=AUTH).json()
        b_id = b["active_id"]
        assert b_id != a_id and b["profile"] is None and not b["has_extract"]  # new profile starts empty
        client.post("/api/profile/import", content=json.dumps(other), headers=AUTH)
        b = wait_done(client)
        a_extract = profiles.library.store(a_id).load_extract()
        assert a_extract is not None and len(a_extract.watch) == len(synthetic_extract()["watch"])  # A untouched
        assert profiles.library.store(b_id).load_extract().watch[0].title == "홈베이킹 식빵 만들기"

        # switching changes which profile is used for recommendations
        r = client.post(f"/api/profiles/{a_id}/activate", headers=AUTH).json()
        assert r["active_id"] == a_id and profiles.profile() == profiles.library.store(a_id).load_profile()
        assert {p["name"]: p["has_profile"] for p in r["profiles"]} == {"사람 A": True, "사람 B": True}

        assert client.patch(f"/api/profiles/{b_id}", json={"name": "  친구\n B "}, headers=AUTH).json()["profiles"][1]["name"] == "친구 B"
        assert client.post("/api/profiles/deadbeef/activate", headers=AUTH).status_code == 404
        # The client normalises ".." away (-> /api/x/activate): it never reaches a profile route. 404 without the
        # built frontend, 405 from the static mount when frontend/dist exists.
        assert client.post("/api/profiles/../x/activate", headers=AUTH).status_code in (404, 405)
        assert client.post("/api/profiles", json={"name": ""}, headers=AUTH).status_code == 422

        # deleting a non-active profile keeps the active one
        r = client.delete(f"/api/profiles/{b_id}", headers=AUTH).json()
        assert r["active_id"] == a_id and [p["id"] for p in r["profiles"]] == [a_id]
        assert not (tmp_path / "data" / "profiles" / b_id).exists()


def test_job_belongs_to_the_profile_it_was_started_for(tmp_path):
    started, release = asyncio.Event(), asyncio.Event()

    class SlowBuilder:
        async def build(self, extract, progress):
            started.set()
            await release.wait()
            return await make_builder(FakeLLM()).build(extract, progress)

    settings = make_settings(access_token=TOKEN, profile_dir=tmp_path / "data")
    profiles = ProfileService(ProfileLibrary(settings.profile_dir), SlowBuilder())

    async def scenario():
        a = profiles.library.create("A")["id"]
        profiles.import_extract(ExtractIn.model_validate(synthetic_extract()))
        await started.wait()
        b = profiles.library.create("B")["id"]  # switch while A is building
        assert profiles.state().job.status == "idle"
        assert [s.building for s in profiles.state().profiles] == [True, False]
        with pytest.raises(ProfileBusy):
            profiles.import_extract(ExtractIn.model_validate(synthetic_extract()))
        release.set()
        await profiles.wait()
        assert profiles.library.store(a).load_profile() is not None
        assert profiles.library.store(b).load_profile() is None

    asyncio.run(scenario())


def test_single_profile_layout_is_migrated(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "youtube_extract.json").write_text(json.dumps(synthetic_extract()))
    library = ProfileLibrary(data)
    [slot] = library.slots()
    assert slot["name"] == "기본 프로필" and library.active_id() == slot["id"]
    assert library.active_store().load_extract() is not None
    assert not (data / "youtube_extract.json").exists()
