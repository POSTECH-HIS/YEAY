"""Golden behaviour regression for refactoring: record real model exchanges once, replay them through new code.

    cd backend
    .venv/bin/python ../scripts/golden_regression.py record --endpoint http://127.0.0.1:11436 --out /path/to/dir
    .venv/bin/python ../scripts/golden_regression.py replay --out /path/to/dir        # after a code change

`record` drives the real HTTP routes in-process (TestClient) for the six built-in Explorer scenarios — suggestions,
the 7 formats, strategies, explanations, Representation Design Lab (decompose, plan + encode with two rule/device
settings, verify), evolution states and the three suggestion conditions, a Fresh Inference run and a cache hit —
plus the eight Cue Engine scenarios and a chat conversation with topic recommendations. Every model request goes
through a recording httpx transport: the response is stored under the exact request body.

`replay` runs the same sequence with a transport that answers ONLY from the recording. A request body that was not
recorded (changed prompt, schema, options, context) is a hard failure, so prompt wording and model parameters are
checked byte for byte; given identical model outputs, every deterministic step (validation, grounding, reducers,
planning, specs, preservation checks, caches, trace stage structure, cue gates) must give identical results.
Outputs are compared after removing timings, timestamps and random ids. The Cue Engine runs on a virtual clock
(advanced only between utterances) so its gates depend on turn order, not on model latency.

Files in --out: recording.json (model exchanges), golden.json (normalized outputs from `record`), replay.json.
They contain the synthetic built-in scenarios and model outputs only; keep them out of git anyway.
"""

import argparse
import asyncio
import hashlib
import json
import re
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.chat.service import ConversationService  # noqa: E402
from app.cue import engine as cue_engine_mod  # noqa: E402
from app.cue import state as cue_state_mod  # noqa: E402
from app.cue.engine import CueEngine, CueTiming  # noqa: E402
from app.cue.llm import CueLLM  # noqa: E402
from app.cue.routes import load_scenarios  # noqa: E402
from app.cue.schemas import CueConfig  # noqa: E402
from app.explore.library import ScenarioLibrary  # noqa: E402
from app.explore.service import ExploreService  # noqa: E402
from app.main import create_app  # noqa: E402
from app.ollama_client import OllamaClient  # noqa: E402
from app.topics.recommender import TopicRecommendationService  # noqa: E402
from app.chat.session_store import SessionStore  # noqa: E402
from app.voice.protocol import UtteranceEvent  # noqa: E402

MODEL = "qwen2.5:7b-instruct"
ORIGIN = "http://127.0.0.1:5173"


