"""Live Voice pipeline tests with synthetic PCM, a scripted VAD and a mock STT engine (no GPU, no model)."""

import asyncio
import json
import logging
import struct
import threading
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.chat.service import ConversationService
from app.chat.session_store import SessionStore
from app.main import create_app
from app.voice.bus import UtteranceBus
from app.voice.protocol import SessionStart, UtteranceEvent
from app.voice.scheduler import SttScheduler
from app.voice.service import LiveVoiceService
from app.voice.session import MAX_QUEUED_MS, LiveVoiceSession
from app.voice.stt import SttResult, is_hallucination, trim_tail_repetition
from app.voice.vad import WINDOW_SAMPLES, SpeechEnd, SpeechStart, VadConfig, VadSegmenter
from tests.conftest import make_settings


def text_utterance(session_id: str, utterance_id: str, text: str, language: str | None = None, speaker: str | None = None) -> UtteranceEvent:
    """An utterance event from typed text instead of the microphone."""
    return UtteranceEvent(session_id=session_id, utterance_id=utterance_id, text=text, language=language, source="text", speaker=speaker)

SR = 16000


# ---------------------------------------------------------------- fixtures / fakes


def tone(ms: int, amp: float = 0.3, freq: float = 220.0) -> np.ndarray:
    t = np.arange(ms * SR // 1000) / SR
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def silence(ms: int) -> np.ndarray:
    return np.zeros(ms * SR // 1000, dtype=np.float32)


def energy_vad(window: np.ndarray) -> float:
    """Deterministic stand-in for Silero: loud = speech."""
    return 0.95 if float(np.sqrt(np.mean(window**2))) > 0.05 else 0.02


def frames(audio: np.ndarray, chunk_ms: int = 40, start_seq: int = 0) -> list[bytes]:
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2")
    n = chunk_ms * SR // 1000
    return [struct.pack("<I", start_seq + i) + pcm[o : o + n].tobytes() for i, o in enumerate(range(0, len(pcm), n))]


class FakeEngine:
    """Returns a transcript derived from the audio (its duration), records calls; optional delay."""

    name = "fake"
    device = "cpu"

    def __init__(self, delay: float = 0.0, text: str | None = None, language: str = "ko"):
        self.delay, self.text, self.language = delay, text, language
        self.calls: list[tuple[str, float, str | None]] = []
        self.lock = threading.Lock()

    def load(self) -> None:
        pass

    def transcribe(self, audio, language, final):
        with self.lock:
            self.calls.append(("final" if final else "partial", round(len(audio) / SR, 2), language))
        time.sleep(self.delay)
        text = self.text if self.text is not None else f"{'최종' if final else '부분'} {len(audio) / SR:.2f}초"
        return SttResult(text=text, language=language or self.language, language_probability=0.99)


def make_service(tmp_path, engine=None, **overrides) -> LiveVoiceService:
    settings = make_settings(
        voice_enabled=True, stt_warmup=False,
        stt_partial_interval_ms=200, vad_min_silence_ms=320, vad_speech_pad_ms=96, **overrides,
    )
    return LiveVoiceService(settings, engine or FakeEngine(), lambda: energy_vad)


def make_client(tmp_path, voice: LiveVoiceService) -> TestClient:
    settings = voice.settings
    service = ConversationService(SessionStore(5, 60), settings)
    return TestClient(create_app(settings, service, None, voice), raise_server_exceptions=False)


START = {"type": "session.start", "protocol": 1, "sample_rate": 16000, "encoding": "pcm_s16le", "channels": 1, "language": "ko", "client": {"input_sample_rate": 48000, "chunk_ms": 40}}


def receive_until(ws, type_: str, limit: int = 500) -> tuple[dict, list[dict]]:
    seen = []
    for _ in range(limit):
        event = ws.receive_json()
        seen.append(event)
        if event["type"] == type_:
            return event, seen
    raise AssertionError(f"no {type_}; got {[e['type'] for e in seen]}")


# ---------------------------------------------------------------- VAD segmenter state machine


def run_segmenter(audio: np.ndarray, config: VadConfig) -> tuple[VadSegmenter, list]:
    seg = VadSegmenter(config)
    events = []
    for i in range(0, len(audio) - len(audio) % WINDOW_SAMPLES, WINDOW_SAMPLES):
        w = audio[i : i + WINDOW_SAMPLES]
        events += seg.process(w, energy_vad(w))
    return seg, events


def test_vad_onset_offset_with_padding():
    cfg = VadConfig(min_speech_ms=96, min_silence_ms=320, speech_pad_ms=96)
    audio = np.concatenate([silence(512), tone(1024), silence(1024)])
    seg, events = run_segmenter(audio, cfg)
    assert [type(e) for e in events] == [SpeechStart, SpeechEnd]
    start, end = events
    # speech begins at 512 ms; pre-roll keeps up to 96 ms before it
    assert start.start_sample == (512 - 96) * SR // 1000
    # utterance keeps 96 ms of trailing padding after the last speech window
    assert end.end_sample == (512 + 1024 + 96) * SR // 1000
    assert end.reason == "silence" and len(end.audio) == end.end_sample - end.start_sample
    assert end.decided_sample - end.end_sample >= (320 - 96) * SR // 1000
    assert not seg.in_speech


def test_vad_ignores_blips_shorter_than_min_speech():
    cfg = VadConfig(min_speech_ms=200, min_silence_ms=320)
    audio = np.concatenate([silence(300), tone(64), silence(600), tone(64), silence(600)])
    _, events = run_segmenter(audio, cfg)
    assert events == []


def test_vad_short_utterance_and_pause_inside_speech():
    cfg = VadConfig(min_speech_ms=96, min_silence_ms=400)
    # a 200 ms pause is shorter than min_silence: one utterance, not two
    audio = np.concatenate([silence(200), tone(300), silence(200), tone(300), silence(800)])
    _, events = run_segmenter(audio, cfg)
    assert [type(e) for e in events] == [SpeechStart, SpeechEnd]


def test_vad_long_speech_is_split_without_losing_audio():
    cfg = VadConfig(min_speech_ms=96, min_silence_ms=320, speech_pad_ms=0, max_utterance_ms=3000)
    audio = np.concatenate([tone(7000), silence(800)])
    _, events = run_segmenter(audio, cfg)
    ends = [e for e in events if isinstance(e, SpeechEnd)]
    assert [e.reason for e in ends] == ["max_duration", "max_duration", "silence"]
    assert all(len(e.audio) <= 3000 * SR // 1000 for e in ends)
    # consecutive pieces are contiguous: nothing dropped, nothing duplicated
    for a, b in zip(ends, ends[1:]):
        assert b.start_sample == a.end_sample
    assert ends[-1].end_sample - ends[0].start_sample >= (7000 - 100) * SR // 1000


def test_vad_flush_finalizes_open_utterance_and_bounds_memory():
    cfg = VadConfig(min_speech_ms=96, max_utterance_ms=2000)
    seg, events = run_segmenter(tone(1500), cfg)
    assert seg.in_speech and seg.utterance_samples <= 2000 * SR // 1000
    end = seg.flush()
    assert isinstance(end, SpeechEnd) and end.reason == "stop" and not seg.in_speech
    assert seg.flush() is None


# ---------------------------------------------------------------- STT helpers / scheduler / bus


def test_hallucination_filter_only_matches_whole_text():
    assert is_hallucination("시청해주셔서 감사합니다.")
    assert is_hallucination("Thanks for watching!")
    assert not is_hallucination("오늘 시청해주셔서 감사합니다 그런데 질문이 있어요")


def test_partial_tail_repetition_is_trimmed():
    assert trim_tail_repetition("염소사육은 대중으로 사용하여 사용하여 사용") == "염소사육은 대중으로 사용하여"
    assert trim_tail_repetition("I think so I think so I think") == "I think so"
    assert trim_tail_repetition("no no no") == "no"
    assert trim_tail_repetition("염소 사육은 대략 1만 년 전에") == "염소 사육은 대략 1만 년 전에"
    assert trim_tail_repetition("that that is fine") == "that that is fine"  # repetition not at the end
    assert trim_tail_repetition("") == ""


def test_scheduler_prioritizes_finals_and_coalesces_partials():
    async def scenario():
        engine = FakeEngine(delay=0.05)
        sch = SttScheduler(engine, warmup=False)
        await sch.start()
        audio = np.zeros(SR, np.float32)
        blocker = sch.submit("final", "s1", audio, "ko")  # occupies the worker
        await asyncio.sleep(0.01)
        p1 = sch.submit("partial", "s1", audio[:8000], "ko")
        p2 = sch.submit("partial", "s1", audio[:12000], "ko")  # supersedes p1
        f2 = sch.submit("final", "s2", audio, "en")
        stale = sch.submit("partial", "s2", audio, "en", is_stale=lambda: True)
        assert await p1 is None
        await asyncio.gather(blocker, p2, f2, stale)
        kinds = [c[0] for c in engine.calls]
        assert kinds == ["final", "final", "partial"]  # final of s2 jumps ahead of pending partials
        assert engine.calls[2][1] == 0.75  # the newer partial snapshot was transcribed
        assert await stale is None and sch.skipped_partials == 2
        await sch.stop()

    asyncio.run(scenario())


def test_bus_accepts_asr_and_text_events_and_isolates_failures(caplog):
    async def scenario():
        bus = UtteranceBus()
        got: list[UtteranceEvent] = []

        async def on_final_utterance(event: UtteranceEvent) -> None:
            got.append(event)

        async def broken(event: UtteranceEvent) -> None:
            raise RuntimeError("consumer bug")

        bus.subscribe(on_final_utterance)
        bus.subscribe(broken)
        bus.publish(UtteranceEvent(session_id="s", utterance_id="utt_0001", text="안녕하세요", language="ko", audio_start_ms=0, audio_end_ms=900))
        bus.publish(text_utterance("sim", "turn_1", "simulated line", "en", speaker="A"))
        await bus.drain()
        return got

    with caplog.at_level(logging.WARNING):
        got = asyncio.run(scenario())
    assert [(e.source, e.text) for e in got] == [("asr", "안녕하세요"), ("text", "simulated line")]
    assert set(UtteranceEvent.model_fields) >= {"session_id", "utterance_id", "text", "language", "audio_start_ms", "audio_end_ms", "event_time"}
    assert "consumer bug" not in caplog.text and "안녕하세요" not in caplog.text


# ---------------------------------------------------------------- session: frames, buffering, partial -> final


def test_frame_validation_gaps_and_bounded_queue(tmp_path):
    async def scenario():
        sent = []

        async def send(event):
            sent.append(event)

        voice = make_service(tmp_path)
        session = LiveVoiceSession(
            "lv_test", SessionStart.model_validate(START), default_language="auto", default_vad=voice.default_vad(),
            vad_model=energy_vad, scheduler=voice.scheduler, bus=voice.bus, send=send,
            stt_info={}, partial_interval_ms=200, max_session_s=60,
        )
        assert session.enqueue_frame(b"\x00\x00\x00") == "invalid_frame"  # shorter than the header
        assert session.enqueue_frame(struct.pack("<I", 0) + b"\x00") == "invalid_frame"  # odd byte count
        assert session.enqueue_frame(struct.pack("<I", 0) + b"\x00" * 64001) == "invalid_frame"  # > 1 s
        good = frames(silence(40))[0]
        assert session.enqueue_frame(good) is None
        assert session.enqueue_frame(good) == "frame_out_of_order"  # same seq again
        assert session.enqueue_frame(frames(silence(40), start_seq=5)[0]) is None
        assert session.dropped_frames == 4  # seq 1..4 never arrived (client-side drop)
        # processor is not running: the queue fills up to MAX_QUEUED_MS, then frames are dropped and counted
        for f in frames(silence(MAX_QUEUED_MS + 2000), chunk_ms=100, start_seq=6):
            session.enqueue_frame(f)
        assert session.overruns > 0 and session.metrics()["queue_ms"] <= MAX_QUEUED_MS
        assert session.invalid_frames == 4

    asyncio.run(scenario())


def test_websocket_partial_then_final_exactly_once(tmp_path):
    engine = FakeEngine(delay=0.01)
    voice = make_service(tmp_path, engine)
    received: list[UtteranceEvent] = []

    async def on_final_utterance(event: UtteranceEvent) -> None:
        received.append(event)

    voice.bus.subscribe(on_final_utterance)
    with make_client(tmp_path, voice) as client, client.websocket_connect("/api/voice/ws") as ws:
        ws.send_text(json.dumps(START))
        ready, _ = receive_until(ws, "session.ready")
        sid = ready["session_id"]
        assert ready["protocol"] == 1 and ready["language"] == "ko" and ready["frame_header"] == "uint32le_seq"
        audio = np.concatenate([silence(300), tone(1500), silence(700)])
        for f in frames(audio):
            ws.send_bytes(f)
            time.sleep(0.02)  # ~2x real time; partials are paced by wall clock
        final, seen = receive_until(ws, "transcript.final")
        ws.send_text(json.dumps({"type": "session.stop"}))
        stopped, rest = receive_until(ws, "session.stopped")

    events = seen + rest
    types = [e["type"] for e in events]
    assert types.index("vad.speech_start") < types.index("vad.speech_end") < types.index("transcript.final")
    assert all(e["session_id"] == sid for e in events)
    seqs = [e["event_seq"] for e in events]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
    partials = [e for e in events if e["type"] == "transcript.partial"]
    assert partials, "expected at least one provisional partial"
    assert all(p["utterance_id"] == final["utterance_id"] for p in partials)
    assert [p["revision"] for p in partials] == list(range(1, len(partials) + 1))
    # no partial after the final of the same utterance
    assert types.index("transcript.final") > max(i for i, t in enumerate(types) if t == "transcript.partial")
    assert [e["type"] for e in events].count("transcript.final") == 1
    assert final["text"].startswith("최종") and final["language"] == "ko" and final["end_reason"] == "silence"
    assert final["start_ms"] < 300 and 1800 <= final["end_ms"] <= 2000
    assert final["latency_ms"] >= final["stt_ms"] >= 0 and isinstance(final["trigger_seq"], int)
    assert stopped["reason"] == "client_stop" and stopped["utterances"] == 1
    assert {"dropped_frames", "overruns", "vad_ms_per_window", "frame_interval_ms"} <= set(stopped["metrics"])
    # committed downstream exactly once (the final text, never a partial); nothing is written to disk
    assert [(e.utterance_id, e.text) for e in received] == [(final["utterance_id"], final["text"])]
    assert not (tmp_path / "data").exists()
    assert all(c[2] == "ko" for c in engine.calls)  # configured language passed to the engine


def test_stop_flushes_utterance_in_progress(tmp_path):
    voice = make_service(tmp_path)
    with make_client(tmp_path, voice) as client, client.websocket_connect("/api/voice/ws") as ws:
        ws.send_text(json.dumps(START))
        receive_until(ws, "session.ready")
        for f in frames(np.concatenate([silence(200), tone(800)])):  # still talking when stop arrives
            ws.send_bytes(f)
        ws.send_text(json.dumps({"type": "session.stop"}))
        _, events = receive_until(ws, "session.stopped")
    end = next(e for e in events if e["type"] == "vad.speech_end")
    final = next(e for e in events if e["type"] == "transcript.final")
    assert end["reason"] == "stop" and final["end_reason"] == "stop"


def test_disconnect_cleans_up_and_still_commits(tmp_path):
    voice = make_service(tmp_path, FakeEngine(delay=0.05))
    committed: list[UtteranceEvent] = []

    async def on_final(event: UtteranceEvent) -> None:
        committed.append(event)

    voice.bus.subscribe(on_final)
    with make_client(tmp_path, voice) as client:
        with client.websocket_connect("/api/voice/ws") as ws:
            ws.send_text(json.dumps(START))
            ready, _ = receive_until(ws, "session.ready")
            session = voice.sessions[ready["session_id"]]
            for f in frames(np.concatenate([silence(200), tone(800)])):
                ws.send_bytes(f)
            receive_until(ws, "vad.speech_start")
        # connection dropped without session.stop
        for _ in range(200):
            if not voice.sessions and session.closed and committed:
                break
            time.sleep(0.01)
        assert voice.sessions == {}
        assert session.stop_reason == "disconnect" and session.closed
        assert [e.session_id for e in committed] == [ready["session_id"]]  # open utterance was committed (not sent)


def test_parallel_sessions_have_separate_state(tmp_path):
    voice = make_service(tmp_path, FakeEngine(delay=0.005))
    with make_client(tmp_path, voice) as client:
        with client.websocket_connect("/api/voice/ws") as a, client.websocket_connect("/api/voice/ws") as b:
            a.send_text(json.dumps(START))
            b.send_text(json.dumps(START | {"language": "en"}))
            ra, _ = receive_until(a, "session.ready")
            rb, _ = receive_until(b, "session.ready")
            assert ra["session_id"] != rb["session_id"] and len(voice.sessions) == 2
            # A speaks 600 ms, B speaks 1500 ms, interleaved frame by frame
            fa = frames(np.concatenate([silence(200), tone(600), silence(700)]))
            fb = frames(np.concatenate([silence(200), tone(1500), silence(700)]))
            for i in range(max(len(fa), len(fb))):
                if i < len(fa):
                    a.send_bytes(fa[i])
                if i < len(fb):
                    b.send_bytes(fb[i])
            final_a, ev_a = receive_until(a, "transcript.final")
            final_b, ev_b = receive_until(b, "transcript.final")
    assert all(e["session_id"] == ra["session_id"] for e in ev_a)
    assert all(e["session_id"] == rb["session_id"] for e in ev_b)
    assert final_a["language"] == "ko" and final_b["language"] == "en"
    assert final_b["end_ms"] - final_b["start_ms"] > final_a["end_ms"] - final_a["start_ms"] + 600


def test_long_session_keeps_buffers_bounded(tmp_path):
    """Two minutes of continuous speech-like audio: utterances are split, buffers never exceed the limits."""
    voice = make_service(tmp_path, FakeEngine(text="계속 말하는 중"), vad_max_utterance_ms=5000)
    with make_client(tmp_path, voice) as client, client.websocket_connect("/api/voice/ws") as ws:
        ws.send_text(json.dumps(START))
        receive_until(ws, "session.ready")
        session = next(iter(voice.sessions.values()))
        peak = 0
        for i, f in enumerate(frames(tone(120_000), chunk_ms=100)):
            ws.send_bytes(f)
            # ~25x real time. Unpaced, a momentarily slow processor overflows the bounded 5 s inbound queue and
            # frames are (correctly) dropped as overruns, which made this test flaky; overload is covered by
            # test_frame_validation_gaps_and_bounded_queue.
            time.sleep(0.004)
            if i % 50 == 0:
                peak = max(peak, session.metrics()["utterance_ms"])
        ws.send_text(json.dumps({"type": "session.stop"}))
        stopped, events = receive_until(ws, "session.stopped", limit=5000)
    finals = [e for e in events if e["type"] == "transcript.final"]
    assert len(finals) >= 120 / 5 and peak <= 5000
    assert [e["end_reason"] for e in finals[:-1]] == ["max_duration"] * (len(finals) - 1)
    assert stopped["metrics"]["overruns"] == 0 and stopped["audio_ms"] == 120_000


# ---------------------------------------------------------------- handshake, access, limits, compatibility


def test_handshake_and_access_rules(tmp_path):
    voice = make_service(tmp_path, voice_max_sessions=1)
    with make_client(tmp_path, voice) as client:
        with client.websocket_connect("/api/voice/ws") as ws:
            ws.send_text(json.dumps({"type": "session.start", "protocol": 2}))
            err = ws.receive_json()
            assert err["type"] == "session.error" and err["code"] == "invalid_handshake" and err["fatal"]
        with client.websocket_connect("/api/voice/ws") as ws:
            ws.send_bytes(b"\x00" * 10)  # audio before session.start
            assert ws.receive_json()["code"] == "invalid_handshake"
        # cross-site page in the same browser: refused before accept
        with pytest.raises(Exception):
            with client.websocket_connect("/api/voice/ws", headers={"origin": "https://evil.example"}) as ws:
                ws.receive_json()
        # same-origin page (served by this server through the tunnel) is fine
        with client.websocket_connect("/api/voice/ws", headers={"origin": "http://testserver"}) as ws:
            ws.send_text(json.dumps(START))
            assert receive_until(ws, "session.ready")[0]["type"] == "session.ready"
            with client.websocket_connect("/api/voice/ws") as ws2:  # session limit = 1
                ws2.send_text(json.dumps(START))
                assert ws2.receive_json()["code"] == "too_many_sessions"
            ws.send_text(json.dumps({"type": "session.config", "language": "en", "vad": {"min_silence_ms": 500}}))
            configured, _ = receive_until(ws, "session.configured")
            assert configured["language"] == "en" and configured["vad"]["min_silence_ms"] == 500
            ws.send_text(json.dumps({"type": "session.config", "vad": {"threshold": 5}}))
            assert receive_until(ws, "session.error")[0]["code"] == "invalid_message"


def test_access_token_is_checked_in_session_start(tmp_path):
    # With TOPICFLOW_ACCESS_TOKEN set, the socket needs the token inside session.start (never in the URL);
    # HTTP voice routes need the Bearer header like every other /api route.
    voice = make_service(tmp_path, access_token="tok-123456")
    with make_client(tmp_path, voice) as client:
        assert client.get("/api/voice/status").status_code == 401
        assert client.get("/api/voice/status", headers={"Authorization": "Bearer tok-123456"}).status_code == 200
        for token in (None, "wrong"):
            with client.websocket_connect("/api/voice/ws") as ws:
                ws.send_text(json.dumps({**START, **({"token": token} if token else {})}))
                err = ws.receive_json()
                assert err["type"] == "session.error" and err["code"] == "unauthorized" and err["fatal"]
        assert not voice.sessions
        with client.websocket_connect("/api/voice/ws") as ws:
            ws.send_text(json.dumps({**START, "token": "tok-123456"}))
            assert receive_until(ws, "session.ready")[0]["type"] == "session.ready"


def test_token_field_is_ignored_without_a_server_token(tmp_path):
    voice = make_service(tmp_path)
    with make_client(tmp_path, voice) as client, client.websocket_connect("/api/voice/ws") as ws:
        ws.send_text(json.dumps({**START, "token": "anything"}))
        assert receive_until(ws, "session.ready")[0]["type"] == "session.ready"


def test_voice_disabled_keeps_existing_api_working(tmp_path):
    settings = make_settings()  # voice_enabled=False
    client = TestClient(create_app(settings, ConversationService(SessionStore(5, 60), settings)), raise_server_exceptions=False)
    with client:
        health = client.get("/api/health").json()
        assert health["voice"] is False and health["status"] == "ok"
        assert client.get("/api/voice/status").json()["available"] is False
        assert client.post("/api/shared").status_code == 201
        with client.websocket_connect("/api/voice/ws") as ws:
            assert ws.receive_json()["code"] == "voice_unavailable"
    assert not (tmp_path / "data").exists()


def test_status_reports_configuration(tmp_path):
    voice = make_service(tmp_path)
    with make_client(tmp_path, voice) as client:
        status = client.get("/api/voice/status").json()
        assert status["available"] and status["protocol"] == 1
        assert status["stt"]["internal_vad_filter"] is False and status["vad"]["min_silence_ms"] == 320
        assert client.get("/api/health").json()["voice"] is True


def test_second_stop_waits_for_the_stop_already_running(tmp_path):
    """The max-duration stop runs as its own task; a disconnect arriving meanwhile must not return (and let the
    caller release the session) before that stop has committed the last utterance."""
    async def scenario():
        sent = []

        async def send(event):
            sent.append(event)

        voice = make_service(tmp_path, FakeEngine(delay=0.3))
        await voice.start()
        session = LiveVoiceSession(
            "lv_stop", SessionStart.model_validate(START), default_language="auto", default_vad=voice.default_vad(),
            vad_model=energy_vad, scheduler=voice.scheduler, bus=voice.bus, send=send,
            stt_info={}, partial_interval_ms=200, max_session_s=60,
        )
        await session.open()
        for f in frames(np.concatenate([silence(200), tone(800)])):  # still talking
            session.enqueue_frame(f)
        first = asyncio.create_task(session.stop("max_session_duration"))
        await asyncio.sleep(0.01)
        await session.abort("disconnect")
        done_when_abort_returned = first.done()
        await first
        await voice.stop()
        return done_when_abort_returned, sent

    done, sent = asyncio.run(scenario())
    assert done
    assert [e["type"] for e in sent].count("transcript.final") == 1
    assert sent[-1]["type"] == "session.stopped" and sent[-1]["reason"] == "max_session_duration"


def test_joined_phone_opens_the_voice_socket_until_revoked(tmp_path):
    # a phone that joined a session by QR code uses its device token in session.start instead of the access token;
    # revoking it on the dashboard refuses new sockets and closes the open one at once
    voice = make_service(tmp_path, access_token="tok-123456")
    auth = {"Authorization": "Bearer tok-123456"}
    with make_client(tmp_path, voice) as client:
        sid = client.post("/api/shared", headers=auth).json()["session_id"]
        token = client.post(f"/api/shared/{sid}/join-token", headers=auth).json()["join_token"]
        joined = client.post("/api/mobile/join", json={"token": token, "label": "테스트 폰"}).json()
        phone = joined["device_token"]
        with client.websocket_connect("/api/voice/ws") as ws:
            ws.send_text(json.dumps({**START, "token": phone}))
            assert receive_until(ws, "session.ready")[0]["type"] == "session.ready"
        with client.websocket_connect("/api/voice/ws") as ws:
            ws.send_text(json.dumps({**START, "token": phone[:-2] + "xx"}))
            assert ws.receive_json()["code"] == "unauthorized"
        with client.websocket_connect("/api/voice/ws") as ws:
            ws.send_text(json.dumps({**START, "token": phone}))
            receive_until(ws, "session.ready")
            assert client.delete(f"/api/devices/{joined['device_id']}", headers=auth).status_code == 204
            event, _ = receive_until(ws, "session.error")
            assert event["code"] == "revoked" and event["fatal"] is True
        with client.websocket_connect("/api/voice/ws") as ws:
            ws.send_text(json.dumps({**START, "token": phone}))
            assert ws.receive_json()["code"] == "unauthorized"


def test_phone_joined_before_roles_cannot_open_the_voice_socket(tmp_path):
    voice = make_service(tmp_path, access_token="tok-123456")
    with make_client(tmp_path, voice) as client:
        client.app.state.devices.db.add_device("aaaaaaaaaaaa", "legacy-phone-token-0123456789", "옛 폰", session_id=None)
        with client.websocket_connect("/api/voice/ws") as ws:
            ws.send_text(json.dumps({**START, "token": "legacy-phone-token-0123456789"}))
            assert ws.receive_json()["code"] == "unauthorized"
