"""User Model tests: the interest profiler behind the service (fake local model), the normalized profile contract,
the person's answers, versions, migration of older slots, deletion, API, logs."""

import asyncio
import json
import os
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.chat.service import ConversationService
from app.chat.session_store import SessionStore
from app.main import create_app
from app.profile.service import ProfileService
from app.profile.store import ProfileLibrary
from app.profiler.upload import UploadError
from app.usermodel import confidence as conf
from app.usermodel.schemas import BuildInfo, Evidence, Interest, InterestCreate, InterestPatch, UserModel
from app.usermodel.jobs import parse_progress
from app.usermodel.service import NoEvidence, ProfileEngine, Rejected, UserModelService
from app.usermodel.sources import SourceError, from_api_response
from app.usermodel.store import UserModelStore
from app.usermodel.taxonomy import canonical, engagement_for, interest_id_for, sensitive_reason
from tests.conftest import make_settings
from tests.profiler_support import FakeProfilerLLM, takeout_html, takeout_zip

TOKEN = "test-token-123"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
NEWEST = datetime(2026, 9, 30, tzinfo=timezone.utc)


# ---------- taxonomy / sources / confidence ----------


def test_normalization_merges_synonyms_but_not_related_topics():
    assert canonical("달리기") == canonical("Jogging") == canonical("러닝") == "러닝"
    assert canonical("마라톤") == "마라톤" and canonical("등산") != canonical("러닝")
    assert canonical("우주 과학") == "우주 과학"  # unknown labels keep their form
    assert interest_id_for("K-pop") == interest_id_for("k pop")  # ids from the normalized name: stable across builds


def test_sensitive_filter():
    for text in ("우울증 극복", "총선 개표", "교회 예배", "비건 식단", "대출 이자"):
        assert sensitive_reason(text) is not None, text
    for text in ("러닝", "일본 여행", "케이팝", "사진"):
        assert sensitive_reason(text) is None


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
        from_api_response({"kind": "youtube#watchHistory", "items": []})


def test_engagement_never_claims_participation():
    learning = [Evidence(evidence_id="1", source_type="watch_history", title="파이썬 입문 강의"),
                Evidence(evidence_id="2", source_type="watch_history", title="파이썬 기초 튜토리얼")]
    assert engagement_for(["learning"], learning) == "learning_exploration"
    gear = [Evidence(evidence_id="3", source_type="search_history", title="러닝화 추천")]
    assert engagement_for(["hobbies_activities"], gear) == "activity_interest"
    subs = [Evidence(evidence_id="4", source_type="subscription", title="러닝코치")]
    assert engagement_for(["hobbies_activities"], subs) == "unknown"


def test_confidence_values_are_rank_values_and_confirmation_raises_them():
    assert [conf.label_score(x) for x in ("high", "medium", "low")] == [0.8, 0.6, 0.3]
    assert conf.label_score("low") < conf.MIN_CONFIDENCE_FOR_RECOMMENDATION  # shown, used only after "맞아요"
    assert conf.label_score("low", user_confirmed=True) == conf.CONFIRMED_FLOOR
    # the retired formula stays for models built before the profiler
    ev = [Evidence(evidence_id=str(n), source_type="liked_video", title=f"v{n}", channel_title=f"c{n % 3}",
                   timestamp=NEWEST - timedelta(days=n)) for n in range(6)]
    score, br = conf.compute("러닝", ev, NEWEST)
    assert br.weights_version == "conf-v1" and conf.compute("러닝", ev, NEWEST, user_confirmed=True)[0] >= 0.9 > score


