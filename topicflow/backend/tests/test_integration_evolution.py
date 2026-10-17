"""Conversation Evolution Model against the real local LLM (settings from backend/.env: CUE_OLLAMA_BASE_URL, CUE_MODEL).

    .venv/bin/python -m pytest -m integration -s tests/test_integration_evolution.py

Model output is not deterministic, so only structural invariants are asserted on a real scenario prefix: valid
statuses and ids, ids that never disappear, no future utterance in any request, at least one topic once people talk
about something, and replay without new calls. Whether the structure is *meaningful* is judged by researchers
(docs/EVALUATION.md §8), not here.
"""

import asyncio

import httpx
import pytest

from app.config import Settings
from app.explore.evolution import EvolutionService
from app.explore.library import ScenarioLibrary
from app.explore.service import ExploreService
from app.ollama_client import OllamaClient

pytestmark = pytest.mark.integration

SETTINGS = Settings.from_env()
ENDPOINT = SETTINGS.cue_ollama_base_url or SETTINGS.ollama_base_url
MODEL = SETTINGS.cue_model or SETTINGS.ollama_model
TURNS = 12


@pytest.fixture(autouse=True)
def _llm_reachable():
    try:
        httpx.get(f"{ENDPOINT}/api/tags", timeout=2).raise_for_status()
    except httpx.HTTPError:
        pytest.skip(f"no Ollama at {ENDPOINT}")


def test_real_model_builds_a_consistent_incremental_state():
    script = ScenarioLibrary().get("blind_date")
    sent: list[str] = []

    async def go():
        client = OllamaClient(ENDPOINT, MODEL, 90, 1, keep_alive=SETTINGS.cue_keep_alive)
        original = client._http.post

        async def spy(url, json=None, **kw):  # record what reaches the model
            sent.append(str(json))
            return await original(url, json=json, **kw)

        client._http.post = spy
        evo = EvolutionService(ExploreService(client))
        snaps = [await evo.snapshot(script, t) for t in range(1, TURNS + 1)]
        calls = evo.calls
        again = [await evo.snapshot(script, t) for t in (TURNS, 3, TURNS // 2)]
        await client.aclose()
        return snaps, calls, again, evo.calls

    snaps, calls, again, calls_after = asyncio.run(go())
    assert all(s["status"] == "ok" for s in snaps)
    assert snaps[-1]["topics"], "eleven turns of small talk about running and travel should yield at least one topic"
    for prev, cur in zip(snaps, snaps[1:]):
        for kind in ("topics", "connections", "interests", "threads", "directions"):
            assert {x["id"] for x in prev[kind]} <= {x["id"] for x in cur[kind]}, kind
    for s in snaps:
        assert {t["status"] for t in s["topics"]} <= {"active", "context", "recent", "dormant"}
        assert {t["support"] for t in s["topics"]} <= {"observed", "inferred"}
        assert {c["status"] for c in s["connections"]} <= {"observed", "inferred", "uncertain", "removed"}
        assert all(i["evidence"] and all(int(e[1:]) <= s["turn"] for e in i["evidence"]) for i in s["interests"])
    later = {t.text for t in script.turns[TURNS:]}
    assert not any(text in body for body in sent for text in later)
    assert all(a["cached"] for a in again) and calls_after == calls
