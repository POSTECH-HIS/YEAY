"""QR join of a phone to one session and role-based access (chat/devices.py, app/access.py, middleware).

Covers the verification list of the QR feature at the API level: QR generation, joining the same session, phone view,
state sync, reload / restart restore, expiry, reuse, invalid tokens, mobile blocked from operator APIs and the operator
stream, revocation (API, stream), history kept. The voice socket side is in test_voice.py."""

import json
import sqlite3
import time

from fastapi.routing import APIRoute

from app.access import mobile_decision
from app.chat.db import SessionDB
from app.chat.devices import MOBILE, Principal
from tests.test_persistence import boot
from tests.test_recommendation import FakeOllama
from tests.test_shared import AUTH


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def setup(tmp_path):
    client, _, db = boot(tmp_path, FakeOllama())
    sid = client.post("/api/shared", headers=AUTH).json()["session_id"]
    return client, db, sid


def join(client, sid, label="아영 폰"):
    qr = client.post(f"/api/shared/{sid}/join-token", headers=AUTH).json()
    r = client.post("/api/mobile/join", json={"token": qr["join_token"], "label": label})
    assert r.status_code == 200, r.text
    return qr, r.json()


async def asgi_stream(app, path: str, token: str, during=None, timeout: float = 4.0) -> list[str]:
    """Drives one streaming GET at the ASGI level (the TestClient buffers whole bodies): returns the received lines;
    `during(lines)` runs once after the first snapshot arrived, while the stream is still open."""
    import asyncio

    raw, path_only, query = [], path.split("?")[0], (path.split("?") + [""])[1]
    first = asyncio.Event()
    disconnect = asyncio.Event()

    async def receive():
        await disconnect.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.body":
            raw.append(message.get("body", b"").decode())
            if "data:" in "".join(raw):
                first.set()
            if not message.get("more_body"):
                first.set()

    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "http",
             "path": path_only, "raw_path": path_only.encode(), "query_string": query.encode(), "root_path": "",
             "headers": [(b"host", b"testserver"), (b"authorization", f"Bearer {token}".encode())],
             "client": ("127.0.0.1", 1), "server": ("testserver", 80)}
    task = asyncio.create_task(app(scope, receive, send))
    await asyncio.wait_for(first.wait(), timeout)
    if during is not None:
        result = during("".join(raw).splitlines())
        if asyncio.iscoroutine(result):
            await result
    try:
        await asyncio.wait_for(asyncio.shield(task), timeout)
    finally:
        disconnect.set()
        await task
    return "".join(raw).splitlines()


def session_count(client) -> int:
    return len(client.get("/api/shared?include_archived=true", headers=AUTH).json()["sessions"])


# ---------------------------------------------------------------- 1-4: QR generation, join, same session


def test_qr_join_token_is_operator_only_and_never_changes_or_creates_sessions(tmp_path):
    client, db, sid = setup(tmp_path)
    assert client.post(f"/api/shared/{sid}/join-token").status_code == 401
    qr = client.post(f"/api/shared/{sid}/join-token", headers=AUTH).json()
    assert len(qr["join_token"]) >= 43 and qr["code"].isdigit() and len(qr["code"]) == 6  # 32 random bytes
    assert qr["expires_in_s"] == 300 and qr["join_path"] == f"/#join={qr['join_token']}"
    assert client.get("/api/shared/active", headers=AUTH).json() == {"session_id": sid}
    assert session_count(client) == 1
    # only hashes are stored
    with sqlite3.connect(db.path) as con:
        dump = "\n".join(con.iterdump())
    assert qr["join_token"] not in dump and f"'{qr['code']}'" not in dump
    # a phone may not make join tokens for others
    _, phone = join(client, sid)
    assert client.post(f"/api/shared/{sid}/join-token", headers=bearer(phone["device_token"])).status_code == 403


def test_phone_joins_the_scanned_session_not_the_active_one(tmp_path):
    client, _, first = setup(tmp_path)
    other = client.app.state.service.create_session().id  # an open session that is not active
    _, phone = join(client, other)
    me = client.get("/api/mobile/me", headers=bearer(phone["device_token"])).json()
    assert me["role"] == MOBILE and me["session_id"] == other and me["session_status"] == "active"
    assert client.get("/api/shared/active", headers=AUTH).json() == {"session_id": first}  # unchanged
    assert phone["device_token"] and phone["session_id"] == other


