"""End to end through the API contract: a profile built by the interest profiler (fake local model) from a Takeout
upload, bound to participant A of a shared session -> retrieval -> recommendation prompt -> provenance / evidence /
Interest Map. Checks that the person's answers are applied (rejected and hidden interests never reach the prompt,
unanswered ones are usable), aliases connect, the profile revision is recorded, and a session without a profile
still gets conversation-only suggestions."""

import time

from fastapi.testclient import TestClient

from app.chat.service import ConversationService
from app.chat.session_store import SessionStore
from app.main import create_app
from app.profile.service import ProfileService
from app.profile.store import ProfileLibrary
from app.usermodel.service import UserModelService
from tests.conftest import make_settings
from tests.profiler_support import fake_engine, takeout_zip
from tests.test_recommendation import FakeOllama, make_recommender
from tests.test_shared import AUTH, QUIET, TOKEN, llm

TURNS = [
    ("A", "요즘 뭐 듣고 지내요?"),
    ("B", "저는 그냥 아무거나요. 노래 추천해 주세요."),
    ("A", "저는 aespa 노래 자주 들어요."),
    ("B", "아 저도 K-pop 좋아해요. 일본 여행 갔을 때도 들었어요."),
]


def boot(tmp_path, fake):
    settings = make_settings(profile_dir=tmp_path, access_token=TOKEN, max_turns_per_session=40)
    lib = ProfileLibrary(tmp_path)
    um = UserModelService(lib, fake_engine())
    rec = make_recommender(fake)
    service = ConversationService(SessionStore(5, 600), settings, rec)
    client = TestClient(create_app(settings, service, rec.client.health, profiles=ProfileService(lib, enabled=True), usermodel=um),
                        raise_server_exceptions=False)
    client.__enter__()
    return client, um


def built_profile(client, um) -> tuple[str, dict]:
    slot = client.post("/api/profiles", json={"name": "A"}, headers=AUTH).json()["active_id"]
    assert client.post("/api/usermodel/takeout", content=takeout_zip(), headers=AUTH).status_code == 202
    for _ in range(200):
        state = client.get("/api/usermodel", headers=AUTH).json()
        if state["job"]["status"] != "running" and state["model"]:
            break
        time.sleep(0.02)
    return slot, {i["canonical_name"]: i for i in state["model"]["interests"]}


def talk(client, sid, fake, final):
    fake.responses = [QUIET]
    for sp, text in TURNS:
        assert client.post(f"/api/shared/{sid}/turns", json={"speaker": sp, "text": text}, headers=AUTH).status_code == 200
    fake.responses = [final]
    return client.post(f"/api/shared/{sid}/refresh", headers=AUTH).json()


def interest_block(fake) -> str:
    prompt = fake.requests[-1]["messages"][1]["content"]
    return prompt.split("<user_interests>")[1].split("</user_interests>")[0] if "<user_interests>" in prompt else ""


def test_validated_profiler_profile_drives_personalized_suggestions(tmp_path):
    fake = FakeOllama(QUIET)
    client, um = boot(tmp_path, fake)
    slot, names = built_profile(client, um)
    esp, kpop, trip, iu = (names[n]["interest_id"] for n in ("에스파", "K-pop", "일본 여행", "IU"))
    client.patch(f"/api/usermodel/interests/{trip}", json={"validation": "rejected"}, headers=AUTH)  # 아니에요
    client.patch(f"/api/usermodel/interests/{iu}", json={"status": "disabled"}, headers=AUTH)  # 숨기기
    client.patch(f"/api/usermodel/interests/{esp}", json={"validation": "confirmed"}, headers=AUTH)  # 맞아요
    revision = client.get("/api/usermodel", headers=AUTH).json()["model"]["revision"]

    sid = client.post("/api/shared", headers=AUTH).json()["session_id"]
    r = client.put(f"/api/shared/{sid}/participants/A", json={"kind": "profile", "ref": slot}, headers=AUTH)
    assert r.status_code == 200 and r.json()["participants"]["A"]["kind"] == "imported"
    body = talk(client, sid, fake, llm([("에스파 신곡 이야기", "deepening", [3], "A:" + esp),
                                        ("좋아하는 K-pop 그룹", "bridging", [4], "A:" + kpop),
                                        ("일본 여행 코스", "transition", [4], "A:" + trip)]))
    import json
    items = {i["name"]: i for i in map(json.loads, filter(None, interest_block(fake).split("\n")))}
    assert items["에스파"]["connection"]["words"] == ["aespa"]  # matched through the alias the profiler merged
    assert "K-pop" in items  # unanswered: still inferred, still usable
    assert "일본 여행" not in items and "IU" not in items  # rejected / hidden: never offered ...
    assert trip not in interest_block(fake) and iu not in interest_block(fake)
    assert items["K-pop"]["related"] == ["에스파"]  # ... not even as a member of the K-pop roll-up
    used = {(s["provenance"]["verified"]["interest"] or {}).get("name"): s for s in body["suggestions"]}
    assert "일본 여행" not in used  # the model cited a rejected interest: the card loses it
    assert used["에스파"]["provenance"]["verified"]["interest"]["validation"] == "confirmed"
    assert used["K-pop"]["provenance"]["verified"]["interest"]["validation"] is None
    assert body["recommendation"]["model_versions"]["A"]["revision"] == revision
    assert not any(i["name"] in ("일본 여행", "IU") for i in body["participants"]["A"]["interests"])

    ev = client.get(f"/api/shared/{sid}/evidence/{used['에스파']['id']}", headers=AUTH).json()
    assert ev["data_source"] == "imported" and {r["source_type"] for r in ev["records"]} == {"watch_history", "music_history"}
    assert all(r["collected_via"] == "takeout" for r in ev["records"])
    m = client.get(f"/api/shared/{sid}/explanation/{used['에스파']['id']}", headers=AUTH).json()
    assert m["used_interest"]["name"] == "에스파" and m["people"]["A"]["revision_used"] == revision
    assert "일본 여행" in m["people"]["A"]["rejected"]


def test_no_profile_falls_back_to_conversation_only(tmp_path):
    fake = FakeOllama(QUIET)
    client, um = boot(tmp_path, fake)
    sid = client.post("/api/shared", headers=AUTH).json()["session_id"]
    body = talk(client, sid, fake, llm([("요즘 듣는 노래", "deepening", [3], "")]))
    assert body["suggestions"] and body["suggestions"][0]["provenance"]["verified"]["interest"] is None
    assert interest_block(fake) == ""
    assert body["participants"]["A"]["kind"] == "none"
