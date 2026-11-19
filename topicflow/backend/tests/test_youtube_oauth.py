"""YouTube OAuth (youtube/oauth.py, collect.py, routes.py) against a mocked Google: PKCE + state, minimal scope, token
storage, data collection into the right slot (account records -> interest profiler), refresh, quota / empty data,
disconnect (+ erase), no tokens in logs, and LIVE / CACHED / IMPORTED labelling."""

import json
import os
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from app.chat.participants import slot_kind
from app.chat.service import ConversationService
from app.chat.session_store import SessionStore
from app.main import create_app
from app.profile.service import ProfileService
from app.profile.store import ProfileLibrary
from app.usermodel.service import UserModelService
from app.youtube.oauth import SCOPE, ClientConfig, OAuthService, TokenStore
from tests.conftest import make_settings
from tests.profiler_support import fake_engine

TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}
CLIENT = ClientConfig("cid.apps.googleusercontent.com", "s3cr3t-value", "installed", "postech-404-yeay", ("http://localhost",))
REDIRECT = "http://localhost:8000/api/oauth/youtube/callback"

VID = "dQw4w9WgXcQ"
CH = "UC" + "a" * 22


class FakeGoogle:
    def __init__(self, person: str = "A"):
        self.person = person
        self.calls: list[str] = []
        self.token_requests: list[dict] = []
        self.refresh_ok = True
        self.quota = False
        self.empty = False
        self.revoke_status: int | None = 200  # None: the revoke request fails at the network level
        self.revoked: list[str] = []

    @property
    def word(self) -> str:  # a topic word the fake profiler model recognizes (tests/profiler_support.EXPLICIT_INTEREST)
        return "러닝" if self.person == "A" else "사진"

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        self.calls.append(url.path)
        if url.host == "oauth2.googleapis.com" and url.path == "/token":
            form = dict(parse_qs(request.content.decode()))
            form = {k: v[0] for k, v in form.items()}
            self.token_requests.append(form)
            if form["grant_type"] == "refresh_token" and not self.refresh_ok:
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(200, json={"access_token": f"at-{self.person}-{len(self.token_requests)}", "expires_in": 3600,
                                             "refresh_token": "rt-" + self.person if form["grant_type"] == "authorization_code" else None,
                                             "scope": SCOPE, "token_type": "Bearer"})
        if url.path == "/revoke":
            if self.revoke_status is None:
                raise httpx.ConnectError("unreachable", request=request)
            if self.revoke_status == 200:
                self.revoked.append(parse_qs(request.content.decode())["token"][0])
            return httpx.Response(self.revoke_status, json={} if self.revoke_status == 200 else {"error": "invalid_token"})
        assert request.headers["Authorization"].startswith("Bearer at-")
        q = dict(url.params)
        if self.quota and not url.path.endswith("/channels"):
            return httpx.Response(403, json={"error": {"errors": [{"reason": "quotaExceeded"}]}})
        if self.empty and not url.path.endswith("/channels"):
            return httpx.Response(200, json={"items": []})
        if url.path.endswith("/channels"):
            return httpx.Response(200, json={"items": [{"id": CH, "snippet": {"title": f"{self.person}의 채널"}}]})
        if url.path.endswith("/subscriptions"):
            return httpx.Response(200, json={"kind": "youtube#subscriptionListResponse", "items": [
                {"snippet": {"title": "런닝랩" if self.person == "A" else "포토스쿨", "resourceId": {"channelId": "UC" + "b" * 22},
                             "publishedAt": "2026-01-01T00:00:00Z"}}]})
        if url.path.endswith("/videos"):
            assert q["myRating"] == "like"
            if "pageToken" not in q:
                return httpx.Response(200, json={"items": [{"id": VID, "snippet": {"title": f"{self.person} {self.word} 좋아요 영상 1", "channelId": CH,
                                                                                  "channelTitle": "채널", "tags": ["러닝", "마라톤"]},
                                                           "topicDetails": {"topicCategories": ["https://en.wikipedia.org/wiki/Running"]}}],
                                                 "nextPageToken": "p2"})
            return httpx.Response(200, json={"items": [{"id": "abcdefghijk", "snippet": {"title": f"{self.person} {self.word} 좋아요 영상 2"}}]})
        if url.path.endswith("/playlists"):
            return httpx.Response(200, json={"items": [{"id": "PL1", "snippet": {"title": "내 목록"}}]})
        if url.path.endswith("/playlistItems"):
            return httpx.Response(200, json={"items": [{"snippet": {"title": f"{self.person} {self.word} 재생목록 영상", "resourceId": {"videoId": "zyxwvutsrqp"}}}]})
        return httpx.Response(404)