def test_phone_gets_the_phone_view_of_the_same_session_state(tmp_path):
    client, _, sid = setup(tmp_path)
    _, phone = join(client, sid)
    h = bearer(phone["device_token"])
    client.post(f"/api/shared/{sid}/turns", json={"speaker": "A", "text": "안녕하세요"}, headers=AUTH)
    seen = client.get(f"/api/shared/{sid}", headers=h).json()  # no viewer given -> phone view (not the default operator)
    assert [t["text"] for t in seen["turns"]] == ["안녕하세요"]
    assert seen["mobile"] is None and seen["traces"] is None  # no device list, no debug data for phones
    assert client.get(f"/api/shared/{sid}?viewer=operator", headers=h).json()["detail"] == "forbidden_view"
    op = client.get(f"/api/shared/{sid}?viewer=operator", headers=AUTH).json()
    assert [d["id"] for d in op["mobile"]] == [phone["device_id"]] and op["mobile"][0]["label"] == "아영 폰"


def test_fallback_code_joins_like_the_qr_token_and_uses_up_both(tmp_path):
    client, _, sid = setup(tmp_path)
    qr = client.post(f"/api/shared/{sid}/join-token", headers=AUTH).json()
    r = client.post("/api/mobile/join", json={"code": qr["code"]})
    assert r.status_code == 200 and r.json()["session_id"] == sid
    assert client.post("/api/mobile/join", json={"token": qr["join_token"]}).json()["detail"] == "join_used"
    assert client.post("/api/mobile/join", json={"code": qr["code"]}).status_code == 404
    assert client.post("/api/mobile/join", json={"code": qr["code"], "token": qr["join_token"]}).status_code == 422


# ---------------------------------------------------------------- 5: live sync and connection state


def test_event_stream_syncs_the_phone_and_shows_it_online_on_the_dashboard(tmp_path, monkeypatch):
    import asyncio

    from app.chat import routes
    monkeypatch.setattr(routes, "STREAM_KEEPALIVE_S", 0.05)
    monkeypatch.setattr(routes, "STREAM_MAX_S", 0.5)
    client, _, sid = setup(tmp_path)
    _, phone = join(client, sid)
    client.post(f"/api/shared/{sid}/turns", json={"speaker": "B", "text": "오늘 날씨 좋네요"}, headers=AUTH)
    store, devices = client.app.state.service.store, client.app.state.devices
    seen: dict = {}

    def during(_lines):
        seen["online"] = devices.for_session(sid)[0]["online"]
        seen["version"] = store.get(sid).version

    lines = asyncio.run(asgi_stream(client.app, f"/api/shared/{sid}/events", phone["device_token"], during))
    states = [json.loads(x[5:]) for x in lines if x.startswith("data:")]
    assert [t["text"] for t in states[0]["turns"]] == ["오늘 날씨 좋네요"] and states[0]["mobile"] is None
    assert seen["online"] is True  # the dashboard sees the phone connected while its stream is open
    assert client.get(f"/api/shared/{sid}", headers=AUTH).json()["mobile"][0]["online"] is False  # closed again
    h = bearer(phone["device_token"])
    assert client.get(f"/api/shared/{sid}/events?viewer=operator", headers=h).status_code == 403  # operator channel


# ---------------------------------------------------------------- 6, 14: reload and restart restore


def test_reload_and_backend_restart_restore_the_phone_to_the_same_session(tmp_path):
    client, db, sid = setup(tmp_path)
    client.post(f"/api/shared/{sid}/turns", json={"speaker": "A", "text": "어제 영화 봤어요"}, headers=AUTH)
    _, phone = join(client, sid)
    h = bearer(phone["device_token"])
    for _ in range(3):  # reloads: same token, same session, nothing created
        assert client.get("/api/mobile/me", headers=h).json()["session_id"] == sid
        client.get(f"/api/shared/{sid}", headers=h)
    assert session_count(client) == 1
    pending = client.post(f"/api/shared/{sid}/join-token", headers=AUTH).json()  # a QR on screen during the restart
    db.close()

    client2, _, _ = boot(tmp_path, FakeOllama())
    assert client2.get("/api/mobile/me", headers=h).json()["session_id"] == sid
    assert [t["text"] for t in client2.get(f"/api/shared/{sid}", headers=h).json()["turns"]] == ["어제 영화 봤어요"]
    assert client2.get("/api/shared/active", headers=AUTH).json() == {"session_id": sid}
    assert client2.post("/api/mobile/join", json={"token": pending["join_token"]}).status_code == 200  # still valid once
    assert session_count(client2) == 1


# ---------------------------------------------------------------- 7-9: expiry, reuse, invalid


def test_expired_qr_is_refused_and_a_new_one_works(tmp_path):
    client, _, sid = setup(tmp_path)
    devices = client.app.state.devices
    now = [time.time()]
    devices._clock = lambda: now[0]
    qr = client.post(f"/api/shared/{sid}/join-token", headers=AUTH).json()
    now[0] += 301
    r = client.post("/api/mobile/join", json={"token": qr["join_token"]})
    assert r.status_code == 410 and r.json()["detail"] == "join_expired"
    again = client.post(f"/api/shared/{sid}/join-token", headers=AUTH).json()
    assert client.post("/api/mobile/join", json={"token": again["join_token"]}).status_code == 200