def test_progress_messages_become_stages_without_names():
    assert parse_progress("youtube: part 3/12") == ("candidates", 3, 12)
    assert parse_progress("youtube: describing 4/20") == ("describe", 4, 20)
    assert parse_progress("youtube_music: whole list 0/1") == ("music", 0, 1)
    assert parse_progress("identity: checking 에스파 1/2 = aespa") == ("identity", None, None)  # names never kept
    assert parse_progress("culture: describing IU 3/4") == ("culture", None, None)
    assert parse_progress("culture: tagging 2/9") == ("culture", 2, 9)
    assert parse_progress("youtube: 40 candidates -> 18 interests") == ("candidates", None, None)
    assert parse_progress("explain: describing 3/12") == ("explain", 3, 12)
    assert parse_progress("something else") is None


# ---------- service ----------


def make_service(tmp_path, **fake):
    lib = ProfileLibrary(tmp_path)
    llms: list[FakeProfilerLLM] = []

    def factory(cancel):
        llms.append(FakeProfilerLLM(cancel=cancel, **fake))
        return llms[-1]

    engine = ProfileEngine(base_url="http://unused", model="fake-8b", llm_factory=factory)
    return UserModelService(lib, engine), lib, llms


def upload(svc, data: bytes, tmp_path: Path) -> dict:
    async def go():
        f = tmp_path / "upload.bin"
        f.write_bytes(data)
        summary = await svc.import_takeout(f)
        await svc.wait()
        return summary
    return asyncio.run(go())


def by_name(model):
    return {i.canonical_name: i for i in model.interests}


def test_takeout_upload_builds_a_grounded_profile(tmp_path):
    svc, lib, _ = make_service(tmp_path)
    summary = upload(svc, takeout_zip(), tmp_path)
    assert svc.job.status == "done", svc.job
    assert summary["kept"] == 19 and summary["excluded"] == {"ad": 1, "out_of_range": 1, "unavailable": 1}
    model = svc.model()
    names = by_name(model)
    assert set(names) == {"에스파", "러닝", "일본 여행", "K-pop", "IU"}
    # same entity in the video and the music track merged; the other spelling stays as an alias
    assert names["에스파"].aliases == ["aespa"] and names["에스파"].source == "mixed"
    # Cultural Affinities roll-up: grouped interests are named and are conversation words for it
    assert names["K-pop"].categories == ["cultural"] and names["K-pop"].includes == ["에스파", "IU"]
    assert "케이팝" in names["K-pop"].aliases  # the taxonomy spelling (bridges, alias table)
    assert names["러닝"].categories == ["hobbies_activities"] and "운동" in names["러닝"].related_topics
    from app.profiler.adapter import related_topics
    from app.profiler.schema import Interest as PInterest
    taste = PInterest(id="m9", name="2010년대 K-pop 걸그룹", category="Cultural Affinities", sub_category="음악 장르·시대",
                      source="youtube_music", description="d", rationale="r", confidence="medium", evidence=[], support_days=2)
    assert related_topics(taste, {}) == []  # a roll-up label is not split into '음악 장르' / '시대'
    # confidence: label + rank value, never self-reported numbers
    # confidence: what the evidence supports, capped conservatively (profiler assess.py), never self-reported numbers.
    # 러닝 rests on one channel over 4 days: the model said high, the evidence supports low.
    run = names["러닝"]
    assert run.quality["label_before"] == "high" and run.confidence_label == "low" and run.confidence == 0.3
    assert run.quality["sources"] == 1 and "single_source" in run.quality["flags"]
    assert names["에스파"].quality["sources"] == 2 and names["에스파"].confidence_label == "high"  # video + music
    assert names["IU"].confidence_label == "medium" and names["IU"].support_days == 3  # an artist: not single-source
    assert sum(b.llm_calls_by_stage.values()) == b.llm_calls if (b := model.build) else False
    # sensitive inference dropped (only counted), hallucinated evidence id dropped
    assert "우울증" not in model.model_dump_json() and model.build.excluded_sensitive == 1
    assert "요트" not in names and model.build.dropped_unsupported >= 1
    b = model.build
    assert b.engine == "profiler-v1" and b.model == "fake-8b" and b.weights_version == "prof-v1"
    assert b.period == ["2026-07-13", "2026-10-13"] and b.watch_events == 19 and b.input_items == {"youtube": 4, "youtube_music": 2}
    assert b.prompt_versions["source"] == "feat/interest-profiler@e3bbdc2"


