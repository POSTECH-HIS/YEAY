"""Durable sessions (chat/db.py), the active session, history, device pairing, and the person's validation of their
interests reaching the recommender. The backend "restart" is a second app on the same database file."""

import asyncio
import json
import os

from fastapi.testclient import TestClient

from app.chat.db import SessionDB
from app.chat.service import ConversationService
from app.chat.session_store import SessionStore
from app.chat.voice_bridge import VoiceBridge, segment_id
from app.main import create_app
from app.profile.service import ProfileService
from app.profile.store import ProfileLibrary
from app.usermodel.demo import demo_personas
from app.usermodel.pipeline import UserModelBuilder
from app.usermodel.service import UserModelService
from app.usermodel.store import UserModelStore
from app.voice.protocol import SpeakerRevisionEvent, UtteranceEvent
from tests.conftest import make_settings
from tests.test_recommendation import FakeOllama, make_recommender
from tests.test_shared import AUTH, CONVERSATION, PAIR_OUT, QUIET, TOKEN, llm, talk
from tests.test_usermodel import FakeClient


def boot(tmp_path, fake, token=TOKEN):
    """One backend process: the session database and the profiles live in tmp_path (survive a 'restart')."""
    settings = make_settings(profile_dir=tmp_path, access_token=token, max_turns_per_session=50)
    lib = ProfileLibrary(tmp_path)
    um = UserModelService(lib, UserModelBuilder(FakeClient()))
    rec = make_recommender(fake)
    db = SessionDB(tmp_path / "data" / "topicflow.db")
    service = ConversationService(SessionStore(5, 600, db=db), settings, rec)
    app = create_app(settings, service, rec.client.health, profiles=ProfileService(lib, enabled=True), usermodel=um)
    return TestClient(app, raise_server_exceptions=False), lib, db


def test_database_file_is_private(tmp_path):
    boot(tmp_path, FakeOllama())
    assert oct((tmp_path / "data").stat().st_mode & 0o777) == "0o700"
    assert oct((tmp_path / "data" / "topicflow.db").stat().st_mode & 0o777) == "0o600"


def test_session_survives_a_backend_restart_with_transcript_suggestions_and_version(tmp_path):
    fake = FakeOllama(PAIR_OUT)
    client, _, db = boot(tmp_path, fake)
    sid = client.post("/api/shared", headers=AUTH).json()["session_id"]
    client.put(f"/api/shared/{sid}/participants/A", json={"kind": "demo", "ref": "demo_a"}, headers=AUTH)
    client.put(f"/api/shared/{sid}/participants/B", json={"kind": "demo", "ref": "demo_b"}, headers=AUTH)
    before = talk(client, sid, headers=AUTH, fake=fake)
    assert before["suggestions"]
    db.close()

    client2, _, _ = boot(tmp_path, FakeOllama())  # "restart": new process state, same files
    assert client2.get("/api/shared/active", headers=AUTH).json() == {"session_id": sid}
    after = client2.get(f"/api/shared/{sid}?viewer=operator", headers=AUTH).json()
    assert [t["text"] for t in after["turns"]] == [t["text"] for t in before["turns"]]
    assert [s["id"] for s in after["suggestions"]] == [s["id"] for s in before["suggestions"]]
    assert after["current_topic"] == before["current_topic"] and after["participants"]["A"]["kind"] == "demo"
    assert after["version"] >= before["version"]  # never goes back: clients keep accepting snapshots
    assert after["live_status"] == "paused"  # turns exist, no microphone stream after a restart: not "recording"
    hist = client2.get(f"/api/shared/{sid}/history", headers=AUTH).json()
    assert {r["id"] for r in hist["recommendations"]} >= {s["id"] for s in before["suggestions"]}
    rec = hist["recommendations"][0]
    assert rec["model_versions"]["A"] == {"kind": "demo", "ref": "demo_a", "label": rec["model_versions"]["A"]["label"], "revision": 0}
    assert [e["kind"] for e in hist["events"]][:1] == ["created"]
    # the session can continue after the restart (participants' data sources were reattached)
    r = client2.post(f"/api/shared/{sid}/turns", json={"speaker": "A", "text": "오사카에서 러닝 코스 추천해 줄 수 있어요?"}, headers=AUTH)
    assert r.status_code == 200 and len(r.json()["turns"]) == len(before["turns"]) + 1


def test_explicit_new_session_ends_the_previous_one_and_keeps_it_as_history(tmp_path):
    client, _, _ = boot(tmp_path, FakeOllama())
    first = client.post("/api/shared", headers=AUTH).json()["session_id"]
    client.post(f"/api/shared/{first}/turns", json={"speaker": "A", "text": "안녕하세요"}, headers=AUTH)
    for _ in range(3):  # reading / reconnecting never creates sessions
        client.get("/api/shared/active", headers=AUTH)
        client.get(f"/api/shared/{first}?viewer=phone", headers=AUTH)
    assert len(client.get("/api/shared", headers=AUTH).json()["sessions"]) == 1
    second = client.post("/api/shared", headers=AUTH).json()["session_id"]
    listing = client.get("/api/shared", headers=AUTH).json()
    assert listing["active_session_id"] == second
    by_id = {s["id"]: s for s in listing["sessions"]}
    assert by_id[first]["status"] == "ended" and by_id[first]["turn_count"] == 1 and by_id[second]["active"]
    assert client.get(f"/api/shared/{first}/history", headers=AUTH).json()["turns"][0]["text"] == "안녕하세요"
    archived = client.post(f"/api/shared/{first}/archive", headers=AUTH).json()
    assert archived["status"] == "archived"
    assert first not in {s["id"] for s in client.get("/api/shared", headers=AUTH).json()["sessions"]}
    assert first in {s["id"] for s in client.get("/api/shared?include_archived=true", headers=AUTH).json()["sessions"]}


