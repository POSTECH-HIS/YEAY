from app.chat.session_store import SessionStore
from tests.conftest import make_client, make_settings

import pytest


def new_session(client) -> str:
    r = client.post("/api/shared")
    assert r.status_code == 201
    return r.json()["session_id"]


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["limits"]["max_turn_chars"] == 50


def test_create_and_get_session(client):
    sid = new_session(client)
    r = client.get(f"/api/shared/{sid}")
    assert r.status_code == 200
    body = r.json()
    assert body["turns"] == []
    assert body["suggestions"] == []
    assert body["current_topic"] is None


def test_turns_accumulate_in_order(client):
    sid = new_session(client)
    client.post(f"/api/shared/{sid}/turns", json={"speaker": "A", "text": "요즘 주말에는 뭐 하세요?"})
    r = client.post(f"/api/shared/{sid}/turns", json={"speaker": "B", "text": "  러닝을\n시작했어요.  "})
    assert r.status_code == 200
    turns = r.json()["turns"]
    assert [t["speaker"] for t in turns] == ["A", "B"]
    assert turns[1]["text"] == "러닝을 시작했어요."  # whitespace normalized
    assert "T" in turns[0]["timestamp"]  # ISO-8601


def test_html_is_stored_as_plain_text(client):
    sid = new_session(client)
    r = client.post(f"/api/shared/{sid}/turns", json={"speaker": "A", "text": "<script>alert(1)</script>"})
    assert r.status_code == 200
    assert r.json()["turns"][0]["text"] == "<script>alert(1)</script>"
    assert r.headers["content-type"].startswith("application/json")
    assert r.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("text,detail", [("", "empty_text"), ("   \n ", "empty_text"), ("가" * 51, "text_too_long")])
def test_invalid_text_rejected(client, text, detail):
    sid = new_session(client)
    r = client.post(f"/api/shared/{sid}/turns", json={"speaker": "A", "text": text})
    assert r.status_code == 422
    assert r.json()["detail"] == detail
    assert client.get(f"/api/shared/{sid}").json()["turns"] == []


@pytest.mark.parametrize(
    "payload",
    [{"speaker": "C", "text": "hi"}, {"text": "hi"}, {"speaker": "A"}, {"speaker": "A", "text": "hi", "x": 1}],
)
def test_invalid_payload_rejected_without_echo(client, payload):
    sid = new_session(client)
    r = client.post(f"/api/shared/{sid}/turns", json=payload)
    assert r.status_code == 422
    assert r.json()["detail"] == "invalid_request"
    assert "input" not in r.text


def test_unknown_session_returns_404(client):
    missing = "x" * 22
    assert client.get(f"/api/shared/{missing}").status_code == 404
    assert client.delete(f"/api/shared/{missing}?confirm=erase").status_code == 404
    r = client.post(f"/api/shared/{missing}/turns", json={"speaker": "A", "text": "hi"})
    assert r.status_code == 404
    assert r.json() == {"detail": "session_not_found"}


def test_malformed_session_id_rejected(client):
    assert client.get("/api/shared/bad id!").status_code == 422


def test_erase_needs_confirmation_and_removes_everything(client):
    sid = new_session(client)
    client.post(f"/api/shared/{sid}/turns", json={"speaker": "A", "text": "안녕하세요"})
    assert client.delete(f"/api/shared/{sid}").status_code == 422  # no ?confirm=erase
    assert client.delete(f"/api/shared/{sid}?confirm=erase").status_code == 204
    assert client.get(f"/api/shared/{sid}").status_code == 404
    assert client.get("/api/shared/active").json() == {"session_id": None}
    assert sid not in [x["id"] for x in client.get("/api/shared").json()["sessions"]]