def test_evidence_is_real_data_with_provenance(tmp_path):
    svc, _, _ = make_service(tmp_path)
    upload(svc, takeout_html(), tmp_path)
    names = by_name(svc.model())
    run = svc.evidence_for(names["러닝"].interest_id)
    assert len(run) == 1 and run[0].kind == "channel" and run[0].title == "러닝코치"
    assert run[0].active_days == 4 and run[0].plays == 4 and run[0].source_type == "watch_history"
    assert run[0].url.startswith("https://www.youtube.com/channel/UC") and run[0].source_id.startswith("UC")
    assert run[0].collected_via == "takeout" and run[0].collected_at is not None and "러닝" in run[0].extracted_topics
    assert "러닝화 고르는 법" in run[0].detail  # sample titles of the channel
    kinds = {e.kind for e in svc.evidence_for(names["에스파"].interest_id)}
    assert kinds == {"channel", "artist"}  # video track + music track
    every = {e.evidence_id for e in svc.store().evidence()}
    for i in svc.model().interests:  # nothing is shown that was not observed
        assert i.evidence_ids and set(i.evidence_ids) <= every


def test_only_minimal_fields_are_stored_and_no_raw_file_remains(tmp_path):
    svc, lib, _ = make_service(tmp_path)
    upload(svc, takeout_zip(), tmp_path)
    store = svc.store()
    rows = store.watch_events()
    assert len(rows) == 19 and set(rows[0]) == {"watched_at", "product", "video_id", "title", "channel_name", "channel_url"}
    assert not any("광고" in (r["title"] or "") or "기간 밖" in (r["title"] or "") for r in rows)  # dropped, not stored
    slot_dir = lib.store(lib.active_id()).dir
    assert not list(slot_dir.glob(".takeout-*")) and not list(slot_dir.glob("*.html"))
    assert oct(store.path.stat().st_mode & 0o777) == "0o600" and oct(slot_dir.stat().st_mode & 0o777) == "0o700"
    cache = slot_dir / "profiler_cache"
    assert cache.is_dir() and oct(cache.stat().st_mode & 0o777) == "0o700"
    assert all(oct(f.stat().st_mode & 0o777) == "0o600" for f in cache.iterdir())


def test_rebuild_uses_the_cache_and_keeps_answers_hidden_and_removed(tmp_path):
    svc, _, llms = make_service(tmp_path)
    upload(svc, takeout_html(), tmp_path)
    names = by_name(svc.model())
    run, trip, iu, kpop = names["러닝"], names["일본 여행"], names["IU"], names["K-pop"]
    svc.patch_interest(run.interest_id, InterestPatch(validation="confirmed", visibility="shareable"))
    svc.patch_interest(trip.interest_id, InterestPatch(validation="unsure", status="disabled"))  # 숨기기
    svc.patch_interest(iu.interest_id, InterestPatch(validation="rejected"))
    svc.remove_interest(kpop.interest_id)
    svc.add_interest(InterestCreate(canonical_name="보드게임", categories=["hobbies_activities"]))
    with pytest.raises(Rejected):
        svc.add_interest(InterestCreate(canonical_name="교회 예배", categories=["lifestyle"]))
    assert by_name(svc.model())["러닝"].confidence == 0.9  # confirmed: floor over the label value

    async def rebuild():
        svc.rebuild()
        await svc.wait()
    asyncio.run(rebuild())
    assert llms[-1].calls == []  # unchanged input: every model answer came from the slot's cache
    after = by_name(svc.model())
    assert after["러닝"].validation == "confirmed" and after["러닝"].confidence == 0.9 and after["러닝"].visibility == "shareable"
    assert after["일본 여행"].validation == "unsure" and after["일본 여행"].status == "disabled"
    assert after["IU"].validation == "rejected"
    assert "K-pop" not in after and "K-pop" in svc.model().rejected
    assert after["보드게임"].origin == "manual"
    # un-confirming returns to the label's value
    svc.patch_interest(run.interest_id, InterestPatch(validation="clear"))
    assert by_name(svc.model())["러닝"].confidence == 0.3  # back to what its evidence supports


