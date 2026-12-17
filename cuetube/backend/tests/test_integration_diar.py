"""Real speaker diarization on the GPU (Streaming Sortformer + TitaNet in backend/.venv-diar).

Needs the diarization venv, a GPU and the evaluation recordings:
    .venv-diar/bin/python -I ../scripts/fetch_diar_eval.py
    .venv/bin/python -m pytest -m integration -s tests/test_integration_diar.py

Device and settings come from backend/.env (DIAR_DEVICE_INDEX, ...).
"""

import asyncio
import json
import os
import subprocess

import pytest

from app.config import Settings
from app.voice.diar_eval import EVAL_DIR, run_model
from app.voice.service import DIAR_SCRIPT

pytestmark = pytest.mark.integration

SETTINGS = Settings.from_env()
if not SETTINGS.diar_python.is_file():
    pytest.skip("diarization venv missing (backend/.venv-diar)", allow_module_level=True)
if not (EVAL_DIR / "ko_conv_2.wav").is_file():
    pytest.skip("evaluation recordings missing: run scripts/fetch_diar_eval.py", allow_module_level=True)


def test_live_chunking_equals_nemo_offline_streaming():
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "HF_HOME", "HF_HUB_CACHE")}
    env["CUDA_VISIBLE_DEVICES"] = str(SETTINGS.diar_device_index)
    out = subprocess.run(
        [str(SETTINGS.diar_python), "-I", str(DIAR_SCRIPT), "--device", "cuda:0", "--selftest", str(EVAL_DIR / "ko_conv_2.wav")],
        capture_output=True, text=True, env=env, timeout=600, check=True,
    ).stdout
    result = json.loads(out.strip().splitlines()[-1])
    print(result)
    assert result["max_abs_diff"] < 0.01  # float noise only
    assert abs(result["frames_live"] - result["frames_offline"]) <= 1
    assert result["rtf"] < 0.5


def test_korean_two_speaker_conversation_attribution():
    (r,) = asyncio.run(run_model(SETTINGS, [EVAL_DIR / "ko_conv_2.wav"]))
    print(json.dumps(r, ensure_ascii=False))
    turns = r["attribution"]["turn"]
    assert turns["attributed"] >= 0.9 * turns["n"]
    assert turns["correct"] == turns["attributed"]  # no wrong speaker on full turns
    assert r["der_model"]["der"] < 0.15
    assert {lab for lab, *_ in r["registered"]} == {"A", "B"}


def test_voice_session_closed_before_any_audio_does_not_fail_diarization():
    """A phone that starts and stops at once (no audio) used to make the worker step on an empty segment
    (IndexError -> step_failed -> a "diarization_failed" error shown to the user)."""
    import time
    from dataclasses import replace

    from fastapi.testclient import TestClient

    from app.main import create_app

    settings = replace(SETTINGS, voice_enabled=True, diar_enabled=True, access_token=None, session_db_path=None)
    with TestClient(create_app(settings)) as c:
        for _ in range(900):  # STT + diarization worker load
            st = c.get("/api/voice/status").json()
            if st["stt"]["state"] != "loading" and st["diarization"].get("state") not in (None, "loading", "starting"):
                break
            time.sleep(0.1)
        assert st["diarization"]["available"], st["diarization"]
        with c.websocket_connect("/api/voice/ws") as ws:
            ws.send_text(json.dumps({"type": "session.start", "protocol": 1, "sample_rate": 16000, "encoding": "pcm_s16le",
                                     "channels": 1, "language": "ko", "diarization": True, "client": {"chunk_ms": 40}}))
            events = []
            while True:
                e = ws.receive_json()
                events.append(e)
                if e["type"] == "session.ready":
                    ws.send_text(json.dumps({"type": "session.stop"}))
                if e["type"] == "session.stopped":
                    break
        assert not [e for e in events if e["type"] in ("session.error", "diarization.status")], events