def app_with(tmp_path, google: FakeGoogle):
    settings = make_settings(profile_dir=tmp_path, access_token=TOKEN)
    lib = ProfileLibrary(tmp_path)
    um = UserModelService(lib, fake_engine())
    oauth = OAuthService(CLIENT, REDIRECT, transport=httpx.MockTransport(google.handler))
    service = ConversationService(SessionStore(5, 600), settings)
    app = create_app(settings, service, None, profiles=ProfileService(lib, enabled=True), usermodel=um, oauth=oauth)
    client = TestClient(app, raise_server_exceptions=False)
    client.__enter__()  # keep the app's event loop running between requests: builds run in the background
    return client, lib, um, oauth


def connect(client, name="A 계정"):
    r = client.post("/api/oauth/youtube/start", json={"name": name, "return_to": "#operator"}, headers=AUTH)
    assert r.status_code == 200, r.text
    url = urlparse(r.json()["auth_url"])
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    return r.json()["slot_id"], q


def wait_built(um, slot, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        if um.job.status != "running" and um.model(slot) is not None:
            return um.model(slot)
        time.sleep(0.05)
    raise AssertionError("model not built")


def test_config_never_exposes_the_secret(tmp_path):
    client, *_ = app_with(tmp_path, FakeGoogle())
    c = client.get("/api/oauth/youtube/config", headers=AUTH).json()
    assert c["configured"] and c["redirect_ok"] and c["scope"] == SCOPE and c["client_type"] == "installed"
    assert "s3cr3t" not in json.dumps(c) and "watch_history" in c["not_available"]


def test_start_builds_a_pkce_consent_url_bound_to_a_new_slot(tmp_path):
    client, lib, *_ = app_with(tmp_path, FakeGoogle())
    slot, q = connect(client)
    assert slot in {s["id"] for s in lib.slots()}
    assert q["scope"] == SCOPE and q["access_type"] == "offline" and q["code_challenge_method"] == "S256"
    assert q["redirect_uri"] == REDIRECT and q["client_id"] == CLIENT.client_id and "client_secret" not in q
    assert "include_granted_scopes" not in q  # only youtube.readonly, no scopes granted to the client earlier
    assert client.post("/api/oauth/youtube/start", json={"name": "x"}).status_code == 401  # app token still required


def test_callback_exchanges_stores_token_privately_and_collects_into_that_slot(tmp_path):
    google = FakeGoogle("A")
    client, lib, um, _ = app_with(tmp_path, google)
    slot, q = connect(client)
    r = client.get(f"/api/oauth/youtube/callback?state={q['state']}&code=authcode", follow_redirects=False)  # no app token: browser redirect
    assert r.status_code == 303 and r.headers["location"] == "/#operator?oauth=connected"
    ex = google.token_requests[0]
    assert ex["grant_type"] == "authorization_code" and ex["code_verifier"] and ex["redirect_uri"] == REDIRECT
    path = TokenStore(lib.store(slot).dir).path
    assert path.is_file() and oct(os.stat(path).st_mode & 0o777) == "0o600"
    model = wait_built(um, slot)
    assert [i.canonical_name for i in model.interests] == ["러닝"] and model.build.engine == "profiler-v1"
    records = um.store(slot).account_records()  # inputs of the interest profiler
    assert {e.source_type for e in records} == {"subscription", "liked_video", "playlist_item"}
    assert all(e.collected_via == "oauth" and e.collected_at for e in records)
    liked = next(e for e in records if e.source_id == VID)
    assert liked.tags == ["러닝", "마라톤"] and liked.topic_categories == ["Running"]  # extracted signals kept
    ev = um.store(slot).evidence(model.interests[0].evidence_ids)  # the interest's evidence = the records it cites
    assert ev and {e.kind for e in ev} <= {"liked", "saved", "subscription"} and all(e.collected_via == "oauth" for e in ev)
    st = client.get("/api/oauth/youtube/status", headers=AUTH).json()["slots"][0]
    assert st["connected"] and st["channel_title"] == "A의 채널" and st["last_sync"]["counts"]["liked_video"] == 2
    assert "rt-" not in json.dumps(st) and "at-" not in json.dumps(st)  # tokens never leave the server
    assert slot_kind(um, slot)[0] == "live"
    # the state is single-use
    again = client.get(f"/api/oauth/youtube/callback?state={q['state']}&code=authcode", follow_redirects=False)
    assert "invalid_state" in again.headers["location"]


def test_two_people_connect_into_separate_slots(tmp_path):
    ga = FakeGoogle("A")
    client, lib, um, oauth = app_with(tmp_path, ga)
    a, qa = connect(client, "A")
    client.get(f"/api/oauth/youtube/callback?state={qa['state']}&code=c1", follow_redirects=False)
    wait_built(um, a)
    ga.person = "B"  # the second person signs in with their own account
    b, qb = connect(client, "B")
    client.get(f"/api/oauth/youtube/callback?state={qb['state']}&code=c2", follow_redirects=False)
    wait_built(um, b)
    ta, tb = (um.store(s).account_records() for s in (a, b))
    assert all(e.title.startswith("A ") or e.source_type == "subscription" for e in ta)
    assert all(e.title.startswith("B ") or e.source_type == "subscription" for e in tb)
    assert {e.title for e in ta}.isdisjoint({e.title for e in tb})
    assert TokenStore(lib.store(a).dir).load()["refresh_token"] == "rt-A"
    assert TokenStore(lib.store(b).dir).load()["refresh_token"] == "rt-B"


def test_denied_or_unknown_state_never_stores_anything(tmp_path):
    client, lib, *_ = app_with(tmp_path, FakeGoogle())
    slot, q = connect(client)
    r = client.get(f"/api/oauth/youtube/callback?state={q['state']}&error=access_denied", follow_redirects=False)
    assert r.headers["location"].endswith("oauth=denied") and not TokenStore(lib.store(slot).dir).path.exists()
    r = client.get("/api/oauth/youtube/callback?state=forged&code=x", follow_redirects=False)
    assert r.headers["location"].endswith("oauth=invalid_state")


def test_refresh_and_disconnect_make_the_data_cached(tmp_path):
    google = FakeGoogle("A")
    client, lib, um, _ = app_with(tmp_path, google)
    slot, q = connect(client)
    client.get(f"/api/oauth/youtube/callback?state={q['state']}&code=c", follow_redirects=False)
    wait_built(um, slot)
    store = TokenStore(lib.store(slot).dir)
    tok = store.load()
    tok["expires_at"] = 0
    store.save(tok)
    r = client.post(f"/api/oauth/youtube/{slot}/sync", headers=AUTH).json()
    assert r["result"]["status"] == "ok" and google.token_requests[-1]["grant_type"] == "refresh_token"
    google.refresh_ok = False
    tok = store.load()
    tok["expires_at"] = 0
    store.save(tok)
    r = client.post(f"/api/oauth/youtube/{slot}/sync", headers=AUTH).json()
    assert r["result"] == {**r["result"], "status": "error", "error": "reconnect_required"}
    client.delete(f"/api/oauth/youtube/{slot}", headers=AUTH)
    assert "/revoke" in google.calls and not store.path.exists()
    assert slot_kind(um, slot)[0] == "cached" and um.model(slot) is not None  # collected data kept, labelled CACHED


def test_takeout_import_is_labelled_imported(tmp_path):
    from tests.profiler_support import takeout_zip
    client, lib, um, _ = app_with(tmp_path, FakeGoogle())
    r = client.post("/api/usermodel/takeout", content=takeout_zip(), headers=AUTH)
    assert r.status_code == 202
    slot = lib.active_id()
    wait_built(um, slot)
    assert {e.collected_via for e in um.store(slot).evidence()} == {"takeout"}
    assert slot_kind(um, slot) == ("imported", {"takeout": 19})


def test_takeout_and_account_together_then_disconnect_with_erase(tmp_path):
    from tests.profiler_support import takeout_zip
    google = FakeGoogle("A")
    client, lib, um, _ = app_with(tmp_path, google)
    slot, q = connect(client)
    client.get(f"/api/oauth/youtube/callback?state={q['state']}&code=c", follow_redirects=False)
    wait_built(um, slot)
    client.post(f"/api/profiles/{slot}/activate", headers=AUTH)
    assert client.post("/api/usermodel/takeout", content=takeout_zip(), headers=AUTH).status_code == 202
    model = wait_built(um, slot)
    while um.job.status == "running":
        time.sleep(0.05)
    model = um.model(slot)
    names = {i.canonical_name for i in model.interests}
    assert {"러닝", "일본 여행", "에스파"} <= names and model.build.account_records == 4 and model.build.watch_events == 19
    assert slot_kind(um, slot)[0] == "live"
    r = client.delete(f"/api/oauth/youtube/{slot}?erase=true", headers=AUTH).json()
    assert r["connected"] is False and r["erased"] == "rebuilt"
    while um.job.status == "running":
        time.sleep(0.05)
    assert um.store(slot).account_records() == [] and um.model(slot).build.account_records == 0
    assert slot_kind(um, slot)[0] == "imported"
    # erase without a watch history left: the model built from the account goes too
    slot2, q2 = connect(client, "B")
    client.get(f"/api/oauth/youtube/callback?state={q2['state']}&code=c2", follow_redirects=False)
    wait_built(um, slot2)
    assert client.delete(f"/api/oauth/youtube/{slot2}?erase=true", headers=AUTH).json()["erased"] == "deleted"
    assert um.model(slot2) is None and not um.store(slot2).path.exists()


def test_quota_and_empty_data_are_reported_without_breaking_anything(tmp_path):
    google = FakeGoogle("A")
    google.quota = True
    client, lib, um, _ = app_with(tmp_path, google)
    slot, q = connect(client)
    client.get(f"/api/oauth/youtube/callback?state={q['state']}&code=c", follow_redirects=False)
    for _ in range(100):
        st = client.get("/api/oauth/youtube/status", headers=AUTH).json()["slots"][0]
        if st.get("last_sync"):
            break
        time.sleep(0.05)
    assert st["last_sync"]["status"] == "error" and st["last_sync"]["error"] == "quota_exceeded" and um.model(slot) is None
    google.quota, google.empty = False, True
    r = client.post(f"/api/oauth/youtube/{slot}/sync", headers=AUTH).json()
    assert r["result"]["status"] == "empty" and um.model(slot) is None
    assert client.get("/api/health").status_code == 200  # the rest of the app is unaffected


def test_tokens_never_appear_in_logs(tmp_path, caplog):
    google = FakeGoogle("A")
    client, lib, um, _ = app_with(tmp_path, google)
    with caplog.at_level("DEBUG"):
        slot, q = connect(client)
        client.get(f"/api/oauth/youtube/callback?state={q['state']}&code=authcode", follow_redirects=False)
        wait_built(um, slot)
        client.post(f"/api/oauth/youtube/{slot}/sync", headers=AUTH)
        client.delete(f"/api/oauth/youtube/{slot}", headers=AUTH)
    # what the server writes: its own loggers (python -m app turns the access log off and silences httpx/httpx2,
    # whose request lines - here the test client's - would contain the callback's ?code=&state=)
    text = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("topicflow"))
    assert "youtube sync ok" in text
    for secret in ("at-A", "rt-A", "s3cr3t", "authcode", q["state"], q["code_challenge"]):
        assert secret not in text, secret
    assert "러닝 좋아요" not in text  # no record titles either