def test_answers_follow_a_renamed_interest_through_its_alias(tmp_path):
    svc, _, _ = make_service(tmp_path)
    upload(svc, takeout_html(), tmp_path)
    store = svc.store()
    model = store.load()
    # an earlier build called it 'aespa' (music track only) and the person confirmed it
    old = by_name(model)["에스파"].model_copy(update={"interest_id": interest_id_for("aespa"), "canonical_name": "aespa",
                                                     "aliases": [], "validation": "confirmed", "user_confirmed": True})
    previous = model.model_copy(update={"interests": [old]})
    carried = svc._carry_edits(previous, model)
    esp = next(i for i in carried if i.canonical_name == "에스파")
    assert esp.validation == "confirmed" and esp.confidence == 0.9


def test_every_build_and_edit_is_a_new_version(tmp_path):
    svc, _, _ = make_service(tmp_path)
    upload(svc, takeout_html(), tmp_path)
    first = svc.model()
    iid = by_name(first)["러닝"].interest_id
    svc.patch_interest(iid, InterestPatch(validation="rejected"))
    versions = svc.versions()
    # a build is two versions: the profile (usable at once), then the same profile with its descriptions written
    assert [v["revision"] for v in versions] == [3, 2, 1] and [v["action"] for v in versions] == ["patch", "describe", "build"]
    assert versions[2]["engine"] == "profiler-v1" and versions[0]["validated_count"] == 1
    v1 = svc.version(1)
    assert v1.revision == 1 and by_name(v1)["러닝"].validation is None  # the earlier version is not overwritten
    assert by_name(svc.version(3))["러닝"].validation == "rejected"


def test_account_records_feed_the_same_pipeline(tmp_path):
    svc, lib, llms = make_service(tmp_path)
    slot = lib.create("A")["id"]
    liked = [Evidence(evidence_id=f"l{n}", source_type="liked_video", source_id=f"cafe{n:07d}", title=f"홈카페 라떼 {n}",
                      channel_title="카페TV", collected_via="oauth", collected_at=NEWEST) for n in range(2)]

    async def go():
        svc.import_evidence(slot, liked)
        await svc.wait()
    asyncio.run(go())
    model = svc.model(slot)
    cafe = by_name(model)["홈카페"]
    ev = svc.store(slot).evidence(cafe.evidence_ids)
    assert {e.kind for e in ev} == {"liked"} and {e.collected_via for e in ev} == {"oauth"}
    assert cafe.evidence_sources == {"liked_video": 2} and model.build.account_records == 2
    assert svc.store(slot).watch_event_count() == 0
    from app.profiler import prompts
    _, system, user = next(x for x in llms[-1].prompts if x[0] == "LLMInterestList")
    assert system.endswith(prompts.EXPLICIT_NOTE) and "## 좋아요·내 재생목록 영상" in user and "| 좋아요" in user
    assert "cafe0000000" not in user  # ids / URLs never go into the prompt


def test_errors_and_deletion(tmp_path):
    svc, _, _ = make_service(tmp_path, fail=True)
    upload(svc, takeout_html(), tmp_path)
    assert svc.job.status == "error" and "연결" in svc.job.error and svc.model() is None
    with pytest.raises(UploadError) as exc:
        upload(svc, b"%PDF-1.4 not a takeout", tmp_path)
    assert exc.value.code == "unsupported_file"
    with pytest.raises(UploadError) as exc:
        upload(svc, takeout_zip(name="Takeout/other.html"), tmp_path)
    assert exc.value.code == "no_watch_history"

    svc2, lib2, _ = make_service(tmp_path / "b")
    upload(svc2, takeout_html(), tmp_path)
    slot_dir = lib2.store(lib2.active_id()).dir
    asyncio.run(svc2.delete_takeout())  # the watch history goes, the interests stay
    assert svc2.store().watch_event_count() == 0 and svc2.model() is not None and not (slot_dir / "profiler_cache").exists()
    with pytest.raises(NoEvidence):
        svc2.rebuild()
    path = svc2.store().path
    asyncio.run(svc2.delete_data())
    assert not path.exists() and svc2.model() is None


