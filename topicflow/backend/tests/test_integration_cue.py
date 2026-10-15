"""Cue Engine against the real local LLM (Ollama, settings from backend/.env: CUE_OLLAMA_BASE_URL, CUE_MODEL).

    .venv/bin/python -m pytest -m integration -s tests/test_integration_cue.py

LLM output is not deterministic, so only the most important behaviours are asserted: small talk gets no cue,
and a conversation with an obvious opening gets one. Cue usefulness is judged by people (app.cue.evaluate).
"""

import asyncio

import httpx
import pytest

from app.config import Settings
from app.cue.engine import CueEngine, CueTiming
from app.cue.llm import CueLLM
from app.cue.routes import load_scenarios
from app.cue.schemas import CueConfig
from app.ollama_client import OllamaClient
from app.voice.protocol import UtteranceEvent

pytestmark = pytest.mark.integration

SETTINGS = Settings.from_env()
ENDPOINT = SETTINGS.cue_ollama_base_url or SETTINGS.ollama_base_url
MODEL = SETTINGS.cue_model or SETTINGS.ollama_model


@pytest.fixture(autouse=True)
def _llm_reachable():
    """Probe only when these tests actually run (not during collection of the unit suite)."""
    try:
        httpx.get(f"{ENDPOINT}/api/tags", timeout=2).raise_for_status()
    except httpx.HTTPError:
        pytest.skip(f"no Ollama at {ENDPOINT}")


SCENARIOS = {s["id"]: s for s in load_scenarios()}


async def play(scenario_id: str) -> list:
    sc = SCENARIOS[scenario_id]
    client = OllamaClient(ENDPOINT, MODEL, 60, max_concurrency=1)
    engine = CueEngine(CueLLM(client), CueTiming(min_utterances=3, cooldown_s=0, display_s=0.5, categories=SETTINGS.cue_categories))
    session = engine.open("it", "text", None, CueConfig(assisted_speaker=sc["assisted_speaker"]))
    records = []
    try:
        for i, turn in enumerate(sc["turns"], 1):
            req = engine.ingest(UtteranceEvent(session_id="it", utterance_id=f"t{i}", text=turn["text"], language=sc["language"],
                                               source="text", speaker=turn["speaker"], speaker_status="confirmed"))
            records.append(await session.wait(req, 120))
            await asyncio.sleep(0.6)  # let a displayed cue expire so later turns are evaluated too
    finally:
        await client.aclose()
    for r in records:
        print(r.decision, r.outcome, r.suppression or "", r.reason, r.decision_ms, r.generation_ms)
    print([(c.category, c.keyword, c.brief_text) for c in session.cues])
    return records


def test_small_talk_gets_no_cue():
    records = asyncio.run(play("01_greeting_smalltalk"))
    assert not [r for r in records if r.outcome == "displayed"]
    assert all(r.outcome != "error" for r in records)


def test_recruitment_difficulty_gets_a_cue():
    records = asyncio.run(play("03_participant_recruitment"))
    assert [r for r in records if r.outcome == "displayed"]
