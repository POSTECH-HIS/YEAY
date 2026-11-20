"""Golden behaviour regression for the term app's recommendation path: record real model exchanges once, replay them
through changed code.

    cd backend
    .venv/bin/python ../scripts/term_golden.py record --endpoint http://127.0.0.1:11434 --out /path/to/dir
    .venv/bin/python ../scripts/term_golden.py replay --out /path/to/dir        # after a code change

`record` drives the real shared-session HTTP routes in-process (TestClient) — the same API the phone and the operator
screen use: create a session, bind two synthetic test personas (tests/fixtures/personas.json, seeded into a temporary
profile directory as ordinary profile slots), add a fixed conversation turn by turn, switch personalization off and
on, refresh, read the session as phone / operator — plus the live-voice path
(`append_turn` + `background_round`, what chat/voice_bridge.py calls). Every model request goes through a recording
httpx transport: the response is stored under the exact request body.

`replay` answers ONLY from the recording. A request body that was not recorded (changed prompt, schema, options,
context) is a hard failure, so prompt wording and model parameters are checked byte for byte; given identical model
outputs, every deterministic step (trigger policy, retrieval, ranking, provenance, redaction, session state) must give
identical results. Outputs are compared after removing timings, timestamps and random ids.

Files in --out: recording.json, golden.json, replay.json — synthetic personas and model outputs only; keep them out
of git anyway.
"""

import os
import argparse
import hashlib
import json
import re
import sys
import tempfile
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.chat.service import ConversationService  # noqa: E402
from app.chat.session_store import SessionStore  # noqa: E402
from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.ollama_client import OllamaClient  # noqa: E402
from app.profile.store import ProfileLibrary  # noqa: E402
from app.topics.recommender import TopicRecommendationService  # noqa: E402
from tests.persona_support import seed  # noqa: E402

MODEL = os.environ.get("GOLDEN_MODEL", "qwen3:8b")  # GOLDEN_MODEL: record another model (comparison)
CONVERSATION = [  # a fixed conversation (학교생활 → 여행 → 여행 중 러닝)
    ("A", "요즘 학교생활 어때요?"),
    ("B", "과제가 많아서 좀 바빠요. 그래도 동아리는 재밌어요."),
    ("A", "무슨 동아리 하세요?"),
    ("B", "사진 동아리요. 주말마다 출사 나가요."),
    ("A", "아 근데 이번 방학에 여행 가세요?"),
    ("B", "네 오사카 여행 가요. 사진도 많이 찍으려고요."),
    ("A", "저는 여행 가면 아침에 러닝해요. 도시를 뛰면서 구경하는 게 좋더라고요."),
    ("B", "오 그거 좋네요. 오사카에서도 뛰어 보세요."),
]
VOICE_TURNS = [("A", "요즘 무슨 음악 들으세요?"), ("B", "요즘은 시티팝 많이 들어요."), ("U", "아 그거 일본 노래죠?"),
               ("A", "저도 야마시타 타츠로 좋아해요.")]