def test_ended_session_is_read_only_history(client):
    sid = new_session(client)
    client.post(f"/api/shared/{sid}/turns", json={"speaker": "A", "text": "안녕하세요"})
    ended = client.post(f"/api/shared/{sid}/end").json()
    assert ended["status"] == "ended" and ended["live_status"] == "ended" and ended["ended_at"]
    r = client.post(f"/api/shared/{sid}/turns", json={"speaker": "B", "text": "네"})
    assert r.status_code == 409 and r.json()["detail"] == "session_ended"
    assert client.post(f"/api/shared/{sid}/resume").status_code == 409
    assert [t["text"] for t in client.get(f"/api/shared/{sid}/history").json()["turns"]] == ["안녕하세요"]
    assert client.get("/api/shared/active").json() == {"session_id": None}


def test_turn_limit():
    client = make_client(make_settings(max_turns_per_session=2))
    sid = new_session(client)
    for _ in range(2):
        assert client.post(f"/api/shared/{sid}/turns", json={"speaker": "A", "text": "hi"}).status_code == 200
    r = client.post(f"/api/shared/{sid}/turns", json={"speaker": "A", "text": "hi"})
    assert r.status_code == 409
    assert len(client.get(f"/api/shared/{sid}").json()["turns"]) == 2


def test_request_size_limit():
    client = make_client(make_settings(max_request_bytes=200))
    sid = new_session(client)
    r = client.post(f"/api/shared/{sid}/turns", json={"speaker": "A", "text": "a" * 500})
    assert r.status_code == 413