def test_resume_makes_an_open_session_active_again(tmp_path):
    client, _, _ = boot(tmp_path, FakeOllama())
    a = client.app.state.service.create_session().id  # an open session that is not active
    b = client.post("/api/shared", headers=AUTH).json()["session_id"]
    assert client.post(f"/api/shared/{a}/resume", headers=AUTH).json()["active"] is True
    assert client.get("/api/shared/active", headers=AUTH).json() == {"session_id": a}
    assert client.get(f"/api/shared/{b}", headers=AUTH).json()["status"] == "active"  # resuming does not end b


def test_voice_turns_are_upserted_by_segment_and_never_duplicated(tmp_path):
    db = SessionDB(tmp_path / "s.db")
    store = SessionStore(5, 600, db=db)
    service = ConversationService(store, make_settings(max_turns_per_session=50))
    s = service.new_session()
    bridge = VoiceBridge(service)

    async def scenario():
        for voice_sid in ("voice-session-aaaa", "voice-session-bbbb"):  # a reconnect: utterance ids start again
            bridge.attach(s.id, voice_sid, False)
            await bridge.on_final(UtteranceEvent(session_id=voice_sid, utterance_id="utt_0001", text=f"{voice_sid} 첫 발화",
                                                 audio_start_ms=0, audio_end_ms=900))
        await bridge.on_revision(SpeakerRevisionEvent(session_id="voice-session-bbbb", utterance_id="utt_0001", previous_speaker="unknown",
                                                      previous_status="unknown", speaker="unknown", status="unknown"))

    asyncio.run(scenario())
    _, rows = db.load_session(s.id)
    assert [r["segment_id"] for r in rows] == [segment_id("voice-session-aaaa", "utt_0001"), segment_id("voice-session-bbbb", "utt_0001")]
    assert [json.loads(r["doc"])["end_ms"] for r in rows] == [900, 900]
    s.touch()  # saving again changes nothing
    assert len(db.load_session(s.id)[1]) == 2


def test_device_pairing_persists_and_is_revocable(tmp_path):
    client, _, db = boot(tmp_path, FakeOllama())
    assert client.post("/api/devices/pairing").status_code == 401  # only the operator makes codes
    code = client.post("/api/devices/pairing", headers=AUTH).json()["code"]
    paired = client.post("/api/devices/pair", json={"code": code, "label": "아영 폰"}).json()
    phone = {"Authorization": f"Bearer {paired['device_token']}"}
    assert client.get("/api/shared/active", headers=phone).status_code == 200
    assert client.post("/api/devices/pair", json={"code": code}).status_code == 404  # single use
    assert all(paired["device_token"] not in json.dumps(d) for d in db.devices())  # only a hash is stored
    db.close()
    client2, _, _ = boot(tmp_path, FakeOllama())
    assert client2.get("/api/shared/active", headers=phone).status_code == 200  # survives a restart
    client2.delete(f"/api/devices/{paired['device_id']}", headers=AUTH)
    assert client2.get("/api/shared/active", headers=phone).status_code == 401


def test_wrong_pairing_codes_are_rate_limited(tmp_path):
    client, _, _ = boot(tmp_path, FakeOllama())
    code = client.post("/api/devices/pairing", headers=AUTH).json()["code"]
    wrong = f"{(int(code) + 1) % 1_000_000:06d}"
    for _ in range(20):
        assert client.post("/api/devices/pair", json={"code": wrong}).status_code == 404
    assert client.post("/api/devices/pair", json={"code": code}).status_code == 429


# ---------- the person's answers about their interests ----------


def _slot_with_demo_a(lib, client):
    slot = lib.create("A 실제")["id"]
    demo = demo_personas()["demo_a"]
    model = demo.model()  # persona ids ("s_demo_a_1") -> the format real builds produce ("i_" + 8 hex)
    model = model.model_copy(update={"interests": [i.model_copy(update={"interest_id": f"i_{n:08x}"}) for n, i in enumerate(model.interests)]})
    UserModelStore(lib.store(slot).dir).save(model, list(demo._evidence.values()))
    client.post(f"/api/profiles/{slot}/activate", headers=AUTH)
    return slot