@pytest.mark.parametrize("deletion", ["delete_data", "delete_takeout", "delete_slot"])
def test_a_model_call_in_flight_during_deletion_writes_nothing(tmp_path, deletion):
    """Regression: a model call already past its cancel check (an HTTP request in flight) returns after the profile
    was deleted. The worker must not recreate the model-output cache or the slot (the cache write used to mkdir
    parents). The fake ignores the cancel event on purpose, like a request already sent."""
    gate, entered = threading.Event(), threading.Event()

    class InFlight(FakeProfilerLLM):
        def infer(self, system, user, schema=None):
            entered.set()
            gate.wait(5)
            return super().infer(system, user, schema) if schema else super().infer(system, user)

    lib = ProfileLibrary(tmp_path / "data")
    svc = UserModelService(lib, ProfileEngine(base_url="http://unused", model="fake-8b",
                                              llm_factory=lambda cancel: InFlight()))
    profiles = ProfileService(lib, enabled=True, before_delete=svc.cancel_slot)

    async def scenario():
        f = tmp_path / "u.html"
        f.write_bytes(takeout_html())
        await svc.import_takeout(f)
        slot = lib.active_id()
        slot_dir = lib.store(slot).dir
        assert await asyncio.to_thread(entered.wait, 5)  # the worker is inside a model call
        if deletion == "delete_slot":
            await profiles.delete_slot(slot)
        else:
            await getattr(svc, deletion)()
        gate.set()  # the call returns after the deletion
        await asyncio.sleep(0.5)
        assert not (slot_dir / "profiler_cache").exists()
        if deletion == "delete_slot":
            assert not slot_dir.exists()
        assert svc.model(slot) is None
    asyncio.run(scenario())


def test_cancel_stops_a_running_build(tmp_path):
    gate = threading.Event()
    svc, lib, _ = make_service(tmp_path, gate=gate)

    async def go():
        f = tmp_path / "u.html"
        f.write_bytes(takeout_html())
        await svc.import_takeout(f)
        assert svc.job.status == "running"
        cancel = asyncio.create_task(svc.cancel_slot(lib.active_id()))
        await asyncio.sleep(0.05)
        gate.set()
        await cancel
    asyncio.run(go())
    assert svc.job.status == "idle" and svc.model() is None  # cancelled by deletion: no job record kept


def test_cancel_keeps_the_previous_version_and_reports_cancelled(tmp_path):
    """The operator stops a long analysis (e.g. before a live conversation): the job shows 'cancelled', the last
    completed profile stays the one used, and the stopped build writes nothing."""
    gate = threading.Event()
    svc, lib, _ = make_service(tmp_path, gate=gate)

    async def go():
        gate.set()
        f = tmp_path / "u.html"
        f.write_bytes(takeout_html())
        await svc.import_takeout(f)
        await svc.wait()
        first, versions = svc.model(), len(svc.versions())
        gate.clear()
        svc.rebuild()
        assert svc.job.status == "running"
        await svc.cancel_active()
        gate.set()
        await asyncio.sleep(0.2)
        assert svc.job.status == "cancelled" and svc.state()["job"]["status"] == "cancelled"
        assert len(svc.versions()) == versions  # no new version from the stopped build
        assert svc.model().model_dump() == first.model_dump()
        await svc.cancel_active()  # nothing running: no change
        assert svc.job.status == "cancelled"
    asyncio.run(go())