def test_used_or_replaced_qr_cannot_join_again(tmp_path):
    client, _, sid = setup(tmp_path)
    qr, _ = join(client, sid)
    r = client.post("/api/mobile/join", json={"token": qr["join_token"]})
    assert r.status_code == 409 and r.json()["detail"] == "join_used"
    old = client.post(f"/api/shared/{sid}/join-token", headers=AUTH).json()
    new = client.post(f"/api/shared/{sid}/join-token", headers=AUTH).json()  # "QR 재생성"
    assert client.post("/api/mobile/join", json={"token": old["join_token"]}).json()["detail"] == "join_invalid"
    client.delete(f"/api/shared/{sid}/join-token", headers=AUTH)  # modal closed: the QR on screen stops working
    assert client.post("/api/mobile/join", json={"token": new["join_token"]}).json()["detail"] == "join_invalid"


def test_wrong_tokens_are_refused_and_rate_limited(tmp_path):
    client, _, sid = setup(tmp_path)
    qr = client.post(f"/api/shared/{sid}/join-token", headers=AUTH).json()
    assert client.post("/api/mobile/join", json={"token": "x" * 43}).json()["detail"] == "join_invalid"
    assert client.post("/api/mobile/join", json={"token": "bad token!"}).status_code == 422
    for _ in range(19):
        assert client.post("/api/mobile/join", json={"token": "y" * 43}).status_code == 404
    assert client.post("/api/mobile/join", json={"token": qr["join_token"]}).status_code == 429


def test_no_join_for_an_ended_session(tmp_path):
    client, _, sid = setup(tmp_path)
    qr = client.post(f"/api/shared/{sid}/join-token", headers=AUTH).json()
    client.post(f"/api/shared/{sid}/end", headers=AUTH)
    assert client.post("/api/mobile/join", json={"token": qr["join_token"]}).json()["detail"] == "join_session_ended"
    assert client.post(f"/api/shared/{sid}/join-token", headers=AUTH).status_code == 409


def test_join_tokens_need_an_access_token(tmp_path):
    client, _, _ = boot(tmp_path, FakeOllama(), token=None)
    sid = client.post("/api/shared").json()["session_id"]
    assert client.post(f"/api/shared/{sid}/join-token").json()["detail"] == "auth_not_configured"


# ---------------------------------------------------------------- 10-11: role checks on every route


def _concrete(path: str, sid: str) -> str:
    return (path.replace("{session_id}", sid).replace("{suggestion_id}", "a" * 10).replace("{device_id}", "a" * 12)
            .replace("{speaker}", "A").replace("{slot_id}", "slot1").replace("{profile_id}", "slot1")
            .replace("{interest_id}", "i1"))


def test_mobile_is_refused_on_every_route_outside_its_allowlist(tmp_path):
    client, _, sid = setup(tmp_path)
    _, phone = join(client, sid)
    h = bearer(phone["device_token"])
    p = Principal(MOBILE, phone["device_id"], "x", sid)
    public = {"/api/health", "/api/oauth/youtube/callback", "/api/mobile/join", "/api/auth/login"}
    checked = 0
    for route in client.app.routes:
        if not isinstance(route, APIRoute) or not route.path.startswith("/api/") or route.path in public:
            continue
        for method in route.methods - {"HEAD", "OPTIONS"}:
            path = _concrete(route.path, sid)
            if mobile_decision(p, method, path) == "allow":
                continue
            r = client.request(method, path, headers=h, json={})
            assert r.status_code == 403, (method, path, r.status_code)
            checked += 1
    assert checked >= 30  # sessions list/create/end/erase, participants, profiles, usermodel, oauth, devices, ...
    for path in ("/api/shared", "/api/shared/active", "/api/devices", "/api/usermodel", "/api/profiles"):
        assert client.get(path, headers=h).status_code == 403


def test_mobile_cannot_touch_another_session(tmp_path):
    client, _, sid = setup(tmp_path)
    other = client.app.state.service.create_session().id
    _, phone = join(client, sid)
    h = bearer(phone["device_token"])
    for method, path in (("GET", f"/api/shared/{other}"), ("GET", f"/api/shared/{other}/events"),
                         ("GET", f"/api/shared/{other}/history"), ("POST", f"/api/shared/{other}/voice")):
        r = client.request(method, path, headers=h, json={})
        assert r.status_code == 403 and r.json()["detail"] == "other_session"