def test_validation_is_stored_and_rejected_interests_never_reach_the_recommender(tmp_path):
    fake = FakeOllama(QUIET)
    client, lib, db = boot(tmp_path, fake)
    slot = _slot_with_demo_a(lib, client)
    model = client.get("/api/usermodel", headers=AUTH).json()["model"]
    ids = {i["canonical_name"]: i["interest_id"] for i in model["interests"]}
    rev0 = model["revision"]
    r = client.patch(f"/api/usermodel/interests/{ids['러닝']}", json={"validation": "rejected"}, headers=AUTH)
    assert r.status_code == 200
    client.patch(f"/api/usermodel/interests/{ids['여행']}", json={"validation": "unsure"}, headers=AUTH)
    m = client.get("/api/usermodel", headers=AUTH).json()["model"]
    by = {i["canonical_name"]: i for i in m["interests"]}
    assert by["러닝"]["validation"] == "rejected" and by["여행"]["validation"] == "unsure" and not by["여행"]["user_confirmed"]
    assert m["revision"] == rev0 + 2
    db.close()

    client, lib, _ = boot(tmp_path, fake)  # answers survive a restart
    by = {i["canonical_name"]: i for i in client.get("/api/usermodel", headers=AUTH).json()["model"]["interests"]}
    assert by["러닝"]["validation"] == "rejected"
    sid = client.post("/api/shared", headers=AUTH).json()["session_id"]
    client.put(f"/api/shared/{sid}/participants/A", json={"kind": "profile", "ref": slot}, headers=AUTH)
    fake.responses = [QUIET, QUIET, QUIET, QUIET]
    for sp, text in CONVERSATION:  # running and travel are both mentioned
        client.post(f"/api/shared/{sid}/turns", json={"speaker": sp, "text": text}, headers=AUTH)
    fake.responses = [llm([("여행지 아침 러닝", "bridging", [5], "A:" + ids["러닝"]), ("오사카 여행", "deepening", [4], "A:" + ids["여행"])])]
    body = client.post(f"/api/shared/{sid}/refresh", headers=AUTH).json()
    prompt = fake.requests[-1]["messages"][1]["content"]
    block = prompt.split("<user_interests>")[1] if "<user_interests>" in prompt else ""
    assert "러닝" not in block and "여행" in block  # rejected: never offered; unsure: still inferred, still usable
    cited = [(x["provenance"]["verified"]["interest"] or {}).get("name") for x in body["suggestions"]]
    assert "러닝" not in cited and "여행" in cited
    assert not any(i["name"] == "러닝" for i in body["participants"]["A"]["interests"])
    used = next(x for x in body["suggestions"] if (x["provenance"]["verified"]["interest"] or {}).get("name") == "여행")
    assert used["provenance"]["verified"]["interest"]["validation"] == "unsure"
    assert body["recommendation"]["model_versions"]["A"]["revision"] == rev0 + 2  # the model version that was used
    exp = client.get(f"/api/shared/{sid}/explanation/{used['id']}", headers=AUTH).json()
    assert exp["people"]["A"]["rejected"] == ["러닝"] and exp["used_interest"]["name"] == "여행"
    assert exp["used_interest"]["records"] and exp["model_versions"]["A"]["revision"] == rev0 + 2
    assert all(t["n"] in (4, 5) for t in exp["conversation"])

    # changing one's mind: "clear" removes the answer; confirming raises confidence to the floor
    client.patch(f"/api/usermodel/interests/{ids['러닝']}", json={"validation": "clear"}, headers=AUTH)
    client.patch(f"/api/usermodel/interests/{ids['여행']}", json={"validation": "confirmed"}, headers=AUTH)
    by = {i["canonical_name"]: i for i in client.get("/api/usermodel", headers=AUTH).json()["model"]["interests"]}
    assert by["러닝"]["validation"] is None and by["여행"]["validation"] == "confirmed" and by["여행"]["user_confirmed"]
    # a past recommendation is still explained with what it used then
    exp = client.get(f"/api/shared/{sid}/explanation/{used['id']}", headers=AUTH).json()
    assert exp["model_versions"]["A"]["revision"] == rev0 + 2 and exp["people"]["A"]["revision_now"] == rev0 + 4
    assert exp["used_interest"]["validation"] == "unsure" and exp["used_interest"]["validation_now"] == "confirmed"


def test_explain_focus_is_shared_and_stored(tmp_path):
    fake = FakeOllama(PAIR_OUT)
    client, _, _ = boot(tmp_path, fake)
    sid = client.post("/api/shared", headers=AUTH).json()["session_id"]
    client.put(f"/api/shared/{sid}/participants/A", json={"kind": "demo", "ref": "demo_a"}, headers=AUTH)
    body = talk(client, sid, headers=AUTH, fake=fake)
    target = body["suggestions"][0]["id"]
    assert client.post(f"/api/shared/{sid}/explain", json={"suggestion_id": target}, headers=AUTH).json()["explain_focus"] == target
    assert client.get(f"/api/shared/{sid}?viewer=operator", headers=AUTH).json()["explain_focus"] == target
    assert client.post(f"/api/shared/{sid}/explain", json={"suggestion_id": "0" * 10}, headers=AUTH).status_code == 404
    assert os.path.exists(tmp_path / "data" / "topicflow.db")