def test_deleting_a_slot_revokes_its_token(tmp_path):
    google = FakeGoogle("A")
    client, lib, um, _ = app_with(tmp_path, google)
    slot, q = connect(client)
    client.get(f"/api/oauth/youtube/callback?state={q['state']}&code=c", follow_redirects=False)
    wait_built(um, slot)
    assert client.delete(f"/api/profiles/{slot}", headers=AUTH).status_code == 200
    assert "/revoke" in google.calls and not lib.store(slot).dir.exists()



@pytest.mark.parametrize("answer,expected", [(200, "revoked"), (400, "already_invalid"), (503, "failed"), (None, "failed")])
def test_google_revocation_is_reported_separately_from_local_deletion(tmp_path, answer, expected):
    """A deleted local token never claims a revoked grant: Google's answer is reported as it is."""
    google = FakeGoogle("A")
    client, lib, um, _ = app_with(tmp_path, google)
    slot, q = connect(client)
    client.get(f"/api/oauth/youtube/callback?state={q['state']}&code=c", follow_redirects=False)
    wait_built(um, slot)
    store = TokenStore(lib.store(slot).dir)
    google.revoke_status = answer
    r = client.delete(f"/api/oauth/youtube/{slot}", headers=AUTH).json()
    assert r["local_token_deleted"] is True and not store.path.exists() and r["connected"] is False
    assert r["google_revocation"] == expected
    assert google.revoked == (["rt-A"] if answer == 200 else [])  # the refresh token (the long-lived grant) is revoked
    # the deleted token is not used again: a sync now needs a new connection
    assert client.post(f"/api/oauth/youtube/{slot}/sync", headers=AUTH).json()["result"]["error"] == "not_connected"


@pytest.mark.parametrize("answer,expected", [(200, "revoked"), (None, "failed")])
def test_profile_deletion_reports_google_revocation_and_deletes_everything_locally(tmp_path, answer, expected):
    google = FakeGoogle("A")
    client, lib, um, _ = app_with(tmp_path, google)
    slot, q = connect(client)
    client.get(f"/api/oauth/youtube/callback?state={q['state']}&code=c", follow_redirects=False)
    wait_built(um, slot)
    google.revoke_status = answer
    r = client.delete(f"/api/profiles/{slot}", headers=AUTH)
    assert r.status_code == 200 and r.json()["google_revocation"] == expected
    assert not lib.store(slot).dir.exists() and slot not in {s["id"] for s in r.json()["profiles"]}
    # a profile without a YouTube connection: nothing to revoke, and the response says so
    other = client.post("/api/profiles", json={"name": "B"}, headers=AUTH).json()["profiles"][-1]["id"]
    assert client.delete(f"/api/profiles/{other}", headers=AUTH).json()["google_revocation"] == "none"