def test_phone_paired_before_roles_must_scan_again(tmp_path):
    client, db, sid = setup(tmp_path)
    db.add_device("bbbbbbbbbbbb", "legacy-phone-token-0123456789", "옛 폰")  # no session: joined with the old 6-digit flow
    h = bearer("legacy-phone-token-0123456789")
    assert client.get("/api/mobile/me", headers=h).json()["session_id"] is None
    assert client.get(f"/api/shared/{sid}", headers=h).json()["detail"] == "rejoin_required"
    assert client.get("/api/shared/active", headers=h).status_code == 403


def test_version_1_database_is_migrated_without_losing_devices(tmp_path):
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE devices (id TEXT PRIMARY KEY, token_hash TEXT NOT NULL UNIQUE, label TEXT NOT NULL,"
                " created_at TEXT NOT NULL, last_seen TEXT, revoked_at TEXT)")
    con.execute("INSERT INTO devices VALUES ('cccccccccccc', 'h', '옛 폰', '2026-11-13T00:00:00+00:00', NULL, NULL)")
    con.commit()
    con.close()
    db = SessionDB(path)
    (row,) = db.devices()
    assert row["label"] == "옛 폰" and row["role"] == "mobile" and row["session_id"] is None


# ---------------------------------------------------------------- 12-13: revocation, history kept


def test_revoked_phone_loses_access_at_once_and_history_stays(tmp_path):
    client, _, sid = setup(tmp_path)
    client.post(f"/api/shared/{sid}/turns", json={"speaker": "A", "text": "주말에 뭐 했어요?"}, headers=AUTH)
    _, phone = join(client, sid)
    h = bearer(phone["device_token"])
    assert client.get(f"/api/shared/{sid}/history", headers=h).status_code == 200
    assert client.delete(f"/api/devices/{phone['device_id']}", headers=AUTH).status_code == 204
    assert client.get("/api/mobile/me", headers=h).status_code == 401
    assert client.get(f"/api/shared/{sid}", headers=h).status_code == 401
    assert client.get(f"/api/shared/{sid}", headers=AUTH).json()["mobile"] == []
    hist = client.get(f"/api/shared/{sid}/history", headers=AUTH).json()
    assert [t["text"] for t in hist["turns"]] == ["주말에 뭐 했어요?"]
    assert {"join_token", "mobile_joined"} <= {e["kind"] for e in hist["events"]}


def test_revoking_ends_the_phones_open_event_stream(tmp_path, monkeypatch):
    import asyncio

    from app.chat import routes
    monkeypatch.setattr(routes, "STREAM_MAX_S", 30.0)
    client, _, sid = setup(tmp_path)
    _, phone = join(client, sid)
    devices = client.app.state.devices
    started = time.monotonic()
    lines = asyncio.run(asgi_stream(client.app, f"/api/shared/{sid}/events", phone["device_token"],
                                    lambda _l: devices.revoke(phone["device_id"])))
    assert "event: revoked" in lines and time.monotonic() - started < 3  # at once, not after a keepalive / STREAM_MAX_S


def test_phone_can_leave_and_erasing_the_session_revokes_its_phones(tmp_path):
    client, db, sid = setup(tmp_path)
    _, a = join(client, sid)
    assert client.post("/api/mobile/leave", headers=bearer(a["device_token"])).status_code == 204
    assert client.get("/api/mobile/me", headers=bearer(a["device_token"])).status_code == 401
    _, b = join(client, sid)
    client.post(f"/api/shared/{sid}/end", headers=AUTH)
    assert client.get(f"/api/shared/{sid}/history", headers=bearer(b["device_token"])).status_code == 200  # read-only
    assert client.post(f"/api/shared/{sid}/enroll", json={"participant": "A"}, headers=bearer(b["device_token"])).status_code == 409
    client.delete(f"/api/shared/{sid}?confirm=erase", headers=AUTH)
    assert client.get("/api/mobile/me", headers=bearer(b["device_token"])).status_code == 401
    # nothing of the erased session's phones is kept (not even the revoked rows)
    assert all(d["session_id"] != sid for d in db.devices())


def test_old_expired_and_revoked_device_rows_are_pruned(tmp_path):
    from app.chat.devices import DeviceRegistry

    db = SessionDB(tmp_path / "d.db")
    now = [time.time()]
    reg = DeviceRegistry(db, 300, 3600, clock=lambda: now[0], retention_s=86400)
    old, _ = reg.operator_login(3600)            # expires in an hour
    revoked, _ = reg.operator_login(10 * 86400)  # logged out right away
    reg.revoke(revoked.device_id)
    live, live_token = reg.operator_login(10 * 86400)
    assert reg.prune() == 0                      # nothing is older than the retention yet
    now[0] += 3600 + 86400 + 1                   # a day after `old` expired and after the logout
    assert reg.prune() == 2
    assert {d["id"] for d in db.devices()} == {live.device_id}  # an unexpired login stays and still works
    assert reg.verify(live_token) is not None
