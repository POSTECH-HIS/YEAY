"""End-to-end Live Voice test with the REAL pipeline: WebSocket -> Silero VAD -> faster-whisper on the GPU.

Needs the voice dependencies, a GPU and the audio fixtures:
    .venv/bin/python ../scripts/fetch_voice_fixtures.py
    .venv/bin/python -m pytest -m integration tests/test_integration_stt.py -s

Model/device come from backend/.env (STT_MODEL, STT_DEVICE_INDEX, ...). Audio is streamed at 4x real time in
40 ms frames with 1 s of leading/trailing silence, in auto language mode.
"""

import json
import struct
import time
import wave
from dataclasses import replace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.chat.service import ConversationService
from app.chat.session_store import SessionStore
from app.config import Settings
from app.main import create_app
from app.voice.diagnose import FIXTURES, cer

pytestmark = pytest.mark.integration

pytest.importorskip("faster_whisper")
if not (FIXTURES / "manifest.json").is_file():
    pytest.skip("audio fixtures missing: run scripts/fetch_voice_fixtures.py", allow_module_level=True)

MANIFEST = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
SPEED = 4.0


def pcm_frames(path, chunk_ms=40):
    with wave.open(str(path), "rb") as w:
        speech = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
    pad = np.zeros(16000, dtype="<i2")
    pcm = np.concatenate([pad, speech, pad])
    n = chunk_ms * 16
    return [struct.pack("<I", i) + pcm[o : o + n].tobytes() for i, o in enumerate(range(0, len(pcm), n))]


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    # loopback test client, no token; in-memory sessions (never the real history database)
    settings = replace(Settings.from_env(), voice_enabled=True, access_token=None, session_db_path=None)
    app = create_app(settings, ConversationService(SessionStore(5, 60), settings))
    with TestClient(app) as c:
        for _ in range(600):  # model load + warm-up
            state = c.get("/api/voice/status").json()["stt"]["state"]
            if state != "loading":
                break
            time.sleep(0.1)
        assert state == "ready", c.get("/api/voice/status").json()
        yield c


@pytest.mark.parametrize("item", MANIFEST, ids=[m["file"] for m in MANIFEST])
def test_stream_fixture_auto_language(client, item):
    start = {"type": "session.start", "protocol": 1, "sample_rate": 16000, "encoding": "pcm_s16le", "channels": 1, "language": "auto"}
    events = []
    with client.websocket_connect("/api/voice/ws") as ws:
        ws.send_text(json.dumps(start))
        assert ws.receive_json()["type"] == "session.ready"
        for frame in pcm_frames(FIXTURES / item["file"]):
            ws.send_bytes(frame)
            time.sleep(0.04 / SPEED)
        ws.send_text(json.dumps({"type": "session.stop"}))
        while True:
            event = ws.receive_json()
            events.append(event)
            if event["type"] == "session.stopped":
                break
    finals = [e for e in events if e["type"] == "transcript.final"]
    partials = [e for e in events if e["type"] == "transcript.partial"]
    text = " ".join(f["text"] for f in finals)
    error_rate = cer(item["reference"], text)
    print(
        f"\n{item['file']}: {len(finals)} final(s), {len(partials)} partial(s), lang {[f['language'] for f in finals]},"
        f" CER {error_rate:.3f}, final latency {[f['latency_ms'] for f in finals]} ms, stt {[f['stt_ms'] for f in finals]} ms"
        f"\n  {text}"
    )
    assert finals and all(f["language"] == item["language"] for f in finals)
    assert error_rate < 0.15
    assert not [e for e in events if e["type"] == "session.error"]
