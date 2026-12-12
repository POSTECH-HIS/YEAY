"""Shared multi-device session with participants A/B. LLM mocked (FakeOllama)."""

import asyncio
import json

from fastapi.testclient import TestClient

from app.chat.participants import pair_connections
from app.chat.service import ConversationService
from app.chat.session_store import SessionStore
from app.main import create_app
from app.profile.service import ProfileService
from app.profile.store import ProfileLibrary
from tests.persona_support import bind as bind_persona, persona
from app.usermodel.service import UserModelService
from app.usermodel.store import UserModelStore
from tests.conftest import make_settings
from tests.test_recommendation import FakeOllama, make_recommender
from tests.profiler_support import fake_engine

TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}

CONVERSATION = [
    ("A", "요즘 학교생활 어때요?"),
    ("B", "과제가 많아서 바빠요."),
    ("A", "아 근데 이번 방학에 여행 가세요?"),
    ("B", "네 오사카 여행 가요."),
    ("A", "저는 여행 가면 아침에 러닝해요."),
]


def llm(candidates, current="여행 중 러닝"):
    return {"analysis": {"current_topic": current, "recent_topics": ["학교생활"], "entities": [{"text": "오사카", "kind": "place"}],
                         "expressed_interests": [], "direction": "여행 이야기", "open_threads": [], "common_ground": [], "opportunities": []},
            "should_suggest": True,
            "candidates": [{"topic": t, "type": ty, "interest_id": iid, "context_turns": turns} for t, ty, turns, iid in candidates]}


PAIR_OUT = llm([("여행지 아침 러닝", "bridging", [4, 5], "A:s_persona_a_1"), ("오사카 사진 명소", "transition", [4], "B:s_persona_b_1"),
                ("방학 계획", "deepening", [3, 99], "")])


def app_with(fake, tmp_path, token=None):
    settings = make_settings(profile_dir=tmp_path, access_token=token, max_turns_per_session=20)
    lib = ProfileLibrary(tmp_path)
    um = UserModelService(lib, fake_engine() if token else None)
    rec = make_recommender(fake)
    service = ConversationService(SessionStore(5, 600), settings, rec)
    profiles = ProfileService(lib, enabled=token is not None)
    return TestClient(create_app(settings, service, rec.client.health, profiles=profiles, usermodel=um), raise_server_exceptions=False), lib


QUIET = {**llm([]), "should_suggest": False}


def talk(client, sid, turns=CONVERSATION, headers=None, viewer="operator", fake=None):
    """Posts the turns while the model suggests nothing, then forces one round with the scripted output (so the
    suggestions under test come from the full conversation, not from an earlier round)."""
    scripted = list(fake.responses) if fake else None
    if fake:
        fake.responses = [QUIET]
    r = None
    for speaker, text in turns:
        r = client.post(f"/api/shared/{sid}/turns?viewer={viewer}", json={"speaker": speaker, "text": text}, headers=headers or {})
        assert r.status_code == 200, r.text
    if fake:
        fake.responses = scripted
        r = client.post(f"/api/shared/{sid}/refresh?viewer={viewer}", headers=headers or {})
        assert r.status_code == 200, r.text
    return r.json()


def prompt_of(fake) -> str:
    return "\n".join(m["content"] for m in fake.requests[-1]["messages"])


def test_options_without_connected_accounts_report_live_and_cached_unavailable(tmp_path):
    client, _ = app_with(FakeOllama(PAIR_OUT), tmp_path)
    o = client.get("/api/shared/options").json()
    assert o["kinds"]["live"]["available"] is False and "Google 계정" in o["kinds"]["live"]["note"]
    assert o["kinds"]["cached"]["available"] is False
    assert o["kinds"]["imported"]["available"] is False and o["imported_disabled_reason"]  # no token -> profiles off
    assert "demo" not in o and set(o["kinds"]) == {"live", "imported", "cached", "none"}  # no built-in personas