# ---------- migration of slots written before the profiler (schema 1) ----------


def _v1_database(slot_dir: Path) -> None:
    """A slot as the retired pipeline left it: user_version 0, model + evidence (one OAuth record, one Takeout)."""
    slot_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
    con = sqlite3.connect(slot_dir / "user_model.db")
    con.executescript("""
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE evidence (evidence_id TEXT PRIMARY KEY, doc TEXT NOT NULL);
        CREATE TABLE interest (interest_id TEXT PRIMARY KEY, position INTEGER NOT NULL, doc TEXT NOT NULL);
        CREATE TABLE edit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, interest_id TEXT, action TEXT NOT NULL, fields TEXT NOT NULL);
    """)
    ev = [Evidence(evidence_id="e1", source_type="liked_video", title="러닝화 리뷰", collected_via="oauth"),
          Evidence(evidence_id="e2", source_type="watch_history", title="러닝 브이로그", collected_via="takeout")]
    interest = Interest(interest_id=interest_id_for("러닝"), canonical_name="러닝", categories=["hobbies_activities"],
                        evidence_ids=["e1", "e2"], confidence=0.6, validation="confirmed", user_confirmed=True,
                        inferred_at=NEWEST, updated_at=NEWEST)
    meta = {"created_at": NEWEST.isoformat(), "updated_at": NEWEST.isoformat(), "sources": "[]",
            "build": BuildInfo(model="qwen2.5:7b-instruct", prompt_versions={"label": "label-v3"}).model_dump_json(),
            "rejected": "[]", "revision": "7"}
    con.executemany("INSERT INTO meta VALUES (?, ?)", list(meta.items()))
    con.executemany("INSERT INTO evidence VALUES (?, ?)", [(e.evidence_id, e.model_dump_json()) for e in ev])
    con.execute("INSERT INTO interest VALUES (?, 0, ?)", (interest.interest_id, interest.model_dump_json()))
    con.commit()
    con.close()


def test_migration_from_schema_1_keeps_everything_and_is_idempotent(tmp_path):
    slot_dir = tmp_path / "slot"
    _v1_database(slot_dir)
    store = UserModelStore(slot_dir)
    model = store.load()  # opening migrates
    assert model.revision == 7 and model.interests[0].validation == "confirmed" and model.build.engine is None
    backup = slot_dir / UserModelStore.BACKUP_V1
    assert backup.is_file() and oct(backup.stat().st_mode & 0o777) == "0o600"
    con = sqlite3.connect(backup)
    assert con.execute("PRAGMA user_version").fetchone()[0] == 0 and con.execute("SELECT COUNT(*) FROM interest").fetchone()[0] == 1
    con.close()
    assert [r.evidence_id for r in store.account_records()] == ["e1"]  # OAuth records become inputs of the next build
    assert len(store.evidence()) == 2  # nothing deleted
    assert [v["action"] for v in store.versions()] == ["migrated"] and store.version(7).interests[0].canonical_name == "러닝"
    store.load()
    UserModelStore(slot_dir).load()  # re-opening does not migrate again
    con = sqlite3.connect(slot_dir / "user_model.db")
    assert con.execute("PRAGMA user_version").fetchone()[0] == 2
    assert con.execute("SELECT COUNT(*) FROM model_version").fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM account_record").fetchone()[0] == 1
    con.close()
    store.delete()
    assert not backup.exists()


def test_legacy_model_then_takeout_upload_carries_the_answer(tmp_path):
    svc, lib, _ = make_service(tmp_path)
    slot = lib.create("A")["id"]  # creates the (empty) slot directory
    _v1_database(lib.store(slot).dir)
    assert svc.state()["legacy_model"] is True
    upload(svc, takeout_html(), tmp_path)
    model = svc.model()
    assert model.build.engine == "profiler-v1" and model.revision == 9  # build 8, descriptions 9
    assert by_name(model)["러닝"].validation == "confirmed"  # same name -> same id -> the answer carries over
    assert [v["revision"] for v in svc.versions()] == [9, 8, 7]


