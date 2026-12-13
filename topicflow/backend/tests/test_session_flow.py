"""Profile first, then talk (user decision 2026-12-12): "새 세션" binds the two people's profiles (the pair used last,
remembered across restarts, or the pair chosen in the same step); voice enrollment is optional and uses the people's
names; a voice can be named later on the dashboard; the suggestion model is chosen with the session (2026-12-13)."""

import json
import time

from fastapi.testclient import TestClient

from app.chat.participants import Participant, default_participants
from app.chat.service import ConversationService
from app.chat.session_store import SessionStore
from app.chat.voice_bridge import VoiceBridge
from app.main import create_app
from app.topics.recommender import TopicRecommendationService
from tests.conftest import make_settings
from tests.persona_support import seed
from tests.test_llm_router import reply, router
from tests.test_persistence import boot
from tests.test_recommendation import GOOD, FakeOllama
from tests.test_shared import AUTH, CONVERSATION, PAIR_OUT, prompt_of
from tests.test_voice_bridge import run, utt


def names(s: dict) -> dict:
    return {sp: (p["kind"], p["label"]) for sp, p in s["participants"].items()}


def test_new_session_binds_the_pair_used_last_even_after_a_restart(tmp_path):
    client, lib, _ = boot(tmp_path, FakeOllama(PAIR_OUT))
    ay, ye = seed(lib, "persona_a"), seed(lib, "persona_b")
    first = client.post("/api/shared", headers=AUTH).json()
    assert {p["kind"] for p in first["participants"].values()} == {"none"}  # nothing remembered yet: nothing guessed
    sid = first["session_id"]
    client.put(f"/api/shared/{sid}/participants/A", json={"kind": "profile", "ref": ay}, headers=AUTH)
    client.put(f"/api/shared/{sid}/participants/B", json={"kind": "profile", "ref": ye}, headers=AUTH)
    assert client.get("/api/shared/options", headers=AUTH).json()["last_pair"] == {"A": ay, "B": ye}

    second = client.post("/api/shared", headers=AUTH).json()  # no re-binding per session
    assert second["session_id"] != sid
    assert {sp: p["ref"] for sp, p in second["participants"].items()} == {"A": ay, "B": ye}
    assert second["live_status"] == "ready"

    client2, _, _ = boot(tmp_path, FakeOllama(PAIR_OUT))  # a backend restart: the pair is still remembered
    third = client2.post("/api/shared", headers=AUTH).json()
    assert {sp: p["ref"] for sp, p in third["participants"].items()} == {"A": ay, "B": ye}


def test_the_pair_can_be_changed_in_the_new_session_step_and_fewer_profiles_still_start(tmp_path):
    client, lib, _ = boot(tmp_path, FakeOllama(PAIR_OUT))
    ay, ye = seed(lib, "persona_a"), seed(lib, "persona_b")
    s = client.post("/api/shared", json={"A": ye, "B": ay}, headers=AUTH).json()  # swapped in the same step
    assert {sp: p["ref"] for sp, p in s["participants"].items()} == {"A": ye, "B": ay}
    s = client.post("/api/shared", json={"B": None}, headers=AUTH).json()  # A: as last time; B: talk only
    assert {sp: p["ref"] for sp, p in s["participants"].items()} == {"A": ye, "B": None}
    assert client.post("/api/shared", json={"A": "nope"}, headers=AUTH).status_code == 404
    assert client.post("/api/shared", json={"C": ay}, headers=AUTH).status_code == 422

    lone, lib2, _ = boot(tmp_path / "one", FakeOllama(PAIR_OUT))  # only one profile exists: the session starts anyway
    only = seed(lib2, "persona_a")
    s = lone.post("/api/shared", json={"A": only}, headers=AUTH)
    assert s.status_code == 201 and s.json()["participants"]["B"]["kind"] == "none"


def test_a_deleted_profile_is_not_bound_again(tmp_path):
    client, lib, _ = boot(tmp_path, FakeOllama(PAIR_OUT))
    ay, ye = seed(lib, "persona_a"), seed(lib, "persona_b")
    client.post("/api/shared", json={"A": ay, "B": ye}, headers=AUTH)
    assert client.delete(f"/api/profiles/{ye}", headers=AUTH).status_code == 200
    s = client.post("/api/shared", headers=AUTH).json()
    assert {sp: p["ref"] for sp, p in s["participants"].items()} == {"A": ay, "B": None}


def bridge_with_names(diarization=True):
    service = ConversationService(SessionStore(5, 600), make_settings(max_turns_per_session=50, max_turn_chars=200))
    s = service.create_session()
    s.participants = default_participants()
    s.participants["A"] = Participant(speaker="A", kind="imported", ref="slot-a", label="AY")
    s.participants["B"] = Participant(speaker="B", kind="imported", ref="slot-b", label="YE")
    bridge = VoiceBridge(service)
    bridge.attach(s.id, "voice-session-1", diarization)
    return service, s, bridge


def test_enrollment_calls_people_by_their_profile_names():
    _, s, bridge = bridge_with_names()
    bridge.start_enrollment(s.id, "A")
    assert bridge.state(s.id)["enrollment"]["message"] == "AY님, 몇 초 동안 편하게 말해 주세요."
    run(bridge.on_final(utt("A", ms=2000)))
    assert bridge.state(s.id)["enrollment"]["message"] == "AY님의 목소리를 등록했어요 (목소리 1)."
    bridge.start_enrollment(s.id, "B")
    run(bridge.on_final(utt("A", ms=2000)))  # the same voice again
    msg = bridge.state(s.id)["enrollment"]["message"]
    assert "이미 AY님으로" in msg and "YE님이 말해 주세요" in msg and "다시 등록" in msg  # both causes, and the way out
    bridge.reset_enrollment(s.id)
    assert bridge.state(s.id)["enrollment"]["mapping"] == {}


