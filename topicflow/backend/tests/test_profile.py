"""Profile slots (one per person) with their User Models, the access token, and v1 data migration.
The User Model build itself is tested in test_usermodel.py (mocked LLM)."""

import asyncio
import json
import time

import pytest
from fastapi.testclient import TestClient

from app.chat.service import ConversationService
from app.chat.session_store import SessionStore
from app.main import create_app
from app.profile.service import ProfileService
from app.profile.store import ProfileLibrary
from app.usermodel.pipeline import UserModelBuilder
from app.usermodel.service import Busy, UserModelService
from tests.conftest import make_settings
from tests.test_usermodel import FakeClient, extract

TOKEN = "test-token-123"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def make_app(tmp_path, token: str | None = TOKEN, builder=None):
    settings = make_settings(access_token=token, profile_dir=tmp_path / "data", profile_max_upload_bytes=200_000)
    lib = ProfileLibrary(settings.profile_dir)
    um = UserModelService(lib, (builder or UserModelBuilder(FakeClient())) if token else None)
    profiles = ProfileService(lib, enabled=token is not None, before_delete=um.cancel_slot)
    service = ConversationService(SessionStore(5, 60), settings)
    app = create_app(settings, service, None, profiles=profiles, usermodel=um)
    return TestClient(app, raise_server_exceptions=False), profiles, um


def wait_done(client) -> dict:
    for _ in range(300):
        body = client.get("/api/usermodel", headers=AUTH).json()
        if body["job"]["status"] != "running":
            return body
        time.sleep(0.01)
    raise AssertionError("user model job did not finish")


def test_profile_disabled_without_access_token(tmp_path):
    client, _, _ = make_app(tmp_path, token=None)
    assert client.get("/api/health").json()["profile_enabled"] is False
    assert client.get("/api/profile").json()["enabled"] is False
    r = client.post("/api/usermodel/import", content=json.dumps(extract()))
    assert r.status_code == 403 and r.json()["detail"] == "profile_disabled"
    assert client.post("/api/profiles", json={"name": "A"}).status_code == 403
    assert not (tmp_path / "data").exists()


