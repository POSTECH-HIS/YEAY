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