def test_talk_starts_without_enrollment_and_a_voice_can_be_named_later():
    _, s, bridge = bridge_with_names()
    run(bridge.on_final(utt("A", "첫 번째 목소리예요")))
    run(bridge.on_final(utt("B", "두 번째 목소리예요")))
    run(bridge.on_final(utt("A", "다시 첫 번째예요")))
    assert [t.speaker for t in s.turns] == ["U", "U", "U"] and bridge.state(s.id)["voices"] == ["1", "2"]
    st = bridge.assign_voice(s.id, "1", "B")  # "목소리 1은 YE예요": voice 1 is never assumed to be A
    assert st["enrollment"]["mapping"] == {"1": "B"} and st["enrollment"]["message"] == "목소리 1: YE님으로 정했어요."
    assert [t.speaker for t in s.turns] == ["B", "U", "B"]  # that voice's earlier turns take the letter
    bridge.assign_voice(s.id, "2", "B")  # B is now voice 2: voice 1 is nobody again (no person has two voices)
    assert bridge.state(s.id)["enrollment"]["mapping"] == {"2": "B"}
    run(bridge.on_final(utt("B", "이제 B예요")))
    assert s.turns[-1].speaker == "B"
    _, s2, off = bridge_with_names(diarization=False)
    assert off.assign_voice(s2.id, "1", "A") == {"error": "diarization_off"}


def test_unenrolled_turns_still_get_recommendations_from_both_profiles(tmp_path):
    fake = FakeOllama(PAIR_OUT)
    client, lib, _ = boot(tmp_path, fake)
    ay, ye = seed(lib, "persona_a"), seed(lib, "persona_b")
    sid = client.post("/api/shared", json={"A": ay, "B": ye}, headers=AUTH).json()["session_id"]
    service = client.app.state.service
    for _, text in CONVERSATION:  # nobody enrolled: every turn is "U"
        service.append_turn(sid, "U", text, "asr", {"speaker_reason": "not_enrolled"})
    s = client.post(f"/api/shared/{sid}/refresh", headers=AUTH).json()
    rec = s["recommendation"]
    assert rec["personalization"] != "no_profile" and rec["pair_state"] == "shared"
    prompt = prompt_of(fake)
    items = [json.loads(x) for x in prompt.split("<user_interests>\n")[1].split("\n</user_interests>")[0].splitlines()]
    assert {i["owner"] for i in items} == {"A", "B"}


def flow_app(tmp_path, configured=True):
    r, sdk, local = router(reply(GOOD), reply(GOOD), choice="local", configured=configured)
    settings = make_settings(profile_dir=tmp_path, max_turns_per_session=50, max_turn_chars=200)
    service = ConversationService(SessionStore(5, 600, db=r.db), settings, TopicRecommendationService(r, 12, 0))
    return TestClient(create_app(settings, service, local.health)), r, service, sdk, local


def test_the_suggestion_model_is_chosen_with_the_new_session_and_kept_for_the_next(tmp_path):
    # user decision 2026-12-13: chosen in the "새 세션" step (default: the one used last), not switched while talking
    client, r, service, _, _ = flow_app(tmp_path)
    first = client.post("/api/shared", json={"llm": "claude-haiku"}).json()["session_id"]
    assert r.choice() == "claude-haiku"
    assert [e["detail"] for e in service.store.db.events(first) if e["kind"] == "llm"] == ["claude-haiku"]
    second = client.post("/api/shared").json()["session_id"]  # left out: the model used last
    assert r.choice() == "claude-haiku" and [e["detail"] for e in service.store.db.events(second) if e["kind"] == "llm"] == ["claude-haiku"]
    # refused before anything changes: no new session, the model untouched
    assert client.post("/api/shared", json={"llm": "gpt-x"}).json()["detail"] == "unknown_choice"
    assert client.post("/api/shared", json={"llm": "BAD MODEL"}).status_code == 422
    assert service.store.active_id() == second and r.choice() == "claude-haiku"


def test_without_a_claude_key_only_the_local_model_can_start_a_session(tmp_path):
    client, r, service, _, _ = flow_app(tmp_path, configured=False)
    res = client.post("/api/shared", json={"llm": "claude-sonnet"})
    assert res.status_code == 409 and res.json()["detail"] == "claude_not_configured"
    assert service.store.active_id() is None and r.choice() == "local"
    assert client.post("/api/shared", json={"llm": "local"}).status_code == 201


def test_resuming_a_session_brings_back_its_own_model(tmp_path):
    client, r, _, _, _ = flow_app(tmp_path)
    sid = client.post("/api/shared", json={"llm": "local"}).json()["session_id"]
    r.set_choice("claude-sonnet")  # changed meanwhile (e.g. through the API)
    assert client.post(f"/api/shared/{sid}/resume").status_code == 200  # "이어가기" on an open session
    assert r.choice() == "local"


def test_changing_the_model_mid_conversation_starts_no_extra_round(tmp_path):
    # the dashboard no longer offers the switch while talking; the API call still only sets the model
    client, r, service, sdk, local = flow_app(tmp_path)
    with client:
        sid = client.post("/api/shared", json={"llm": "local"}).json()["session_id"]
        for speaker, text in CONVERSATION:
            service.append_turn(sid, speaker, text, "text")
        calls = len(sdk.messages.calls) + len(local.requests)
        assert client.put("/api/llm", json={"choice": "claude-haiku"}).status_code == 200
        time.sleep(0.2)
        client.get("/api/health")
        assert len(sdk.messages.calls) + len(local.requests) == calls