def test_unbound_participants_use_conversation_only_no_silent_fallback(tmp_path):
    fake = FakeOllama(llm([("방학 계획", "deepening", [3], ""), ("오사카 맛집", "transition", [4], "A:s_persona_a_1")]))
    client, lib = app_with(fake, tmp_path, TOKEN)
    # an active profile exists in the app, but the shared session must not use it unless bound
    slot = lib.create("실제 A")["id"]
    UserModelStore(lib.store(slot).dir).save(persona("persona_a")[0], [])
    sid = client.post("/api/shared", headers=AUTH).json()["session_id"]
    s = talk(client, sid, headers=AUTH, fake=fake)
    assert {p["kind"] for p in s["participants"].values()} == {"none"}
    assert "<user_interests>\n" not in prompt_of(fake)
    assert all(x["source"] == "context" for x in s["suggestions"])  # a cited interest that was not offered is stripped
    assert s["suggestions"] and all(x["provenance"]["verified"]["interest"] is None for x in s["suggestions"])


def test_pair_both_profiles_reach_the_prompt_tagged_and_unmixed(tmp_path):
    fake = FakeOllama(PAIR_OUT)
    client, lib = app_with(fake, tmp_path, TOKEN)
    sid = client.post("/api/shared", headers=AUTH).json()["session_id"]
    bind_persona(client, lib, sid, "A", "persona_a", AUTH)
    s = bind_persona(client, lib, sid, "B", "persona_b", AUTH).json()
    assert s["participants"]["A"]["kind"] == "imported" and s["participants"]["B"]["label"].startswith("테스트")
    assert [i["id"] for i in s["participants"]["A"]["interests"]][0].startswith("A:")
    assert any(c["kind"] == "same" and c["a_name"] == "여행" for c in s["pair"])
    assert any(c["kind"] == "bridge" and c["bridge"] == "여행지에서 달리기" for c in s["pair"])
    s = talk(client, sid, headers=AUTH, fake=fake)
    prompt = prompt_of(fake)
    items = [json.loads(line) for line in prompt.split("<user_interests>\n")[1].split("\n</user_interests>")[0].splitlines()]
    owners = {i["id"]: i["owner"] for i in items}
    assert all(iid.startswith(f"{o}:") for iid, o in owners.items()) and set(owners.values()) == {"A", "B"}
    assert "두 사람의 관심사" in prompt
    run = next(x for x in s["suggestions"] if x["topic"] == "여행지 아침 러닝")
    interest = run["provenance"]["verified"]["interest"]
    assert interest["participant"] == "A" and interest["name"] == "러닝" and interest["data_source"] == "imported"
    assert "A의 YouTube 관심사" in run["explanation"] and "DEMO" not in run["explanation"]
    photo = next(x for x in s["suggestions"] if x["topic"] == "오사카 사진 명소")
    assert photo["provenance"]["verified"]["interest"]["participant"] == "B"


def test_provenance_separates_model_claims_from_verified_facts(tmp_path):
    fake = FakeOllama(PAIR_OUT)
    client, _ = app_with(fake, tmp_path)
    sid = client.post("/api/shared").json()["session_id"]
    s = talk(client, sid, fake=fake)
    plan = next(x for x in s["suggestions"] if x["topic"] == "방학 계획")
    p = plan["provenance"]
    assert p["model_generated"]["cited_turns"] == [3, 99]
    assert [t["n"] for t in p["verified"]["conversation"]] == [3] and "turn 99" in p["unverified_claims"]
    assert p["verified"]["conversation"][0]["text"] == CONVERSATION[2][1] and p["generated_at"]
    assert s["recommendation"]["generated_at"]


