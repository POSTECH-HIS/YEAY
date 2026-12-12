"""Operator login with an ID and password (app/login.py, /api/auth/*, operator sessions in chat/devices.py)."""

from fastapi.testclient import TestClient

from app.chat.db import SessionDB
from app.chat.service import ConversationService
from app.chat.session_store import SessionStore
from app.login import OperatorLogin, _set_env_keys, hash_password, verify_password
from app.main import create_app
from tests.conftest import make_settings
from tests.test_recommendation import FakeOllama, make_recommender
from tests.test_shared import AUTH, TOKEN

USER, PASSWORD = "operator", "correct horse battery"
HASH = hash_password(PASSWORD)


def boot(tmp_path, *, username=USER, password_hash=HASH, token=TOKEN):
    settings = make_settings(profile_dir=tmp_path, access_token=token, login_username=username,
                             login_password_hash=password_hash)
    rec = make_recommender(FakeOllama())
    db = SessionDB(tmp_path / "data" / "topicflow.db")
    service = ConversationService(SessionStore(5, 600, db=db), settings, rec)
    return TestClient(create_app(settings, service, rec.client.health), raise_server_exceptions=False)


def login(client, username=USER, password=PASSWORD):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_password_hash_roundtrip_and_salt():
    assert verify_password(PASSWORD, HASH)
    assert not verify_password("wrong", HASH)
    assert hash_password(PASSWORD) != HASH  # salted
    assert PASSWORD not in HASH
    assert not verify_password(PASSWORD, "garbage")
    assert not OperatorLogin(None, None).check(USER, PASSWORD)
    assert not OperatorLogin(USER, HASH).check("someone", PASSWORD)


def test_health_reports_login(tmp_path):
    assert boot(tmp_path).get("/api/health").json()["login_enabled"] is True
    assert boot(tmp_path, username=None).get("/api/health").json()["login_enabled"] is False
    assert boot(tmp_path, token=None).get("/api/health").json()["login_enabled"] is False


def test_login_gives_an_operator_session(tmp_path):
    client = boot(tmp_path)
    assert client.get("/api/shared").status_code == 401
    r = login(client)
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    assert token != TOKEN and r.json()["expires_at"] > 0
    assert client.post("/api/shared", headers=bearer(token)).status_code in (200, 201)
    assert client.get("/api/mobile/me", headers=bearer(token)).json()["role"] == "operator"
    # operator logins are not phones: the dashboard's device list stays phones only
    assert client.get("/api/devices", headers=AUTH).json()["devices"] == []


def test_wrong_login_and_rate_limit(tmp_path):
    client = boot(tmp_path)
    assert login(client, password="nope").status_code == 401
    assert login(client, username="nobody").status_code == 401
    for _ in range(8):
        login(client, password="nope")
    assert login(client).status_code == 429  # even the right password, until the window passes


def test_logout_ends_the_session(tmp_path):
    client = boot(tmp_path)
    token = login(client).json()["token"]
    assert client.post("/api/auth/logout", headers=bearer(token)).status_code == 204
    assert client.get("/api/shared", headers=bearer(token)).status_code == 401
    # the access token still works (scripts) and is unaffected by logout
    assert client.post("/api/auth/logout", headers=AUTH).status_code == 204
    assert client.get("/api/shared", headers=AUTH).status_code == 200


def test_login_disabled_without_account(tmp_path):
    assert login(boot(tmp_path, username=None)).status_code == 404


def test_operator_login_opens_the_voice_socket_and_logout_closes_it(tmp_path):
    import json

    from tests.test_voice import START, make_client, make_service, receive_until

    voice = make_service(tmp_path, access_token=TOKEN, login_username=USER, login_password_hash=HASH)
    with make_client(tmp_path, voice) as client:
        token = login(client).json()["token"]
        with client.websocket_connect("/api/voice/ws") as ws:
            ws.send_text(json.dumps({**START, "token": token}))
            receive_until(ws, "session.ready")
        assert client.post("/api/auth/logout", headers=bearer(token)).status_code == 204
        with client.websocket_connect("/api/voice/ws") as ws:
            ws.send_text(json.dumps({**START, "token": token}))
            err = ws.receive_json()
            assert err["type"] == "session.error" and err["code"] == "unauthorized"


def test_env_writer_replaces_only_its_keys(tmp_path):
    env = tmp_path / ".env"
    env.write_text("A=1\n# TOPICFLOW_LOGIN_USERNAME=commented\nTOPICFLOW_LOGIN_USERNAME=old\n")
    _set_env_keys(env, {"TOPICFLOW_LOGIN_USERNAME": "new", "TOPICFLOW_LOGIN_PASSWORD_HASH": "h"})
    assert env.read_text() == ("A=1\n# TOPICFLOW_LOGIN_USERNAME=commented\nTOPICFLOW_LOGIN_USERNAME=new\n"
                               "TOPICFLOW_LOGIN_PASSWORD_HASH=h\n")
    assert oct(env.stat().st_mode & 0o777) == "0o600"


def test_parallel_wrong_logins_share_the_limit(tmp_path, monkeypatch):
    """Attempts are counted before the slow password check: a burst of parallel guesses cannot all pass the limit
    (before 2026-12-12 every request that arrived before the first failure was recorded got a guess)."""
    import asyncio
    import threading
    import time

    import httpx

    from app import login as login_mod

    client = boot(tmp_path)
    checks = []
    lock = threading.Lock()

    def slow_check(self, username, password):
        with lock:
            checks.append(1)
        time.sleep(0.2)
        return False

    monkeypatch.setattr(login_mod.OperatorLogin, "check", slow_check)

    async def burst():
        transport = httpx.ASGITransport(app=client.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            return await asyncio.gather(*(c.post("/api/auth/login", json={"username": USER, "password": "nope"})
                                          for _ in range(25)))

    codes = [r.status_code for r in asyncio.run(burst())]
    assert len(checks) == 10 and codes.count(401) == 10 and codes.count(429) == 15


def test_successful_login_does_not_use_up_an_attempt(tmp_path):
    client = boot(tmp_path)
    for _ in range(9):
        assert login(client, password="nope").status_code == 401
    for _ in range(3):
        assert login(client).status_code == 200  # the right password still works at 9 failures
    assert login(client, password="nope").status_code == 401
    assert login(client).status_code == 429