def test_cors_only_allows_configured_origins(client):
    ok = client.options(
        "/api/shared",
        headers={"Origin": "http://127.0.0.1:5173", "Access-Control-Request-Method": "POST"},
    )
    assert ok.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"
    bad = client.options(
        "/api/shared",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in bad.headers


def test_idle_sessions_leave_the_cache_but_not_the_database():
    now = [0.0]
    store = SessionStore(max_sessions=3, ttl_s=10, clock=lambda: now[0])
    s = store.create()
    s.current_topic = "러닝"
    s.touch()
    now[0] = 30
    store.create()  # cache maintenance runs on use
    assert s.id not in store._sessions
    again = store.get(s.id)  # loaded back from the database
    assert again is not s and again.current_topic == "러닝" and again.version == s.version


def test_session_ids_are_random_and_distinct_from_trace_ids():
    store = SessionStore(max_sessions=10, ttl_s=10)
    a, b = store.create(), store.create()
    assert a.id != b.id
    assert len(a.id) >= 20
    assert a.trace_id not in a.id


def test_relative_paths_keep_venv_symlinks(tmp_path, monkeypatch):
    """DIAR_PYTHON=./.venv-diar/bin/python must stay inside the venv (resolving the symlink lost its packages)."""
    import os

    from app import config

    real = tmp_path / "base-python"
    real.write_text("")
    venv_bin = tmp_path / "venv" / "bin"
    venv_bin.mkdir(parents=True)
    os.symlink(real, venv_bin / "python")
    monkeypatch.setattr(config, "BACKEND_DIR", tmp_path)
    monkeypatch.setenv("X_PATH", "./venv/bin/python")
    assert config._path("X_PATH", tmp_path) == venv_bin / "python"


@pytest.mark.parametrize("method,path", [
    ("POST", "/api/sessions"), ("POST", "/api/sessions/abcdefgh12/compare"), ("POST", "/api/sessions/abcdefgh12/search"),
    ("POST", "/api/sessions/abcdefgh12/feedback"), ("POST", "/api/sessions/abcdefgh12/mode"),
    ("GET", "/api/cue/status"), ("POST", "/api/cue/sessions"), ("GET", "/api/explore/status"), ("POST", "/api/explore/suggestions"),
    ("GET", "/api/replay/scenarios"), ("GET", "/api/voice/sessions/abcdefgh12/utterances"),
    ("POST", "/api/voice/sessions/abcdefgh12/utterances/utt_0001/speaker"),
])
def test_removed_research_endpoints_are_gone(client, method, path):
    # the cleanup removed these features; the paths must not exist (not merely be hidden)
    assert client.request(method, path).status_code in (404, 405)
    paths = {r.path for r in client.app.routes}
    assert not any(p.startswith(("/api/sessions", "/api/cue", "/api/explore", "/api/replay", "/api/voice/sessions")) for p in paths)


def test_api_surface_is_the_term_app():
    docs = {"/api/docs", "/api/docs/oauth2-redirect", "/api/openapi.json"}  # FastAPI's own (debug mode only)
    paths = sorted({r.path for r in make_client().app.routes if r.path.startswith("/api") and r.path not in docs})
    assert paths == sorted([
        "/api/health", "/api/llm", "/api/auth/login", "/api/auth/logout",
        "/api/oauth/youtube/callback", "/api/oauth/youtube/config", "/api/oauth/youtube/start", "/api/oauth/youtube/status",
        "/api/oauth/youtube/{slot_id}", "/api/oauth/youtube/{slot_id}/sync",
        "/api/profile", "/api/profiles", "/api/profiles/{profile_id}", "/api/profiles/{profile_id}/activate",
        "/api/devices", "/api/devices/{device_id}", "/api/mobile/join", "/api/mobile/me", "/api/mobile/leave",
        "/api/shared", "/api/shared/active", "/api/shared/options", "/api/shared/{session_id}",
        "/api/shared/{session_id}/archive", "/api/shared/{session_id}/end",
        "/api/shared/{session_id}/enroll", "/api/shared/{session_id}/events", "/api/shared/{session_id}/voices/{voice}",
        "/api/shared/{session_id}/history", "/api/shared/{session_id}/join-token",
        "/api/shared/{session_id}/participants/{speaker}", "/api/shared/{session_id}/personalization",
        "/api/shared/{session_id}/refresh", "/api/shared/{session_id}/resume", "/api/shared/{session_id}/study",
        "/api/shared/{session_id}/suggestions/{suggestion_id}/feedback", "/api/shared/{session_id}/turns",
        "/api/shared/{session_id}/voice",
        "/api/usermodel", "/api/usermodel/edits", "/api/usermodel/interests",
        "/api/usermodel/interests/{interest_id}", "/api/usermodel/interests/{interest_id}/evidence", "/api/usermodel/rebuild",
        "/api/usermodel/rebuild/cancel", "/api/usermodel/job",
        "/api/usermodel/takeout", "/api/usermodel/universe", "/api/usermodel/versions", "/api/usermodel/versions/{revision}",
        "/api/voice/status", "/api/voice/ws",
    ])


def test_debug_is_off_unless_asked_for():
    # traces, latency and the API docs are for evaluation runs only (TOPICFLOW_DEBUG=true)
    from app.config import Settings
    assert Settings().debug is False
    client = make_client(make_settings(debug=False))
    assert client.get("/api/docs").status_code == 404 and client.get("/api/openapi.json").status_code == 404


def test_a_claude_key_without_authentication_refuses_to_start(monkeypatch):
    # security review L2: with a Claude key, anyone reaching the port could spend the budget (and, with the profile
    # build on Claude, send watch history out) unless the access token is set
    import app.__main__ as entry
    from app.config import startup_refusal
    key, token = "k" * 40, "t" * 32
    assert "TOPICFLOW_ACCESS_TOKEN" in startup_refusal(make_settings(claude_api_key=key, access_token=None))
    assert startup_refusal(make_settings(claude_api_key=key, access_token=token)) is None
    assert startup_refusal(make_settings(claude_api_key=None, access_token=None)) is None  # local models only

    started = []
    monkeypatch.setattr(entry.uvicorn, "run", lambda *a, **k: started.append(a))
    monkeypatch.setattr(entry.Settings, "from_env", classmethod(lambda cls: make_settings(claude_api_key=key, access_token=None)))
    with pytest.raises(SystemExit) as stop:
        entry.main()
    assert stop.value.code == 2 and started == []