def test_changing_a_profile_changes_the_recommendation_input(tmp_path):
    fake = FakeOllama(PAIR_OUT)
    client, lib = app_with(fake, tmp_path, TOKEN)
    sid = client.post("/api/shared", headers=AUTH).json()["session_id"]
    bind_persona(client, lib, sid, "A", "persona_a", AUTH)
    bind_persona(client, lib, sid, "B", "persona_b", AUTH)
    talk(client, sid, headers=AUTH, fake=fake)
    assert '"B:' in prompt_of(fake)
    n = len(fake.requests)
    s = client.put(f"/api/shared/{sid}/participants/B", json={"kind": "none"}, headers=AUTH).json()
    assert len(fake.requests) == n + 1  # re-run right away with the new data
    assert '"B:' not in prompt_of(fake) and '"A:' in prompt_of(fake)
    assert not s["pair"]
    assert all((x["provenance"]["verified"]["interest"] or {}).get("participant") != "B" for x in s["suggestions"])
    # personalization off: no interests at all, and no interest-based card stays on screen (even on a "repeat" round)
    off = client.post(f"/api/shared/{sid}/personalization", json={"on": False}, headers=AUTH).json()
    assert "<user_interests>\n" not in prompt_of(fake)
    assert all(x["provenance"]["verified"]["interest"] is None for x in off["suggestions"])


def test_conversation_change_reaches_the_prompt(tmp_path):
    fake = FakeOllama(PAIR_OUT)
    client, _ = app_with(fake, tmp_path)
    sid = client.post("/api/shared").json()["session_id"]
    talk(client, sid, fake=fake)
    talk(client, sid, [("B", "사실 요즘 사진에 빠졌어요.")], fake=fake)
    client.post(f"/api/shared/{sid}/refresh")
    assert "사진에 빠졌어요" in prompt_of(fake)


def test_imported_profiles_stay_separate_and_private_interests_are_not_named_on_the_shared_phone(tmp_path):
    fake = FakeOllama(PAIR_OUT)
    client, lib = app_with(fake, tmp_path, TOKEN)
    a = lib.create("A 실제")["id"]
    b = lib.create("B 실제")["id"]
    ma, mb = persona("persona_a")[0], persona("persona_b")[0]
    ma = ma.model_copy(update={"interests": [i.model_copy(update={"visibility": "shareable"}) if i.canonical_name == "러닝" else i
                                             for i in ma.interests]})  # A allows 러닝 to be shown
    UserModelStore(lib.store(a).dir).save(ma, persona("persona_a")[1])
    UserModelStore(lib.store(b).dir).save(mb, persona("persona_b")[1])
    opts = client.get("/api/shared/options", headers=AUTH).json()
    assert {p["id"] for p in opts["profiles"]} == {a, b} and opts["kinds"]["imported"]["available"]
    sid = client.post("/api/shared", headers=AUTH).json()["session_id"]
    client.put(f"/api/shared/{sid}/participants/A", json={"kind": "imported", "ref": a}, headers=AUTH)
    client.put(f"/api/shared/{sid}/participants/B", json={"kind": "imported", "ref": b}, headers=AUTH)
    talk(client, sid, headers=AUTH, fake=fake)
    op = client.get(f"/api/shared/{sid}?viewer=operator", headers=AUTH).json()
    photo = next(x for x in op["suggestions"] if x["topic"] == "오사카 사진 명소")
    assert photo["provenance"]["verified"]["interest"]["name"] == "사진"
    assert photo["provenance"]["verified"]["interest"]["data_source"] == "imported"
    phone = client.get(f"/api/shared/{sid}?viewer=phone", headers=AUTH).json()
    hidden = next(x for x in phone["suggestions"] if x["topic"] == "오사카 사진 명소")  # B's private interest
    assert hidden["provenance"]["verified"]["interest"]["redacted"] is True and hidden["provenance"]["verified"]["interest"]["name"] is None
    assert "사진" not in hidden["explanation"]
    assert phone["participants"]["B"]["interests"] == [] and phone["participants"]["B"]["interest_count"] == 3
    assert {i["name"] for i in phone["participants"]["A"]["interests"]} == {"러닝"}  # only the shareable one
    assert len(op["participants"]["B"]["interests"]) == 3
    shown = next(x for x in phone["suggestions"] if x["topic"] == "여행지 아침 러닝")
    assert shown["provenance"]["verified"]["interest"]["name"] == "러닝"  # shareable stays visible
    # ... but its link to B's private interest does not name that interest on the phone (the operator still sees it)
    # ... but nothing about B's private interest it links to reaches the phone: no name, no bridge label, not even the
    # kind of link (a "same" link next to A's named interest would name B's) — the operator still sees it
    assert shown["provenance"]["verified"]["interest"]["partner_link"] is None
    # the pair list on the phone: only rows whose two interests are both shareable (none here: B shares nothing)
    assert phone["pair"] == [] and "여행" not in json.dumps(phone["pair"], ensure_ascii=False)
    assert any(c["kind"] == "bridge" and c["bridge"] for c in op["pair"]) and any(c["kind"] == "same" for c in op["pair"])
    op_shown = next(x for x in op["suggestions"] if x["topic"] == "여행지 아침 러닝")
    assert op_shown["provenance"]["verified"]["interest"]["partner_link"]["partner_interest"] == "여행"
    assert client.get(f"/api/shared/{sid}?viewer=A", headers=AUTH).status_code == 422  # no per-person viewer anymore