# ---------- API ----------


def make_client(tmp_path, token=TOKEN, **settings_over):
    settings = make_settings(access_token=token, profile_dir=tmp_path, **settings_over)
    lib = ProfileLibrary(tmp_path)
    profiles = ProfileService(lib, token is not None)
    engine = ProfileEngine(base_url="http://unused", model="fake-8b", llm_factory=lambda c: FakeProfilerLLM(cancel=c))
    um = UserModelService(lib, engine if token else None)
    service = ConversationService(SessionStore(5, 60), settings)
    return TestClient(create_app(settings, service, None, profiles=profiles, usermodel=um), raise_server_exceptions=False), um


def wait_done(client) -> dict:
    for _ in range(200):
        state = client.get("/api/usermodel", headers=AUTH).json()
        if state["job"]["status"] != "running":
            return state
    raise AssertionError("build did not finish")


def test_api_flow_and_access_rules(tmp_path):
    client, um = make_client(tmp_path)
    with client:
        assert client.get("/api/usermodel").status_code == 401
        assert client.post("/api/usermodel/takeout", content=takeout_zip()).status_code == 401
        r = client.post("/api/usermodel/takeout", content=takeout_zip(), headers=AUTH)
        assert r.status_code == 202 and r.json()["takeout"]["kept"] == 19
        state = wait_done(client)
        assert state["model"]["interests"] and state["inputs"]["takeout"]["stored_events"] == 19
        assert state["engine"] == {"name": "profiler-v1", "model": "fake-8b", "external": False, "period": ["2026-07-13", "2026-10-13"]}
        iid = state["model"]["interests"][0]["interest_id"]
        ev = client.get(f"/api/usermodel/interests/{iid}/evidence", headers=AUTH).json()["evidence"]
        assert ev and all(e["kind"] in ("channel", "artist", "video") for e in ev)
        assert client.patch(f"/api/usermodel/interests/{iid}", json={"status": "disabled"}, headers=AUTH).status_code == 200
        assert client.patch(f"/api/usermodel/interests/{iid}", json={"bogus": 1}, headers=AUTH).status_code == 422
        versions = client.get("/api/usermodel/versions", headers=AUTH).json()["versions"]
        assert [v["revision"] for v in versions] == [3, 2, 1]  # build, descriptions, patch
        assert client.get("/api/usermodel/versions/1", headers=AUTH).json()["revision"] == 1
        assert client.get("/api/usermodel/versions/99", headers=AUTH).status_code == 404
        bad = client.post("/api/usermodel/takeout", content=b'{"format": "topicflow-youtube-extract"}', headers=AUTH)
        assert bad.status_code == 422 and bad.json()["detail"] == "unsupported_file" and "올려 주세요" in bad.json()["message"]
        assert client.post("/api/usermodel/takeout", content=b"", headers=AUTH).json()["detail"] == "empty_upload"
        assert client.post("/api/usermodel/import", content=b"{}", headers=AUTH).status_code in (404, 405)  # removed
        state = client.delete("/api/usermodel/takeout", headers=AUTH).json()
        assert state["inputs"]["takeout"] is None and state["model"] is not None
        assert client.post("/api/usermodel/rebuild", headers=AUTH).status_code == 409  # nothing left to analyse
        assert client.delete("/api/usermodel", headers=AUTH).json()["model"] is None
        slot_dir = um.library.store(um.library.active_id()).dir
        assert not list(slot_dir.glob(".takeout-*"))


