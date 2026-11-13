"""Phone passes: the 6-digit join code admits a phone to one shared session as one participant, without the
long access token. LLM mocked (FakeOllama)."""

from app.chat.phone_pass import FAILED_JOIN_LIMIT, PhonePass, PhonePasses, phone_allowed
from tests.test_recommendation import FakeOllama
from tests.test_shared import AUTH, TOKEN, app_with

SID = "abcdefgh12"
P = PhonePass(SID, "A")


def test_phone_allowed_only_own_session_phone_routes_and_own_viewer():
    ok = [("GET", f"/api/shared/{SID}", "viewer=A"), ("GET", f"/api/shared/{SID}/events", "viewer=A&since=3"),
          ("GET", f"/api/shared/{SID}/evidence/0123456789", "viewer=A"), ("POST", f"/api/shared/{SID}/voice", "viewer=A"),
          ("POST", f"/api/shared/{SID}/enroll", "viewer=A"), ("DELETE", f"/api/shared/{SID}/enroll", "viewer=A"),
          ("GET", "/api/voice/status", "")]
    for method, path, query in ok:
        assert phone_allowed(P, method, path, query), (method, path, query)
    denied = [
        ("GET", f"/api/shared/{SID}", "viewer=B"),            # the other participant's view
        ("GET", f"/api/shared/{SID}", "viewer=operator"),     # the operator view (private interests)
        ("GET", f"/api/shared/{SID}", ""),                    # viewer defaults to operator on the server
        ("GET", f"/api/shared/{SID}", "viewer=A&viewer=operator"),
        ("GET", "/api/shared/zzzzzzzz99", "viewer=A"),         # another session
        ("PUT", f"/api/shared/{SID}/participants/A", "viewer=A"),  # binding YouTube data: operator only
        ("POST", f"/api/shared/{SID}/turns", "viewer=A"), ("POST", f"/api/shared/{SID}/reset", "viewer=A"),
        ("POST", f"/api/shared/{SID}/refresh", "viewer=A"), ("POST", f"/api/shared/{SID}/personalization", "viewer=A"),
        ("GET", "/api/shared/options", ""), ("POST", "/api/shared", ""), ("GET", "/api/profile/slots", ""),
        ("GET", "/api/usermodel", ""), ("GET", "/api/voice/sessions", ""), ("POST", f"/api/shared/{SID}", "viewer=A"),
    ]
    for method, path, query in denied:
        assert not phone_allowed(P, method, path, query), (method, path, query)


def test_passes_are_bounded_random_and_die_with_their_session():
    alive = {SID}
    passes = PhonePasses(lambda sid: sid in alive, max_passes=2)
    t1, t2 = passes.issue(SID, "A"), passes.issue(SID, "B")
    assert t1 != t2 and len(t1) >= 40
    assert passes.get(t1) == PhonePass(SID, "A") and passes.get(t2) == PhonePass(SID, "B")
    assert passes.get("") is None and passes.get(t1[:-1]) is None
    t3 = passes.issue(SID, "A")
    assert len(passes) == 2 and passes.get(t1) is None and passes.get(t3) is not None  # oldest dropped
    alive.clear()
    assert passes.get(t3) is None and len(passes) == 1  # session gone -> pass gone


def test_failed_joins_are_rate_limited_per_window():
    now = [0.0]
    passes = PhonePasses(lambda _: True, clock=lambda: now[0])
    for _ in range(FAILED_JOIN_LIMIT):
        assert passes.join_allowed()
        passes.join_failed()
    assert not passes.join_allowed()
    now[0] = 61.0
    assert passes.join_allowed()


def test_phone_joins_with_code_and_is_limited_to_its_session(tmp_path):
    client, _ = app_with(FakeOllama([]), tmp_path, token=TOKEN)
    with client:
        s = client.post("/api/shared", headers=AUTH).json()
        other = client.post("/api/shared", headers=AUTH).json()
        code, sid = s["join_code"], s["session_id"]
        assert client.get(f"/api/shared/{sid}?viewer=A").status_code == 401  # no token, no pass

        r = client.get(f"/api/shared/join/{code}?as=A")  # no Authorization header: the code is enough
        assert r.status_code == 200 and r.json()["session_id"] == sid
        phone = {"Authorization": f"Bearer {r.json()['phone_token']}"}
        assert client.get(f"/api/shared/{sid}?viewer=A", headers=phone).status_code == 200
        assert client.get("/api/voice/status", headers=phone).status_code in (200, 503)
        for method, path in [("GET", f"/api/shared/{sid}?viewer=B"), ("GET", f"/api/shared/{sid}?viewer=operator"),
                             ("GET", f"/api/shared/{sid}"), ("GET", f"/api/shared/{other['session_id']}?viewer=A"),
                             ("GET", "/api/shared/options"), ("POST", "/api/shared"), ("POST", f"/api/shared/{sid}/reset?viewer=A")]:
            assert client.request(method, path, headers=phone).status_code == 403, (method, path)
        put = client.put(f"/api/shared/{sid}/participants/A?viewer=A", headers=phone, json={"kind": "demo", "ref": "demo_a"})
        assert put.status_code == 403
        # the operator's token keeps full access
        assert client.get(f"/api/shared/{sid}?viewer=operator", headers=AUTH).status_code == 200

        assert "phone_token" not in client.get(f"/api/shared/join/{code}").json()  # no participant -> no pass
        assert client.get("/api/shared/join/12345").status_code == 401  # not 6 digits: not public

        assert client.delete(f"/api/shared/{sid}", headers=phone).status_code == 403  # a phone cannot end the session
        assert client.delete(f"/api/shared/{sid}", headers=AUTH).status_code == 204
        assert client.get(f"/api/shared/{sid}?viewer=A", headers=phone).status_code == 401  # pass died with session


def test_wrong_codes_are_rate_limited(tmp_path):
    client, _ = app_with(FakeOllama([]), tmp_path, token=TOKEN)
    with client:
        code = client.post("/api/shared", headers=AUTH).json()["join_code"]
        wrong = f"{(int(code) + 1) % 1_000_000:06d}"
        for _ in range(FAILED_JOIN_LIMIT):
            assert client.get(f"/api/shared/join/{wrong}?as=A").status_code == 404
        assert client.get(f"/api/shared/join/{code}?as=A").status_code == 429  # even the right code, until the window ends


def test_without_server_token_join_returns_no_pass(tmp_path):
    client, _ = app_with(FakeOllama([]), tmp_path, token=None)
    with client:
        s = client.post("/api/shared").json()
        out = client.get(f"/api/shared/join/{s['join_code']}?as=B").json()
        assert out == {"session_id": s["session_id"]}