def test_active_session_and_event_stream_share_one_session_state(tmp_path, monkeypatch):
    from app.chat import routes as pair_routes
    monkeypatch.setattr(pair_routes, "STREAM_KEEPALIVE_S", 0.05)
    monkeypatch.setattr(pair_routes, "STREAM_MAX_S", 0.5)  # the stream must end by itself (reconnect by the client)
    client, _ = app_with(FakeOllama(PAIR_OUT), tmp_path)
    assert client.get("/api/shared/active").json() == {"session_id": None}  # never created implicitly
    sid = client.post("/api/shared").json()["session_id"]
    assert client.get("/api/shared/active").json() == {"session_id": sid}  # every device opens the same session
    talk(client, sid, CONVERSATION[:2], viewer="phone")
    with client.stream("GET", f"/api/shared/{sid}/events?viewer=operator") as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        lines = list(r.iter_lines())
    data = [line for line in lines if line.startswith("data:")]
    state = json.loads(data[0][5:])
    assert [t["text"] for t in state["turns"]] == [t for _, t in CONVERSATION[:2]] and state["version"] >= 2
    assert state["active"] is True and state["live_status"] == "paused"
    with client.stream("GET", f"/api/shared/{sid}/events?viewer=operator&since={state['version']}") as r:
        resumed = [line for line in r.iter_lines() if line.startswith("data:")]
    assert resumed == []  # a reconnect with the last version gets nothing it already has


def test_session_version_wakes_waiters():
    store = SessionStore(2, 60)
    s = store.create()

    async def scenario():
        waiter = asyncio.create_task(s.wait_change(s.version, 5))
        await asyncio.sleep(0)
        s.touch()
        return await waiter, await s.wait_change(s.version, 0.01)

    assert asyncio.run(scenario()) == (True, False)


def test_pair_connections_from_stored_data_only():
    a, b = persona("persona_a")[0], persona("persona_b")[0]
    kinds = {(c["a_name"], c["b_name"]): c["kind"] for c in pair_connections(a, b)}
    assert kinds[("여행", "여행")] == "same" and kinds[("러닝", "여행")] == "bridge" and kinds[("러닝", "사진")] == "category"
    assert pair_connections(a, None) == []


def test_voice_attach_and_enrollment_routes_reject_unknown_or_unattached(tmp_path):
    client, _ = app_with(FakeOllama(PAIR_OUT), tmp_path)
    sid = client.post("/api/shared").json()["session_id"]
    assert client.post(f"/api/shared/{sid}/voice", json={"voice_session_id": "nonexistent123"}).json()["detail"] == "voice_session_not_found"
    r = client.post(f"/api/shared/{sid}/enroll", json={"participant": "A"})
    assert r.status_code == 409 and r.json()["detail"] == "voice_not_attached"
    s = client.get(f"/api/shared/{sid}").json()
    assert s["voice"]["attached"] is False
    # typed turns (operator script) still need an explicit A/B; "U" only comes from automatic attribution
    assert client.post(f"/api/shared/{sid}/turns", json={"speaker": "U", "text": "안녕"}).status_code == 422