def test_api_unreadable_upload_is_a_clean_422(tmp_path, monkeypatch, caplog):
    import app.usermodel.service as svc_mod

    def broken(*_a, **_k):
        raise RuntimeError("File is encrypted, password required for extraction 시청 기록")
    monkeypatch.setattr(svc_mod, "read_takeout", broken)
    client, um = make_client(tmp_path)
    with client, caplog.at_level("WARNING"):
        r = client.post("/api/usermodel/takeout", content=takeout_zip(), headers=AUTH)
        assert r.status_code == 422 and r.json()["detail"] == "unreadable_file"
        assert "시청 기록" not in caplog.text and "RuntimeError" in caplog.text
        assert not list(um.library.store(um.library.active_id()).dir.glob(".takeout-*"))


def test_api_upload_size_limit_and_disabled_without_token(tmp_path):
    client, _ = make_client(tmp_path, takeout_max_upload_bytes=1000)
    with client:
        assert client.post("/api/usermodel/takeout", content=takeout_zip(), headers=AUTH).status_code == 413
    client, _ = make_client(tmp_path / "x", token=None)
    with client:
        assert client.get("/api/usermodel").json()["enabled"] is False
        assert client.post("/api/usermodel/takeout", content=takeout_html()).status_code == 403


def test_no_record_text_in_logs(tmp_path, caplog):
    svc, _, _ = make_service(tmp_path)
    with caplog.at_level("DEBUG"):
        upload(svc, takeout_zip(), tmp_path)
        svc2, _, _ = make_service(tmp_path / "f", fail=True)
        upload(svc2, takeout_html(), tmp_path)
    text = caplog.text
    for word in ("러닝", "오사카", "우울증", "에스파", "aespa", "Supernova", "직캠"):
        assert word not in text, word
    assert "takeout stored: parsed=22 kept=19" in text and os.sep not in text.split("takeout stored")[1].split("\n")[0]


def test_versions_survive_restart(tmp_path):
    svc, lib, _ = make_service(tmp_path)
    upload(svc, takeout_html(), tmp_path)
    svc.patch_interest(by_name(svc.model())["러닝"].interest_id, InterestPatch(validation="confirmed"))
    fresh = UserModelService(ProfileLibrary(tmp_path), svc.engine)
    assert [v["revision"] for v in fresh.versions()] == [3, 2, 1]
    assert isinstance(fresh.version(1), UserModel) and json.loads(fresh.model().model_dump_json())["revision"] == 3


def test_no_build_starts_while_a_conversation_is_recorded(tmp_path):
    client, um = make_client(tmp_path)
    um.live_conversation = lambda: True
    with client:
        r = client.post("/api/usermodel/takeout", content=takeout_zip(), headers=AUTH)
        assert r.status_code == 409 and r.json()["detail"] == "live_conversation"
        assert client.get("/api/usermodel", headers=AUTH).json()["live_conversation"] is True
        assert um.library.active_id() is None  # refused before anything was created or read to disk
        um.live_conversation = lambda: False
        assert client.post("/api/usermodel/takeout", content=takeout_zip(), headers=AUTH).status_code == 202
        state = wait_done(client)
        um.live_conversation = lambda: True
        assert client.post("/api/usermodel/rebuild", headers=AUTH).json()["detail"] == "live_conversation"
        assert state["model"]["build"]["llm_calls_by_stage"]  # where the build's model calls went


def test_options_label_profiles_of_the_retired_pipeline(tmp_path):
    client, um = make_client(tmp_path)
    with client:
        slot = client.post("/api/profiles", json={"name": "예전"}, headers=AUTH).json()["active_id"]
        _v1_database(um.library.store(slot).dir)
        new = client.post("/api/profiles", json={"name": "새"}, headers=AUTH).json()["active_id"]
        client.post("/api/usermodel/takeout", content=takeout_zip(), headers=AUTH)
        wait_done(client)
        profiles = {p["id"]: p for p in client.get("/api/shared/options", headers=AUTH).json()["profiles"]}
        assert profiles[slot]["legacy"] is True and profiles[slot]["engine"] is None
        assert profiles[new]["legacy"] is False and profiles[new]["engine"] == "profiler-v1" and profiles[new]["building"] is False
