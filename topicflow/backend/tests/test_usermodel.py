"""User Model tests: sources, extraction pipeline (mocked LLM), confidence, sensitive filter, store, edits, API."""

import asyncio
import json
import re
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.conversation_service import ConversationService
from app.main import create_app
from app.ollama_client import LLMUnavailable
from app.profile_service import ProfileService
from app.profile_store import ProfileLibrary
from app.session_store import SessionStore
from app.usermodel import confidence as conf
from app.usermodel.pipeline import GROUP_SYSTEM, LABEL_SYSTEM, UserModelBuilder, engagement_for, select_evidence
from app.usermodel.schemas import Evidence, InterestCreate, InterestPatch
from app.usermodel.service import Rejected, UserModelService
from app.usermodel.sources import SourceError, evidence_id, from_api_response, parse_upload
from app.usermodel.store import UserModelStore
from app.usermodel.taxonomy import canonical, sensitive_reason
from tests.conftest import make_settings

TOKEN = "test-token-123"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
NEWEST = datetime(2026, 9, 30, tzinfo=timezone.utc)


def t(days: int) -> str:
    return (NEWEST - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def extract() -> dict:
    watch = [
        {"title": "초보 러닝 10km 훈련법", "channel": "러닝코치", "time": t(1)},
        {"title": "마라톤 페이스 조절", "channel": "러닝랩", "time": t(3)},
        {"title": "러닝화 고르는 법", "channel": "장비랩", "time": t(9)},
        {"title": "오사카 여행 브이로그", "channel": "여행가", "time": t(10)},
        {"title": "도쿄 3박4일 코스", "channel": "트래블", "time": t(12)},
        {"title": "필름카메라 사진 입문", "channel": "사진관", "time": t(400)},
        {"title": "우울증 극복 이야기", "channel": "마음", "time": t(5)},
        {"title": "총선 개표 방송", "channel": "뉴스", "time": t(6)},
    ]
    watch += [{"title": f"아이돌 무대 직캠 {i}", "channel": "직캠채널", "time": t(2 + i)} for i in range(10)]
    return {"format": "topicflow-youtube-extract", "version": 1, "watch": watch,
            "searches": [{"query": "러닝 대회 일정", "time": t(2)}, {"query": "러닝 대회 일정", "time": t(30)}],
            "subscriptions": [{"channel": "러닝코치"}]}


RULES = [(r"러닝|마라톤", "달리기"), (r"오사카|도쿄", "일본 여행"), (r"사진|카메라", "사진"), (r"직캠|아이돌", "케이팝"),
         (r"우울증", "우울증 극복"), (r"총선", "정치 뉴스")]


class FakeClient:
    model = "fake-7b"

    def __init__(self, fail: bool = False, hallucinate: bool = False):
        self.calls: list[str] = []
        self.fail = fail
        self.hallucinate = hallucinate
        self.same_as: dict[str, str] = {}

    async def chat_json(self, messages, schema, options=None):
        system, user = messages[0]["content"], messages[1]["content"]
        if self.fail:
            raise LLMUnavailable()
        if system == LABEL_SYSTEM:
            self.calls.append("label")
            topics: dict[str, list[int]] = {}
            for line in user.split("\n"):
                if not line.startswith("{"):
                    continue
                item = json.loads(line)
                for pat, label in RULES:
                    if re.search(pat, item["text"]):
                        topics.setdefault(label, []).append(item["id"])
            out = [{"label": k, "item_ids": v} for k, v in topics.items()]
            if self.hallucinate:
                out.append({"label": "요트", "item_ids": [9999]})
            return json.dumps({"topics": out}, ensure_ascii=False)
        assert system == GROUP_SYSTEM
        self.calls.append("group")
        labels = re.findall(r"^(.+?) \(\d+\)$", user.split("<labels>")[1], flags=re.M)
        out = []
        for lb in labels:
            cats = {"러닝": ["hobbies_activities"], "일본 여행": ["lifestyle", "cultural"], "사진": ["hobbies_activities"],
                    "케이팝": ["cultural", "entertainment_media"]}.get(lb, ["lifestyle"])
            out.append({"label": f"{lb} (3)" if lb == "케이팝" else lb, "same_as": self.same_as.get(lb, ""), "categories": cats,
                        "related_topics": ["마라톤", "러닝화"] if lb == "러닝" else []})
        if self.hallucinate:
            out.append({"label": "스카이다이빙", "same_as": "", "categories": ["hobbies_activities"], "related_topics": []})
        return json.dumps({"labels": out}, ensure_ascii=False)


def build(client=None, data=None):
    _, ev = parse_upload(data or extract())
    return asyncio.run(UserModelBuilder(client or FakeClient()).build(ev, now=NEWEST)), ev


# ---------- taxonomy / sources ----------


def test_normalization_merges_synonyms_but_not_related_topics():
    assert canonical("달리기") == canonical("Jogging") == canonical("러닝") == "러닝"
    assert canonical("마라톤") == "마라톤" and canonical("등산") != canonical("러닝")
    assert canonical("우주 과학") == "우주 과학"  # unknown labels keep their form


def test_sensitive_filter():
    for text in ("우울증 극복", "총선 개표", "교회 예배", "비건 식단", "대출 이자"):
        assert sensitive_reason(text) is not None, text
    for text in ("러닝", "일본 여행", "케이팝", "사진"):
        assert sensitive_reason(text) is None


def test_takeout_evidence_collapses_rewatches_and_repeated_searches():
    data = extract()
    data["watch"].append({"title": "초보 러닝 10km 훈련법", "channel": "러닝코치", "time": t(50)})
    _, ev = parse_upload(data)
    run = [e for e in ev if e.title == "초보 러닝 10km 훈련법"]
    assert len(run) == 1 and run[0].weight == 2 and run[0].timestamp == NEWEST - timedelta(days=1)
    search = [e for e in ev if e.source_type == "search_history"]
    assert len(search) == 1 and search[0].weight == 2
    assert all(e.source_id is None for e in ev)  # the extract has no ids: none are invented


def test_api_responses_parse_with_real_ids_and_topic_categories():
    likes = {"kind": "youtube#videoListResponse", "items": [
        {"id": "abcdefghijk", "snippet": {"title": "Tokyo night photography", "channelId": "UC" + "a" * 22, "channelTitle": "Cam",
                                          "publishedAt": "2026-08-01T00:00:00Z", "tags": ["tokyo", "photo"]},
         "topicDetails": {"topicCategories": ["https://en.wikipedia.org/wiki/Hobby", "javascript:alert(1)"]}},
        {"id": "bad id", "snippet": {"title": "x"}},
    ]}
    kind, ev = from_api_response(likes)
    assert kind == "liked_video" and len(ev) == 1
    assert ev[0].source_id == "abcdefghijk" and ev[0].topic_categories == ["Hobby"] and ev[0].tags == ["tokyo", "photo"]
    subs = {"kind": "youtube#subscriptionListResponse", "items": [{"snippet": {"title": "러닝코치", "resourceId": {"channelId": "UC" + "b" * 22}}}]}
    assert from_api_response(subs)[1][0].channel_id == "UC" + "b" * 22
    pl = {"kind": "youtube#playlistItemListResponse", "items": [{"snippet": {"title": "Private video", "resourceId": {"videoId": "abcdefghijk"}}}]}
    assert from_api_response(pl)[1] == []
    with pytest.raises(SourceError):
        parse_upload({"kind": "youtube#watchHistory", "items": []})
    with pytest.raises(SourceError):
        parse_upload({"format": "something"})


# ---------- pipeline ----------


def test_pipeline_builds_grounded_categorized_interests():
    model, ev = build()
    names = {i.canonical_name: i for i in model.interests}
    assert {"러닝", "일본 여행", "케이팝"} <= set(names)
    ids = {e.evidence_id for e in ev}
    for i in model.interests:
        assert i.evidence_ids and set(i.evidence_ids) <= ids  # every interest is backed by real evidence
        assert i.evidence_count == len(i.evidence_ids) and i.categories
        assert i.engagement_type != "confirmed_participation" and not i.user_confirmed
    assert set(names["일본 여행"].categories) == {"lifestyle", "cultural"}  # multi-label
    assert set(names["케이팝"].categories) == {"cultural", "entertainment_media"}  # label echoed with its count
    assert "마라톤" in names["러닝"].related_topics
    assert model.build.prompt_versions == {"label": "label-v3", "group": "group-v3"}


def test_synonym_merges_only_and_never_into_a_broad_label():
    from app.usermodel.pipeline import LabelInfo, merge_labels

    info = lambda lb, to: LabelInfo(label=lb, same_as=to, categories=["entertainment_media"], related_topics=[])  # noqa: E731
    groups = merge_labels(["음악", "J-POP", "피아노 연주", "재즈 피아노"],
                          {"J-POP": info("J-POP", "음악"), "재즈 피아노": info("재즈 피아노", "피아노 연주"), "음악": info("음악", "")})
    names = {g.name: g.labels for g in groups}
    assert names["J-POP"] == ["J-POP"] and names["음악"] == ["음악"]  # specific label not absorbed by a broad one
    assert names["피아노 연주"] == ["피아노 연주", "재즈 피아노"]  # a synonym the model named is merged
    assert "없는 라벨" not in str(merge_labels(["러닝"], {"러닝": info("러닝", "없는 라벨")}))


def test_sensitive_labels_are_dropped_and_only_counted():
    model, _ = build()
    names = " ".join(i.canonical_name for i in model.interests)
    assert "우울증" not in names and "정치" not in names
    assert model.build.excluded_sensitive >= 2
    assert "우울증" not in model.model_dump_json()  # not even inside the build info


def test_hallucinated_items_and_groups_are_dropped():
    model, _ = build(FakeClient(hallucinate=True))
    names = {i.canonical_name for i in model.interests}
    assert "스카이다이빙" not in names and "요트" not in names
    assert model.build.dropped_unsupported >= 1


def test_concentrated_single_channel_interest_is_not_strong():
    model, _ = build()
    kpop = next(i for i in model.interests if i.canonical_name == "케이팝")
    run = next(i for i in model.interests if i.canonical_name == "러닝")
    assert kpop.evidence_count >= 10 and kpop.confidence_breakdown.concentration == 1.0
    assert run.confidence > kpop.confidence  # 5 items over 4 channels and 3 sources beat 10 clips of one channel


def test_old_interest_has_low_recency():
    model, _ = build()
    photo = next(i for i in model.interests if i.canonical_name == "사진")
    assert photo.recency_days >= 390 and photo.confidence_breakdown.recency < 0.25
    assert photo.confidence < conf.MIN_CONFIDENCE_FOR_RECOMMENDATION


def test_engagement_never_claims_participation():
    learning = [Evidence(evidence_id="1", source_type="watch_history", title="파이썬 입문 강의"),
                Evidence(evidence_id="2", source_type="watch_history", title="파이썬 기초 튜토리얼")]
    assert engagement_for(["learning"], learning) == "learning_exploration"
    gear = [Evidence(evidence_id="3", source_type="search_history", title="러닝화 추천")]
    assert engagement_for(["hobbies_activities"], gear) == "activity_interest"
    subs = [Evidence(evidence_id="4", source_type="subscription", title="러닝코치")]
    assert engagement_for(["hobbies_activities"], subs) == "unknown"


def test_confidence_is_explainable_and_confirmation_raises_it():
    ev = [Evidence(evidence_id=str(n), source_type="liked_video", title=f"v{n}", channel_title=f"c{n % 3}",
                   timestamp=NEWEST - timedelta(days=n)) for n in range(6)]
    score, br = conf.compute("러닝", ev, NEWEST)
    manual = 0.30 * br.volume + 0.25 * br.diversity + 0.20 * br.reliability + 0.15 * br.recency + 0.10 * br.specificity
    assert score == pytest.approx(manual, abs=0.002) and br.weights_version == "conf-v1"
    assert conf.compute("러닝", ev, NEWEST, user_confirmed=True)[0] >= 0.9
    assert conf.compute("음악", ev, NEWEST)[0] < score  # broad names are less specific


def test_selection_is_bounded_and_keeps_explicit_signals():
    ev = [Evidence(evidence_id=f"w{n}", source_type="watch_history", title=f"t{n}", channel_title="c",
                   timestamp=NEWEST - timedelta(hours=n)) for n in range(2000)]
    ev += [Evidence(evidence_id=f"l{n}", source_type="liked_video", title=f"l{n}") for n in range(50)]
    picked = select_evidence(ev)
    assert len(picked) <= 220 + 50 + 3 and sum(e.source_type == "liked_video" for e in picked) == 50


# ---------- store + service ----------


def make_service(tmp_path, client=None):
    lib = ProfileLibrary(tmp_path)
    return UserModelService(lib, UserModelBuilder(client or FakeClient())), lib


def run_import(svc, data=None):
    async def go():
        svc.import_upload(data or extract())
        await svc.wait()
    asyncio.run(go())


def test_store_roundtrip_and_private_permissions(tmp_path):
    svc, lib = make_service(tmp_path)
    run_import(svc)
    assert svc.job.status == "done"
    store = svc.store()
    assert oct(store.path.stat().st_mode & 0o777) == "0o600" and oct(store.dir.stat().st_mode & 0o777) == "0o700"
    model = store.load()
    assert model and model.interests and len(store.evidence()) >= 15


def test_edits_survive_rebuild_and_removed_interests_stay_removed(tmp_path):
    svc, _ = make_service(tmp_path)
    run_import(svc)
    model = svc.model()
    run = next(i for i in model.interests if i.canonical_name == "러닝")
    kpop = next(i for i in model.interests if i.canonical_name == "케이팝")
    trip = next(i for i in model.interests if i.canonical_name == "일본 여행")
    svc.patch_interest(run.interest_id, InterestPatch(participation_confirmed=True, visibility="shareable"))
    svc.patch_interest(trip.interest_id, InterestPatch(canonical_name="일본 여행지", status="disabled"))
    svc.remove_interest(kpop.interest_id)
    svc.add_interest(InterestCreate(canonical_name="보드게임", categories=["hobbies_activities"]))
    with pytest.raises(Rejected):
        svc.add_interest(InterestCreate(canonical_name="교회 예배", categories=["lifestyle"]))

    async def rebuild():
        svc.rebuild()
        await svc.wait()
    asyncio.run(rebuild())
    after = {i.interest_id: i for i in svc.model().interests}
    assert after[run.interest_id].engagement_type == "confirmed_participation" and after[run.interest_id].user_confirmed
    assert after[run.interest_id].confidence >= 0.9 and after[run.interest_id].visibility == "shareable"
    assert after[trip.interest_id].canonical_name == "일본 여행지" and after[trip.interest_id].status == "disabled"
    assert kpop.interest_id not in after and "케이팝" in svc.model().rejected
    assert any(i.canonical_name == "보드게임" and i.origin == "manual" for i in after.values())
    assert [e["action"] for e in svc.edit_log()][:4] == ["add", "remove", "patch", "patch"]


def test_llm_unavailable_reports_error_and_keeps_no_model(tmp_path):
    svc, _ = make_service(tmp_path, FakeClient(fail=True))
    run_import(svc)
    assert svc.job.status == "error" and "연결" in svc.job.error and svc.model() is None


def test_delete_data_removes_database(tmp_path):
    svc, lib = make_service(tmp_path)
    run_import(svc)
    path = svc.store().path
    asyncio.run(svc.delete_data())
    assert not path.exists() and svc.model() is None


# ---------- API ----------


def make_client(tmp_path, token=TOKEN):
    settings = make_settings(access_token=token, profile_dir=tmp_path)
    lib = ProfileLibrary(tmp_path)
    profiles = ProfileService(lib, None)
    um = UserModelService(lib, UserModelBuilder(FakeClient()) if token else None)
    service = ConversationService(SessionStore(5, 60), settings)
    return TestClient(create_app(settings, service, None, profiles=profiles, usermodel=um), raise_server_exceptions=False), um


def test_api_flow_and_access_rules(tmp_path):
    client, um = make_client(tmp_path)
    with client:
        assert client.get("/api/usermodel").status_code == 401
        r = client.post("/api/usermodel/import", content=json.dumps(extract()), headers=AUTH)
        assert r.status_code == 202 and r.json()["imported"] == "takeout"
        asyncio.run(um.wait()) if um._task and not um._task.done() else None
        for _ in range(100):
            state = client.get("/api/usermodel", headers=AUTH).json()
            if state["job"]["status"] != "running":
                break
        assert state["model"]["interests"]
        iid = state["model"]["interests"][0]["interest_id"]
        ev = client.get(f"/api/usermodel/interests/{iid}/evidence", headers=AUTH).json()["evidence"]
        assert ev and all("evidence_id" in e for e in ev)
        assert client.patch(f"/api/usermodel/interests/{iid}", json={"status": "disabled"}, headers=AUTH).status_code == 200
        assert client.patch(f"/api/usermodel/interests/{iid}", json={"bogus": 1}, headers=AUTH).status_code == 422
        assert client.get("/api/usermodel/interests/../x/evidence", headers=AUTH).status_code in (404, 405)
        bad = client.post("/api/usermodel/import", content=b'{"kind": "youtube#nope", "items": []}', headers=AUTH)
        assert bad.status_code == 422 and bad.json() == {"detail": "unsupported_kind"}
        assert client.delete("/api/usermodel", headers=AUTH).json()["model"] is None


def test_api_disabled_without_token(tmp_path):
    client, _ = make_client(tmp_path, token=None)
    with client:
        assert client.get("/api/usermodel").json()["enabled"] is False
        assert client.post("/api/usermodel/import", content=json.dumps(extract())).status_code == 403


def test_no_record_text_in_logs(tmp_path, caplog):
    svc, _ = make_service(tmp_path)
    with caplog.at_level("INFO"):
        run_import(svc)
    text = caplog.text
    assert "러닝" not in text and "오사카" not in text and "우울증" not in text
    assert evidence_id("x", "y", None) == evidence_id("x", "y", None)