def body_key(raw: bytes) -> str:
    return hashlib.sha256(json.dumps(json.loads(raw), sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class Recorder(httpx.AsyncBaseTransport):
    """record: forwards to Ollama and stores responses per exact request body (a list: the same body can be sent
    again, e.g. a Fresh Inference run, and get a different answer). replay: answers from the store in order."""

    def __init__(self, store: dict, endpoint: str | None):
        self.store = store
        self.endpoint = endpoint
        self.inner = None
        self.served: dict[str, int] = {}
        self.misses: list[dict] = []

    def new_loop(self) -> None:
        """Each section runs on its own event loop; a connection pool must not outlive its loop."""
        if self.endpoint:
            self.inner = httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        raw = request.content
        if request.url.path != "/api/chat":  # warm-up / health: not part of the behaviour under test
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
            self.misses.append({"key": key, "last_message": body["messages"][-1]["content"][:200],
                                "system_head": body["messages"][0]["content"][:120]})
            return httpx.Response(599, json={"error": "not recorded"})
        self.served[key] = n + 1
        a = answers[n]
        return httpx.Response(a["status"], json=a["body"])


# ------------------------------------------------------------------ normalization

VOLATILE = {"trace_id", "generated_at", "created_at", "updated_at", "server_time", "event_time", "started_at", "ended_at",
            "displayed_at", "decided_at", "request_id", "at", "ts", "time", "timestamp", "shown_at", "expires_at", "sent_at",
            "last_used_at"}
_MS = re.compile(r"(^|_)(ms|s|latency|seconds|duration)$")
# Random ids (trace, decision, cue, session, rec-v2 suggestion = uuid4 hex[:10]): replaced by placeholders numbered
# by first appearance, so references between them (a cache hit's original_trace, a cue's decision_id, a trace's final
# suggestion) are still compared structurally.
_RANDOM_ID = re.compile(r"^(?:[0-9a-f]{16}|[0-9a-f]{10}|[dc]_[0-9a-f]{8}|[A-Za-z0-9_-]{22})$")
ID_KEYS = {"id", "original_trace", "state_trace", "decision_id", "cue_id", "session_id", "request_trace_id"}


def normalize(x, key: str = "", ids: dict | None = None):
    ids = {} if ids is None else ids
    if isinstance(x, dict):
        return {k: normalize(v, k, ids) for k, v in sorted(x.items()) if k not in VOLATILE and not _MS.search(k)
                and not k.endswith("_ms") and not k.endswith("_mono")}
    if isinstance(x, list):
        return [normalize(v, key, ids) for v in x]
    if isinstance(x, str) and key in ID_KEYS and _RANDOM_ID.match(x):
        return ids.setdefault(x, f"<id{len(ids)}>")
    return x


# ------------------------------------------------------------------ scenarios

def explore_sequence(client: TestClient, out: dict) -> None:
    lib = ScenarioLibrary()
    h = {"Origin": ORIGIN}

    def post(path: str, body: dict) -> dict:
        r = client.post(f"/api/explore/{path}", json=body, headers=h)
        return {"status": r.status_code, "body": r.json()}

    for sid in sorted(lib.scripts):
        view = client.get(f"/api/explore/library/{sid}").json()
        script, n = view["id"], len(view["turns"])
        sc = out.setdefault(f"explore/{sid}", {"view": view, "steps": []})
        steps = sc["steps"]
        turns = sorted({max(4, round(n * 0.4)), max(5, round(n * 0.8))})
        for i, turn in enumerate(turns):
            spk = "A" if i == 0 else "B"
            base = {"script": script, "turn": turn, "assisted_speaker": spk}
            sug = post("suggestions", base)
            steps.append(("suggestions", turn, spk, sug))
            cands = sug["body"].get("candidates") or []
            if cands:
                s0 = {k: cands[0][k] for k in ("action", "category", "key_terms", "evidence_utterance_ids", "rationale") if k in cands[0]}
                rb = base | {"suggestion": s0}
                steps.append(("representations", turn, spk, post("representations", rb)))
                steps.append(("strategies", turn, spk, post("strategies", rb)))
                steps.append(("explain:suggestion", turn, spk, post("explain", rb | {"target": "suggestion"})))
                steps.append(("explain:diagram", turn, spk, post("explain", rb | {"target": "diagram"})))
                dec = post("design/decompose", rb)
                steps.append(("design/decompose", turn, spk, dec))
                did = dec["body"].get("decomposition_id")
                if did:
                    db = base | {"decomposition_id": did}
                    steps.append(("design/representations", turn, spk, post("design/representations", db)))
                    steps.append(("design/representations:R3off+near_eye", turn, spk,
                                  post("design/representations", db | {"rules": {"R3": False, "R7": False}, "device": "near_eye"})))
                    steps.append(("design/verify", turn, spk, post("design/verify", db | {"family": "relational"})))
                steps.append(("representations:cache", turn, spk, post("representations", rb)))
            steps.append(("evolution", turn, "-", post("evolution", {"script": script, "turn": turn})))
            for cond in ("current_turn", "window", "evolution"):
                steps.append((f"evolution/suggestions:{cond}", turn, spk, post("evolution/suggestions", base | {"condition": cond})))
            steps.append(("suggestions:cache", turn, spk, post("suggestions", base)))
        # Fresh Inference: a run namespace re-generates the first turn and rebuilds evolution from the empty state
        t0 = turns[0]
        steps.append(("fresh:suggestions", t0, "A", post("suggestions", {"script": script, "turn": t0, "assisted_speaker": "A", "run": "golden1"})))
        steps.append(("fresh:evolution", t0, "-", post("evolution", {"script": script, "turn": min(t0, 6), "run": "golden1"})))
        steps.append(("runinfo", t0, "-", {"status": 200, "body": client.get("/api/explore/runs/golden1").json()}))
    out["explore/status"] = client.get("/api/explore/status").json()
    # trace structure (stages, attempts, validation) of every retained trace, in insertion order
    svc: ExploreService = client.app.state.golden_explore
    out["explore/traces"] = [svc.traces.get(tid) for tid in list(svc.traces._items)]  # noqa: SLF001


class VClock:
    def __init__(self):
        self.t = 1000.0

    def monotonic(self) -> float:
        return self.t


async def cue_sequence(transport: Recorder, endpoint: str, out: dict) -> None:
    clock = VClock()
    fake_time = type("T", (), {"monotonic": staticmethod(clock.monotonic), "perf_counter": staticmethod(time.perf_counter),
                               "time": staticmethod(time.time)})
    real = cue_engine_mod.time, cue_state_mod.time
    cue_engine_mod.time = cue_state_mod.time = fake_time
    gap, cooldown, display = 2.0, 6.0, 6.0
    client = OllamaClient(endpoint, MODEL, 60, max_concurrency=1, transport=transport)
    s = Settings()
    timing = CueTiming(min_utterances=s.cue_min_utterances, cooldown_s=cooldown, display_s=1e6,
                       duplicate_window_s=s.cue_duplicate_window_s, categories=s.cue_categories)
    engine = CueEngine(CueLLM(client), timing, window=s.cue_context_utterances)
    try:
        for sc in load_scenarios():
            session = engine.open(f"golden_{sc['id']}", "text", None, CueConfig(assisted_speaker=sc.get("assisted_speaker", "A")))
            rows, shown_at = [], None
            for i, turn in enumerate(sc["turns"]):
                if session.current is not None and shown_at is not None and clock.t - shown_at >= display:
                    session._expire(session.current.id)  # noqa: SLF001 — the real timer, on the virtual clock
                ev = UtteranceEvent(session_id=session.sid, utterance_id=f"t{i + 1}", text=turn["text"], language=sc.get("language"),
                                    source="text", speaker=turn["speaker"], speaker_status="confirmed")
                req = engine.ingest(ev)
                before = session.current.id if session.current else None
                d = await session.wait(req, 120) if req else None
                if session.current is not None and session.current.id != before:
                    shown_at = clock.t
                cue = session.current.model_dump() if (d and d.outcome == "displayed" and session.current) else None
                rows.append({"turn": i + 1, "decision": d.model_dump() if d else None, "cue": cue})
                clock.t += gap
            out[f"cue/{sc['id']}"] = {"rows": rows, "state": session.state.utterance_view(), "metrics": dict(session.metrics),
                                      "events": [e for e in session.events]}
            engine.close(session.sid)
    finally:
        cue_engine_mod.time, cue_state_mod.time = real
        await client.aclose()


def chat_sequence(transport: Recorder, endpoint: str, out: dict) -> None:
    s = Settings(voice_enabled=False, diar_enabled=False, cue_enabled=False, explore_enabled=False, debug=True)
    client = OllamaClient(endpoint, MODEL, 120, s.ollama_max_concurrency, transport=transport)
    recommender = TopicRecommendationService(client, s.context_window_turns, s.ollama_max_retries)
    service = ConversationService(SessionStore(s.max_sessions, s.session_ttl_s), s, recommender)
    lib = ScenarioLibrary()
    with TestClient(create_app(s, service, None)) as tc:
        for sid in ("blind_date", "conference_qa"):
            sess = tc.post("/api/sessions").json()["session_id"]
            turns = lib.get(sid).turns[:7]
            res = []
            for t in turns:
                r = tc.post(f"/api/sessions/{sess}/turns", json={"speaker": t.speaker, "text": t.text[:500], "source": "text"})
                res.append({"status": r.status_code, "body": r.json()})
            out[f"chat/{sid}"] = res


def run(mode: str, endpoint: str | None, out_dir: Path) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    rec_path = out_dir / "recording.json"
    store = {} if mode == "record" else json.loads(rec_path.read_text())
    transport = Recorder(store, endpoint if mode == "record" else None)
    base = endpoint or "http://127.0.0.1:1"
    out: dict = {}
    t0 = time.perf_counter()

    transport.new_loop()
    chat_sequence(transport, base, out)
    transport.new_loop()
    asyncio.run(cue_sequence(transport, base, out))
    transport.new_loop()

    settings = Settings(voice_enabled=False, diar_enabled=False, cue_enabled=False, explore_enabled=False, debug=True,
                        explore_script_dir=Path("/nonexistent"))  # the result must not depend on the checkout's data dir
    explore = ExploreService(OllamaClient(base, MODEL, 120, max_concurrency=1, transport=transport))
    app = create_app(settings, ConversationService(SessionStore(5, 60), settings, None), None, explore=explore)
    app.state.golden_explore = explore
    with TestClient(app) as tc:
        explore_sequence(tc, out)

    norm = normalize(json.loads(json.dumps(out, ensure_ascii=False, default=str)))
    elapsed = round(time.perf_counter() - t0, 1)
    if mode == "record":
        rec_path.write_text(json.dumps(store, ensure_ascii=False))
        (out_dir / "golden.json").write_text(json.dumps(norm, ensure_ascii=False, indent=1))
        print(json.dumps({"mode": mode, "exchanges": sum(len(v) for v in store.values()), "seconds": elapsed}))
        return 0
    (out_dir / "replay.json").write_text(json.dumps(norm, ensure_ascii=False, indent=1))
    golden = normalize(json.loads((out_dir / "golden.json").read_text()))  # idempotent: also applies newer rules
    diffs = []
    for k in sorted(set(golden) | set(norm)):
        if golden.get(k) != norm.get(k):
            diffs.append(k)
    unused = sum(len(v) for v in store.values()) - sum(transport.served.values())
    print(json.dumps({"mode": mode, "sections": len(norm), "differing_sections": diffs, "replay_misses": len(transport.misses),
                      "unused_recorded_answers": unused, "seconds": elapsed}, ensure_ascii=False))
    for m in transport.misses[:5]:
        print("MISS", json.dumps(m, ensure_ascii=False)[:400])
    return 1 if diffs or transport.misses else 0


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["record", "replay"])
    p.add_argument("--endpoint", help="Ollama base URL for record (e.g. a private test instance)")
    p.add_argument("--out", required=True, type=Path)
    a = p.parse_args()
    if a.mode == "record" and not a.endpoint:
        p.error("record needs --endpoint")
    sys.exit(run(a.mode, a.endpoint, a.out))


if __name__ == "__main__":
    main()