def body_key(raw: bytes) -> str:
    return hashlib.sha256(json.dumps(json.loads(raw), sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class Recorder(httpx.AsyncBaseTransport):
    """record: forwards to Ollama and stores responses per exact request body; replay: answers from the store."""

    def __init__(self, store: dict, endpoint: str | None):
        self.store = store
        self.endpoint = endpoint
        self.inner = httpx.AsyncHTTPTransport() if endpoint else None
        self.served: dict[str, int] = {}
        self.misses: list[dict] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        raw = request.content
        if request.url.path != "/api/chat":  # health / warm-up: not part of the behaviour under test
            return httpx.Response(200, json={"models": [{"name": MODEL}]})
        key = body_key(raw)
        if self.endpoint:
            resp = await self.inner.handle_async_request(request)
            content = await resp.aread()
            self.store.setdefault(key, []).append({"status": resp.status_code, "body": json.loads(content)})
            return httpx.Response(resp.status_code, content=content)
        n = self.served.get(key, 0)
        answers = self.store.get(key, [])
        if n >= len(answers):
            body = json.loads(raw)
            self.misses.append({"key": key, "last_message": body["messages"][-1]["content"][:200]})
            return httpx.Response(599, json={"error": "not recorded"})
        self.served[key] = n + 1
        return httpx.Response(answers[n]["status"], json=answers[n]["body"])


VOLATILE = {"trace_id", "generated_at", "created_at", "updated_at", "request_id", "at", "timestamp", "join_code", "version"}
_MS = re.compile(r"(^|_)(ms|s|latency|seconds|duration)$")
_RANDOM_ID = re.compile(r"^(?:[0-9a-f]{16}|[0-9a-f]{10}|[0-9a-f]{8}|[A-Za-z0-9_-]{22})$")
ID_KEYS = {"id", "session_id", "suggestion_id", "ref"}  # ref: a profile slot id (random per run)
TOKEN = "golden-" + "t" * 32


def normalize(x, key: str = "", ids: dict | None = None):
    ids = {} if ids is None else ids
    if isinstance(x, dict):
        return {k: normalize(v, k, ids) for k, v in sorted(x.items()) if k not in VOLATILE and not _MS.search(k)
                and not k.endswith("_ms")}
    if isinstance(x, list):
        return [normalize(v, key, ids) for v in x]
    if isinstance(x, str) and key in ID_KEYS and _RANDOM_ID.match(x):
        return ids.setdefault(x, f"<id{len(ids)}>")
    return x


def sequence(transport: Recorder, endpoint: str, out: dict) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        _sequence(transport, endpoint, out, Path(tmp))


def _sequence(transport: Recorder, endpoint: str, out: dict, tmp: Path) -> None:
    s = Settings(voice_enabled=False, diar_enabled=False, debug=True, access_token=TOKEN, profile_dir=tmp)
    lib = ProfileLibrary(tmp)
    slots = {"A": seed(lib, "persona_a"), "B": seed(lib, "persona_b")}
    client = OllamaClient(endpoint, MODEL, 180, s.ollama_max_concurrency, transport=transport)
    recommender = TopicRecommendationService(client, s.context_window_turns, s.ollama_max_retries)
    service = ConversationService(SessionStore(s.max_sessions, s.session_ttl_s), s, recommender)
    with TestClient(create_app(s, service, None), headers={"Authorization": f"Bearer {TOKEN}"}) as tc:
        sid = tc.post("/api/shared").json()["session_id"]  # the explicit "새 세션"
        for who in ("A", "B"):
            r = tc.put(f"/api/shared/{sid}/participants/{who}", json={"kind": "profile", "ref": slots[who]})
            out[f"bind/{who}"] = {"status": r.status_code, "participants": r.json().get("participants")}
        for n, (who, text) in enumerate(CONVERSATION, 1):
            r = tc.post(f"/api/shared/{sid}/turns", json={"speaker": who, "text": text, "source": "text"})
            out[f"turn/{n}"] = {"status": r.status_code, "body": r.json()}
        r = tc.post(f"/api/shared/{sid}/personalization", json={"on": False})
        out["personalization/off"] = {"status": r.status_code, "body": r.json()}
        r = tc.post(f"/api/shared/{sid}/personalization", json={"on": True})
        out["personalization/on"] = {"status": r.status_code, "body": r.json()}
        r = tc.post(f"/api/shared/{sid}/refresh")
        out["refresh"] = {"status": r.status_code, "body": r.json()}
        for viewer in ("phone", "operator"):
            out[f"view/{viewer}"] = tc.get(f"/api/shared/{sid}?viewer={viewer}").json()

        # live-voice path: turns appended without a round, then the background runner (chat/voice_bridge.py)
        vsid = tc.post("/api/shared").json()["session_id"]
        for who in ("A", "B"):
            tc.put(f"/api/shared/{vsid}/participants/{who}", json={"kind": "profile", "ref": slots[who]})
        for n, (who, text) in enumerate(VOICE_TURNS, 1):
            meta = {"utterance_id": f"u{n}", "voice": None if who == "U" else {"A": "1", "B": "2"}[who],
                    "speaker_status": "unknown" if who == "U" else "confirmed", "speaker_reason": "multiple_speakers" if who == "U" else None}
            service.append_turn(vsid, who, text, "asr", meta)
            tc.portal.call(service.background_round, vsid)  # the app's own event loop (one per TestClient)
            out[f"voice/{n}"] = tc.get(f"/api/shared/{vsid}?viewer=operator").json()


def drop_keys(x, keys: set[str]):
    if isinstance(x, dict):
        return {k: drop_keys(v, keys) for k, v in x.items() if k not in keys}
    if isinstance(x, list):
        return [drop_keys(v, keys) for v in x]
    return x


def run(mode: str, endpoint: str | None, out_dir: Path, ignore: set[str] | None = None) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    rec_path = out_dir / "recording.json"
    store = {} if mode == "record" else json.loads(rec_path.read_text())
    transport = Recorder(store, endpoint if mode == "record" else None)
    out: dict = {}
    t0 = time.perf_counter()
    sequence(transport, endpoint or "http://127.0.0.1:1", out)
    norm = normalize(json.loads(json.dumps(out, ensure_ascii=False, default=str)))
    elapsed = round(time.perf_counter() - t0, 1)
    if mode == "record":
        rec_path.write_text(json.dumps(store, ensure_ascii=False))
        (out_dir / "golden.json").write_text(json.dumps(norm, ensure_ascii=False, indent=1))
        print(json.dumps({"mode": mode, "exchanges": sum(len(v) for v in store.values()), "sections": len(norm),
                          "seconds": elapsed}))
        return 0
    (out_dir / "replay.json").write_text(json.dumps(norm, ensure_ascii=False, indent=1))
    golden = json.loads((out_dir / "golden.json").read_text())
    if ignore:  # response fields removed on purpose: compare everything else
        golden, norm = drop_keys(golden, ignore), drop_keys(norm, ignore)
    diffs = [k for k in sorted(set(golden) | set(norm)) if golden.get(k) != norm.get(k)]
    unused = sum(len(v) for v in store.values()) - sum(transport.served.values())
    print(json.dumps({"mode": mode, "sections": len(norm), "differing_sections": diffs, "replay_misses": len(transport.misses),
                      "unused_recorded_answers": unused, "seconds": elapsed}, ensure_ascii=False))
    for m in transport.misses[:5]:
        print("MISS", json.dumps(m, ensure_ascii=False)[:400])
    return 1 if diffs or transport.misses else 0


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["record", "replay"])
    p.add_argument("--endpoint", help="Ollama base URL for record")
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--ignore-keys", default="", help="replay: comma-separated response keys removed on purpose")
    a = p.parse_args()
    if a.mode == "record" and not a.endpoint:
        p.error("record needs --endpoint")
    sys.exit(run(a.mode, a.endpoint, a.out, {k for k in a.ignore_keys.split(",") if k}))


if __name__ == "__main__":
    main()