def test_token_required_for_all_api_routes_except_health(tmp_path):
    client, _, _ = make_app(tmp_path)
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/health").json()["auth_required"] is True
    for method, path in [("GET", "/api/profile"), ("POST", "/api/shared"), ("GET", "/api/shared/options"), ("GET", "/api/usermodel"),
                         ("DELETE", "/api/usermodel"), ("GET", "/api/voice/status"), ("GET", "/api/oauth/youtube/status")]:
        assert client.request(method, path).status_code == 401, path
        assert client.request(method, path, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.post("/api/shared", headers=AUTH).status_code == 201


def test_v1_profile_endpoints_are_gone(tmp_path):
    client, _, _ = make_app(tmp_path)
    assert client.post("/api/profile/import", content=b"{}", headers=AUTH).status_code in (404, 405)
    assert client.post("/api/profile/refresh", headers=AUTH).status_code in (404, 405)


def test_two_profiles_stored_separately_and_switchable(tmp_path):
    client, profiles, um = make_app(tmp_path)
    other = extract()
    other["watch"] = [{"title": "도쿄 야경 사진 찍기", "channel": "포토", "time": other["watch"][0]["time"]}]
    other["searches"], other["subscriptions"] = [], []
    with client:
        a = client.post("/api/profiles", json={"name": "사람 A"}, headers=AUTH)
        assert a.status_code == 201
        a_id = a.json()["active_id"]
        client.post("/api/usermodel/import", content=json.dumps(extract()), headers=AUTH)
        assert wait_done(client)["model"] is not None

        b = client.post("/api/profiles", json={"name": "사람 B"}, headers=AUTH).json()
        b_id = b["active_id"]
        assert b_id != a_id and client.get("/api/usermodel", headers=AUTH).json()["model"] is None  # new slot starts empty
        client.post("/api/usermodel/import", content=json.dumps(other), headers=AUTH)
        b_state = wait_done(client)
        assert {i["canonical_name"] for i in b_state["model"]["interests"]} <= {"일본 여행", "사진"}
        a_names = {i.canonical_name for i in um.model(a_id).interests}
        assert "러닝" in a_names  # A untouched

        # switching changes which User Model is used for recommendations
        r = client.post(f"/api/profiles/{a_id}/activate", headers=AUTH).json()
        assert r["active_id"] == a_id and {i.canonical_name for i in um.model().interests} == a_names
        assert {p["name"]: p["has_profile"] for p in r["profiles"]} == {"사람 A": True, "사람 B": True}
        assert um.active_name() == "사람 A"

        assert client.patch(f"/api/profiles/{b_id}", json={"name": "  친구\n B "}, headers=AUTH).json()["profiles"][1]["name"] == "친구 B"
        assert client.post("/api/profiles/deadbeef/activate", headers=AUTH).status_code == 404
        # The client normalises ".." away (-> /api/x/activate): it never reaches a profile route. 404 without the
        # built frontend, 405 from the static mount when frontend/dist exists.
        assert client.post("/api/profiles/../x/activate", headers=AUTH).status_code in (404, 405)
        assert client.post("/api/profiles", json={"name": ""}, headers=AUTH).status_code == 422

        # deleting a non-active profile keeps the active one and removes its database
        r = client.delete(f"/api/profiles/{b_id}", headers=AUTH).json()
        assert r["active_id"] == a_id and [p["id"] for p in r["profiles"]] == [a_id]
        assert not (tmp_path / "data" / "profiles" / b_id).exists()


def test_job_belongs_to_the_profile_it_was_started_for(tmp_path):
    started, release = asyncio.Event(), asyncio.Event()

    class SlowBuilder(UserModelBuilder):
        async def build(self, evidence, progress=None, now=None, rejected=None):
            started.set()
            await release.wait()
            return await super().build(evidence, progress, now, rejected)

    lib = ProfileLibrary(tmp_path / "data")
    um = UserModelService(lib, SlowBuilder(FakeClient()))

    async def scenario():
        a = lib.create("A")["id"]
        um.import_upload(extract())
        await started.wait()
        b = lib.create("B")["id"]  # switch while A is building
        assert um.state()["job"]["status"] == "idle"  # the job belongs to A, not the active B
        assert [s["building"] for s in um.state()["profiles"]] == [True, False]
        with pytest.raises(Busy):
            um.import_upload(extract())
        release.set()
        await um.wait()
        assert um.model(a) is not None and um.model(b) is None

    asyncio.run(scenario())


def test_deleting_a_slot_cancels_its_build(tmp_path):
    started = asyncio.Event()

    class Hanging(UserModelBuilder):
        async def build(self, evidence, progress=None, now=None, rejected=None):
            started.set()
            await asyncio.sleep(3600)

    lib = ProfileLibrary(tmp_path / "data")
    um = UserModelService(lib, Hanging(FakeClient()))
    profiles = ProfileService(lib, enabled=True, before_delete=um.cancel_slot)

    async def scenario():
        a = lib.create("A")["id"]
        um.import_upload(extract())
        await started.wait()
        await profiles.delete_slot(a)
        assert um.job.status == "idle" and not (tmp_path / "data" / "profiles" / a).exists()

    asyncio.run(scenario())


def test_v1_extract_can_be_rebuilt_into_a_user_model(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "youtube_extract.json").write_text(json.dumps(extract()))  # single-profile v1 layout
    lib = ProfileLibrary(data)
    [slot] = lib.slots()
    assert slot["name"] == "기본 프로필" and lib.active_id() == slot["id"]
    um = UserModelService(lib, UserModelBuilder(FakeClient()))

    async def scenario():
        assert um.state()["legacy_extract"] is True
        um.rebuild()
        await um.wait()

    asyncio.run(scenario())
    assert um.model() is not None and um.model().interests
