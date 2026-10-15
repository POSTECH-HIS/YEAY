"""Speaker diarization logic and protocol tests (no GPU, no model).

Acoustic accuracy is NOT tested here: it is measured on real recordings with app.voice.diar_eval. These tests
use a fake diarization backend in which each "voice" is a tone frequency (220 Hz = model speaker 0, 440 Hz = 1,
880 Hz = 2) and which emits frames with the same chunk + right-context timing as the real worker. That makes
the protocol, alignment, identity, revision and isolation logic deterministic.
"""

import asyncio
import json
import sqlite3
import time

import numpy as np
import pytest

from app.voice.diarization import FRAME_SAMPLES, DiarConfig, SessionDiarizer, SpeakerManager, SpeakerTimeline
from app.voice.protocol import SpeakerRevisionEvent
from app.voice.service import LiveVoiceService
from app.voice.store import SCHEMA, VoiceStore
from tests.conftest import make_settings
from tests.test_voice import START, FakeEngine, energy_vad, frames, make_client, receive_until, silence, tone

SR = 16000
VOICE = {0: 220.0, 1: 440.0, 2: 880.0}


def voice(k: int, ms: int) -> np.ndarray:
    return tone(ms, freq=VOICE[k])


def both(k1: int, k2: int, ms: int) -> np.ndarray:
    return (tone(ms, amp=0.2, freq=VOICE[k1]) + tone(ms, amp=0.2, freq=VOICE[k2])).astype(np.float32)


class FakeDiarBackend:
    """Deterministic stand-in for the Sortformer worker (per-session state, chunked emission, close/flush)."""

    def __init__(self, chunk: int = 6, right: int = 7, embed: bool = False):
        self.state = "ready"
        self.chunk, self.right, self.embed = chunk, right, embed
        self.streams: dict[str, dict] = {}
        self.opened: list[str] = []
        self.closed: list[tuple[str, bool]] = []

    def info(self) -> dict:
        return {"engine": "fake", "model": "fake-sortformer", "device": "cpu", "state": self.state, "chunk_ms": self.chunk * 80,
                "input_latency_ms": (self.chunk + self.right) * 80, "embed_model": "fake-titanet" if self.embed else None}

    async def open(self, sid, on_preds, on_failed, on_spk=None) -> None:
        self.streams[sid] = {"buf": np.zeros(0, np.float32), "next": 0, "cbs": (on_preds, on_failed, on_spk)}
        self.opened.append(sid)

    def feed(self, sid: str, pcm: bytes) -> None:
        st = self.streams.get(sid)
        if st is None:
            return
        st["buf"] = np.concatenate([st["buf"], np.frombuffer(pcm, "<i2").astype(np.float32) / 32768])
        self._emit(st, final=False)

    async def close(self, sid: str, flush: bool, timeout_s: float = 10) -> None:
        st = self.streams.pop(sid, None)
        if st is not None and flush:
            self._emit(st, final=True)
        self.closed.append((sid, flush))

    def fail(self, sid: str) -> None:
        self.streams.pop(sid)["cbs"][1]("diarization_failed")

    def similarity(self, sid: str, counts, sim) -> None:
        self.streams[sid]["cbs"][2](counts, sim)

    def _emit(self, st: dict, final: bool) -> None:
        n_frames = len(st["buf"]) // FRAME_SAMPLES
        while True:
            if final:
                n = min(self.chunk, n_frames - st["next"])
                if n <= 0:
                    return
            else:
                if n_frames < st["next"] + self.chunk + self.right:
                    return
                n = self.chunk
            f0 = st["next"]
            probs = np.array([self._probs(st["buf"][f * FRAME_SAMPLES : (f + 1) * FRAME_SAMPLES]) for f in range(f0, f0 + n)], np.float32)
            st["next"] += n
            st["cbs"][0](f0, probs, 1.0)

    @staticmethod
    def _probs(x: np.ndarray) -> list[float]:
        t = np.arange(len(x)) / SR
        out = []
        for k in range(4):
            if k not in VOICE:
                out.append(0.01)
                continue
            amp = 2 * abs(np.dot(x, np.exp(-2j * np.pi * VOICE[k] * t))) / len(x)
            out.append(0.92 if amp > 0.08 else 0.03)
        return out


def make_diar_service(tmp_path, diar, engine=None, **overrides) -> LiveVoiceService:
    settings = make_settings(**{
        "voice_enabled": True, "voice_db_path": tmp_path / "data" / "voice.db", "stt_warmup": False, "stt_partial_interval_ms": 200,
        "vad_min_silence_ms": 320, "vad_speech_pad_ms": 96, "diar_enabled": True, "diar_final_wait_ms": 3000, "diar_register_min_ms": 480,
        "diar_confirm_min_ms": 400, **overrides,
    })
    return LiveVoiceService(settings, engine or FakeEngine(), lambda: energy_vad, diar=diar)


def stream(ws, audio: np.ndarray, pace: float = 0.02, start_seq: int = 0) -> int:
    fs = frames(audio, start_seq=start_seq)
    for f in fs:
        ws.send_bytes(f)
        time.sleep(pace)
    return start_seq + len(fs)


def run_session(client, audio: np.ndarray, start: dict | None = None, pace: float = 0.02) -> tuple[dict, list[dict]]:
    with client.websocket_connect("/api/voice/ws") as ws:
        ws.send_text(json.dumps(start or START))
        ready, _ = receive_until(ws, "session.ready")
        stream(ws, audio, pace)
        ws.send_text(json.dumps({"type": "session.stop"}))
        _, events = receive_until(ws, "session.stopped", limit=3000)
    return ready, events


def finals(events: list[dict]) -> list[dict]:
    return [e for e in events if e["type"] == "transcript.final"]


# ---------------------------------------------------------------- speaker manager (scripted probabilities)


def probs_for(spans: list[tuple[int | None, int]]) -> np.ndarray:
    """[(model speaker or None for silence, frames)] -> probability frames."""
    rows = []
    for k, n in spans:
        row = [0.02] * 4
        if k is not None:
            row[k] = 0.9
        rows += [row] * n
    return np.array(rows, np.float32)


def feed(manager: SpeakerManager, timeline: SpeakerTimeline, probs: np.ndarray) -> list[dict]:
    f0 = timeline.frames_done
    timeline.append(f0, probs)
    return manager.update(f0, probs)


def span_samples(frame_a: int, frame_b: int) -> tuple[int, int]:
    return frame_a * FRAME_SAMPLES, frame_b * FRAME_SAMPLES


def test_labels_follow_voices_not_turn_order():
    m, tl = SpeakerManager(DiarConfig(register_min_ms=480)), SpeakerTimeline()
    # model speaker 1 talks first, then speaker 1 again, then 0, then 1: A = first confident voice (model 1)
    plan = [(1, 20), (None, 8), (1, 15), (None, 8), (0, 20), (None, 8), (1, 12)]
    events = feed(m, tl, probs_for(plan))
    assert [(e["speaker_id"], e["model_speaker"]) for e in events if e["type"] == "registered"] == [("A", 1), ("B", 0)]
    pos, got = 0, []
    for k, n in plan:
        if k is not None:
            got.append(m.attribute(tl, *span_samples(pos, pos + n)).speaker_id)
        pos += n
    assert got == ["A", "A", "B", "A"]  # consecutive turns of the same voice keep its label
    changes = [(e["from"], e["to"]) for e in events if e["type"] == "change"]
    assert changes == [(None, "A"), ("A", "B"), ("B", "A")]


def test_short_and_tiny_utterances_are_never_confirmed():
    m, tl = SpeakerManager(DiarConfig(register_min_ms=480, confirm_min_ms=800)), SpeakerTimeline()
    feed(m, tl, probs_for([(0, 20), (None, 5), (1, 20), (None, 5), (0, 5), (None, 5), (1, 1), (None, 5)]))
    ack = m.attribute(tl, *span_samples(50, 55))  # 400 ms "네" of speaker 0
    assert ack.speaker_id == "A" and ack.status == "provisional" and ack.reason == "short"
    blip = m.attribute(tl, *span_samples(60, 61))  # 80 ms: no usable evidence
    assert blip.speaker_id == "unknown" and blip.status == "unknown" and blip.reason == "no_speaker_activity"


def test_two_speakers_in_one_utterance_are_marked_ambiguous_with_segments():
    m, tl = SpeakerManager(DiarConfig(register_min_ms=480)), SpeakerTimeline()
    feed(m, tl, probs_for([(0, 15), (None, 5), (1, 15), (None, 5), (0, 12), (1, 12)]))  # fast A->B change, no pause
    a = m.attribute(tl, *span_samples(40, 64))
    assert a.speaker_id == "unknown" and a.reason == "multiple_speakers"
    assert [s["speaker"] for s in a.segments] == ["A", "B"]
    assert a.segments[0]["end_ms"] <= a.segments[1]["start_ms"]


def test_overlap_is_measured_and_dominant_speaker_kept():
    m, tl = SpeakerManager(DiarConfig(register_min_ms=480)), SpeakerTimeline()
    feed(m, tl, probs_for([(0, 15), (None, 5), (1, 15), (None, 5)]))
    p = probs_for([(0, 20)])
    p[8:11, 1] = 0.9  # 240 ms of B talking over A
    feed(m, tl, p)
    a = m.attribute(tl, *span_samples(40, 60))
    assert a.speaker_id == "A" and a.overlap_ms == 240
    assert any(s["speaker"] == "overlap" for s in a.segments)


def test_long_silence_keeps_identities():
    m, tl = SpeakerManager(DiarConfig(register_min_ms=480)), SpeakerTimeline()
    feed(m, tl, probs_for([(0, 20), (None, 5), (1, 20), (None, 120 * 1000 // 80), (1, 15), (None, 5), (0, 15)]))
    n = tl.frames_done
    assert m.attribute(tl, *span_samples(n - 35, n - 20)).speaker_id == "B"
    assert m.attribute(tl, *span_samples(n - 15, n)).speaker_id == "A"


def test_split_voice_is_merged_by_similarity_and_third_voice_stays_unknown():
    cfg = DiarConfig(register_min_ms=480, same_speaker_sim=0.6)
    m, tl = SpeakerManager(cfg), SpeakerTimeline()
    m.use_embeddings = True
    sim = [[1.0, 0.2, 0.25, 0.1], [0.2, 1.0, 0.9, 0.15], [0.25, 0.9, 1.0, 0.1], [0.1, 0.15, 0.1, 1.0]]
    feed(m, tl, probs_for([(0, 20), (None, 5)]))
    assert m.update_similarity([1, 0, 0, 0], sim)[0]["speaker_id"] == "A"
    feed(m, tl, probs_for([(2, 20), (None, 5)]))  # B's first turn arrives on model speaker 2
    assert m.update_similarity([1, 0, 1, 0], sim)[0] | {} == {"type": "registered", "speaker_id": "B", "model_speaker": 2, "at_ms": 4000, "alias": False, "similarity": 0.25}
    feed(m, tl, probs_for([(1, 20), (None, 5)]))  # ... then the model moves that voice to speaker 1
    ev = m.update_similarity([1, 1, 1, 0], sim)
    assert ev == [{"type": "registered", "speaker_id": "B", "model_speaker": 1, "at_ms": 6000, "alias": True, "similarity": 0.9}]
    assert m.attribute(tl, *span_samples(50, 70)).speaker_id == "B" and m.n_labels == 2
    feed(m, tl, probs_for([(3, 20), (None, 5)]))  # a different, third voice: never a third label
    m.update_similarity([1, 1, 1, 1], sim)
    third = m.attribute(tl, *span_samples(75, 95))
    assert third.speaker_id == "unknown" and third.reason == "extra_speaker" and m.n_labels == 2


def test_without_similarity_a_split_is_reported_as_extra_speaker_not_relabelled():
    m, tl = SpeakerManager(DiarConfig(register_min_ms=480)), SpeakerTimeline()
    feed(m, tl, probs_for([(0, 20), (None, 5), (2, 20), (None, 5), (1, 20), (None, 5)]))
    assert m.labels == {0: "A", 2: "B"}
    assert m.attribute(tl, *span_samples(50, 70)).reason == "extra_speaker"


def test_multi_minute_conversation_keeps_two_stable_labels():
    rng = np.random.default_rng(3)
    cfg = DiarConfig(register_min_ms=1200)
    m, tl = SpeakerManager(cfg), SpeakerTimeline()
    plan, spk = [], 0
    while sum(n for _, n in plan) < 5 * 60 * 1000 // 80:
        plan.append((spk, int(rng.integers(5, 120))))  # 0.4 - 9.6 s turns
        plan.append((None, int(rng.integers(1, 30))))
        if rng.random() < 0.65:  # mostly alternate, sometimes the same speaker continues
            spk = 1 - spk
    feed(m, tl, probs_for(plan))
    pos, truth, got = 0, [], []
    for k, n in plan:
        if k is not None and n * 80 >= cfg.confirm_min_ms:
            truth.append(k)
            got.append(m.attribute(tl, *span_samples(pos, pos + n)).speaker_id)
        pos += n
    mapping = {v: k for k, v in m.labels.items()}
    assert set(got) == {"A", "B"} and [mapping[g] for g in got] == truth


def test_timeline_is_contiguous_and_bounded():
    tl = SpeakerTimeline(max_frames=100)
    tl.append(0, probs_for([(0, 60)]))
    with pytest.raises(ValueError):
        tl.append(70, probs_for([(0, 6)]))
    tl.append(60, probs_for([(1, 90)]))
    assert tl.frames_done == 150 and len(tl.latest(1000)) == 100
    first, w = tl.window(0, 150)
    assert first == 50 and len(w) == 100


def test_session_diarizer_revises_unregistered_speaker_and_keeps_utterance_id():
    async def scenario():
        backend = FakeDiarBackend()
        emitted = []
        d = SessionDiarizer("s1", backend, DiarConfig(register_min_ms=2000), lambda t, f: emitted.append((t, f)))
        await d.open()
        pcm = lambda a: (np.clip(a, -1, 1) * 32767).astype("<i2").tobytes()
        d.feed(pcm(np.concatenate([voice(0, 2500), silence(500)])))
        d.feed(pcm(np.concatenate([voice(1, 1200), silence(1200)])))  # B's first utterance: not enough to register
        s, e = int(3.0 * SR), int(4.2 * SR)
        await d.wait_covered(e, 1)
        first = d.attribute(s, e)
        assert first.speaker_id == "unknown" and first.reason == "unconfirmed_speaker"
        d.track("utt_0002", s, e, first, time.monotonic())
        d.feed(pcm(np.concatenate([voice(1, 1500), silence(1500)])))  # B keeps talking -> registers
        await d.close(flush=True)
        revised = [f for t, f in emitted if t == "speaker.revised"]
        assert len(revised) == 1 and revised[0]["utterance_id"] == "utt_0002"
        assert revised[0]["previous"] == {"speaker_id": "unknown", "speaker_status": "unknown"}
        assert revised[0]["speaker_id"] == "B" and revised[0]["speaker_status"] == "confirmed"
        assert d.metrics()["revisions"] == 1 and d.metrics()["pending_revisions"] == 0

    asyncio.run(scenario())


# ---------------------------------------------------------------- WebSocket protocol with the fake backend


def test_ws_alternating_and_consecutive_turns_with_partial_final_alignment(tmp_path):
    diar = FakeDiarBackend()
    voice_svc = make_diar_service(tmp_path, diar)
    audio = np.concatenate([silence(300), voice(0, 1500), silence(700), voice(1, 1500), silence(700), voice(1, 1200), silence(700), voice(0, 1200), silence(900)])
    with make_client(tmp_path, voice_svc) as client:
        ready, events = run_session(client, audio)
    assert ready["diarization"]["enabled"] is True and ready["diarization"]["max_speakers"] == 2
    fs = finals(events)
    assert [f["speaker_id"] for f in fs] == ["A", "B", "B", "A"]
    assert all(f["speaker_status"] == "confirmed" for f in fs)
    assert all(f["audio_start_ms"] == f["start_ms"] and f["audio_end_ms"] == f["end_ms"] for f in fs)
    assert all(f["diar_wait_ms"] >= 0 and f["speaker_confidence"] > 0.5 for f in fs)
    partials = [e for e in events if e["type"] == "transcript.partial"]
    assert partials and all(p["speaker_status"] in ("provisional", "unknown") for p in partials)
    # partials of an utterance never carry the other speaker's label
    by_utt = {f["utterance_id"]: f["speaker_id"] for f in fs}
    assert all(p["speaker_id"] in (by_utt[p["utterance_id"]], "unknown") for p in partials)
    reg = [(e["speaker_id"], e["model_speaker"]) for e in events if e["type"] == "speaker.registered"]
    assert reg == [("A", 0), ("B", 1)]
    changes = [(e["from"], e["to"]) for e in events if e["type"] == "speaker.change"]
    assert changes == [(None, "A"), ("A", "B"), ("B", "A")]
    stopped = events[-1]
    assert stopped["metrics"]["diar"]["speakers"] == 2 and stopped["metrics"]["diar"]["label_latency_ms_avg"] is not None
    assert diar.closed == [(ready["session_id"], True)] and not diar.streams
    rows = VoiceStore(voice_svc.settings.voice_db_path).utterances(ready["session_id"])
    assert [r["speaker_id"] for r in rows] == ["A", "B", "B", "A"] and all(r["corrected_speaker"] is None for r in rows)
    assert json.loads(rows[0]["speaker_segments"])[0]["speaker"] == "A"


def test_ws_short_ack_mixed_and_overlap(tmp_path):
    voice_svc = make_diar_service(tmp_path, FakeDiarBackend(), diar_confirm_min_ms=800)
    audio = np.concatenate([
        silence(300), voice(0, 1500), silence(700), voice(1, 1500), silence(700),
        voice(0, 300), silence(700),  # short acknowledgment by A
        voice(0, 1200), voice(1, 1200), silence(700),  # A then B with no pause: one VAD segment, two speakers
        voice(1, 600), both(0, 1, 300), voice(1, 600), silence(900),  # B with A briefly talking over
    ])
    with make_client(tmp_path, voice_svc) as client:
        _, events = run_session(client, audio)
    fs = finals(events)
    assert [f["speaker_id"] for f in fs[:2]] == ["A", "B"]
    ack, mixed, overlap = fs[2], fs[3], fs[4]
    assert ack["speaker_status"] != "confirmed" and ack["speaker_id"] in ("A", "unknown")  # never B by turn order
    assert mixed["speaker_id"] == "unknown" and mixed["speaker_reason"] == "multiple_speakers"
    assert [s["speaker"] for s in mixed["speaker_segments"] if s["speaker"] != "overlap"] == ["A", "B"]
    assert overlap["speaker_id"] == "B" and overlap["overlap_ms"] > 0


def test_ws_revision_event_store_and_bus(tmp_path):
    voice_svc = make_diar_service(tmp_path, FakeDiarBackend(), diar_register_min_ms=2000)
    revisions: list[SpeakerRevisionEvent] = []

    async def on_revision(ev: SpeakerRevisionEvent) -> None:
        revisions.append(ev)

    voice_svc.bus.subscribe_revisions(on_revision)
    audio = np.concatenate([silence(300), voice(0, 2500), silence(700), voice(1, 1200), silence(700), voice(1, 1500), silence(900)])
    with make_client(tmp_path, voice_svc) as client:
        ready, events = run_session(client, audio)
    fs = finals(events)
    assert [f["speaker_id"] for f in fs] == ["A", "unknown", "B"]
    assert fs[1]["speaker_reason"] == "unconfirmed_speaker"
    rev = [e for e in events if e["type"] == "speaker.revised"]
    assert len(rev) == 1 and rev[0]["utterance_id"] == fs[1]["utterance_id"] and rev[0]["speaker_id"] == "B"
    assert [e["type"] for e in events].count("transcript.final") == 3  # the final was not re-sent
    assert [(r.utterance_id, r.kind, r.speaker) for r in revisions] == [(fs[1]["utterance_id"], "model", "B")]
    store = VoiceStore(voice_svc.settings.voice_db_path)
    row = store.utterance(ready["session_id"], fs[1]["utterance_id"])
    assert row["speaker_id"] == "unknown" and row["speaker_current"] == "B"  # prediction at commit kept
    assert [(r["kind"], r["from_speaker"], r["to_speaker"]) for r in store.revisions(ready["session_id"])] == [("model", "unknown", "B")]


def test_ws_sessions_are_independent_and_reconnect_restarts_labels(tmp_path):
    diar = FakeDiarBackend()
    voice_svc = make_diar_service(tmp_path, diar)
    with make_client(tmp_path, voice_svc) as client:
        with client.websocket_connect("/api/voice/ws") as ws1, client.websocket_connect("/api/voice/ws") as ws2:
            ws1.send_text(json.dumps(START))
            ws2.send_text(json.dumps(START))
            r1, _ = receive_until(ws1, "session.ready")
            r2, _ = receive_until(ws2, "session.ready")
            a1 = np.concatenate([silence(300), voice(1, 1500), silence(700), voice(0, 1500), silence(800)])
            a2 = np.concatenate([silence(300), voice(0, 1500), silence(700), voice(1, 1500), silence(800)])
            f1, f2 = frames(a1), frames(a2)
            for x, y in zip(f1, f2):  # interleaved: both sessions stream at the same time
                ws1.send_bytes(x)
                ws2.send_bytes(y)
                time.sleep(0.02)
            for ws in (ws1, ws2):
                ws.send_text(json.dumps({"type": "session.stop"}))
            _, e1 = receive_until(ws1, "session.stopped", limit=3000)
            _, e2 = receive_until(ws2, "session.stopped", limit=3000)
        # each session names its own first voice A
        assert [(f["speaker_id"]) for f in finals(e1)] == ["A", "B"]
        assert [(f["speaker_id"]) for f in finals(e2)] == ["A", "B"]
        assert all(e["session_id"] == r1["session_id"] for e in e1) and all(e["session_id"] == r2["session_id"] for e in e2)
        # connection lost mid-utterance: worker state is released (flushed), the utterance still committed
        with client.websocket_connect("/api/voice/ws") as ws:
            ws.send_text(json.dumps(START))
            r3, _ = receive_until(ws, "session.ready")
            stream(ws, np.concatenate([silence(300), voice(0, 1500), silence(700), voice(1, 800)]))
        for _ in range(100):
            if (r3["session_id"], True) in diar.closed:
                break
            time.sleep(0.05)
        assert (r3["session_id"], True) in diar.closed and not diar.streams
        rows = VoiceStore(voice_svc.settings.voice_db_path).utterances(r3["session_id"])
        assert [r["speaker_id"] for r in rows][:1] == ["A"]
        # reconnect: new session, fresh identities (voice 1 speaks first -> it is A now)
        _, e4 = run_session(client, np.concatenate([silence(300), voice(1, 1500), silence(800)]))
        assert [f["speaker_id"] for f in finals(e4)] == ["A"]


def test_ws_diarization_off_keeps_the_old_protocol(tmp_path):
    voice_svc = make_diar_service(tmp_path, FakeDiarBackend())
    with make_client(tmp_path, voice_svc) as client:
        ready, events = run_session(client, np.concatenate([silence(300), voice(0, 1500), silence(800)]), start=START | {"diarization": False})
    assert ready["diarization"]["enabled"] is False and ready["diarization"]["reason"] == "off"
    f = finals(events)[0]
    assert "speaker_id" not in f and not [e for e in events if e["type"].startswith("speaker.")]
    assert events[-1]["metrics"]["diar"] is None


def test_ws_worker_failure_degrades_to_unknown_and_stt_continues(tmp_path):
    diar = FakeDiarBackend()
    voice_svc = make_diar_service(tmp_path, diar)
    with make_client(tmp_path, voice_svc) as client, client.websocket_connect("/api/voice/ws") as ws:
        ws.send_text(json.dumps(START))
        ready, _ = receive_until(ws, "session.ready")
        stream(ws, np.concatenate([silence(300), voice(0, 1500), silence(800)]))
        receive_until(ws, "transcript.final")
        client.portal.call(diar.fail, ready["session_id"])  # the real worker calls back on the event loop
        stream(ws, np.concatenate([voice(0, 1500), silence(800)]), start_seq=100)
        ws.send_text(json.dumps({"type": "session.stop"}))
        _, events = receive_until(ws, "session.stopped", limit=3000)
    status = [e for e in events if e["type"] == "diarization.status"]
    assert status and status[0]["state"] == "failed"
    assert any(e["type"] == "session.error" and not e["fatal"] for e in events)
    f = finals(events)[-1]
    assert f["text"] and f["speaker_id"] == "unknown" and f["speaker_reason"] == "diarization_failed"


def test_manual_correction_is_stored_separately_and_does_not_touch_identities(tmp_path):
    voice_svc = make_diar_service(tmp_path, FakeDiarBackend())
    with make_client(tmp_path, voice_svc) as client:
        with client.websocket_connect("/api/voice/ws") as ws:
            ws.send_text(json.dumps(START))
            ready, _ = receive_until(ws, "session.ready")
            sid = ready["session_id"]
            stream(ws, np.concatenate([silence(300), voice(0, 1500), silence(700), voice(1, 1500), silence(800)]))
            receive_until(ws, "transcript.final")
            second, _ = receive_until(ws, "transcript.final")
            url = f"/api/voice/sessions/{sid}/utterances/{second['utterance_id']}/speaker"
            assert client.post(url, json={"speaker": "B"}, headers={"origin": "http://evil.example"}).status_code == 403
            assert client.post(url, json={"speaker": "C"}).status_code == 422
            assert client.post(f"/api/voice/sessions/{sid}/utterances/utt_9999/speaker", json={"speaker": "A"}).status_code == 404
            res = client.post(url, json={"speaker": "A"})  # researcher says the model was wrong
            assert res.status_code == 200
            assert res.json() | {} == res.json() and res.json()["corrected_speaker"] == "A" and res.json()["speaker_id"] == "B"
            # the live session's acoustic identities are unchanged: the same voice is still B
            stream(ws, np.concatenate([voice(1, 1500), silence(800)]), start_seq=500)
            third, _ = receive_until(ws, "transcript.final")
            assert third["speaker_id"] == "B"
            ws.send_text(json.dumps({"type": "session.stop"}))
            receive_until(ws, "session.stopped", limit=3000)
        assert client.post(url, json={"speaker": None}).json()["corrected_speaker"] is None  # correction removed
        export = client.get(f"/api/voice/sessions/{sid}/utterances").json()
    manual = [(r["from_speaker"], r["to_speaker"]) for r in export["revisions"] if r["kind"] == "manual"]
    assert manual == [(None, "A"), ("A", None)]
    # model revisions here only upgrade B's status (audio paused while posting -> finals were committed with
    # partial speaker coverage as provisional, and confirmed once audio resumed); never a different speaker
    model = [r for r in export["revisions"] if r["kind"] == "model"]
    assert all(r["from_speaker"] == r["to_speaker"] == "B" and r["to_status"] == "confirmed" for r in model)
    assert [u["speaker_id"] for u in export["utterances"]] == ["A", "B", "B"]


def test_store_migrates_v1_database_in_place(tmp_path):
    path = tmp_path / "data" / "voice.db"
    path.parent.mkdir(mode=0o700)
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    db.execute("PRAGMA user_version = 1")
    db.execute("INSERT INTO voice_sessions (id, started_at, protocol) VALUES ('old', 't', 1)")
    db.execute("INSERT INTO voice_utterances (session_id, utterance_id, text, source, created_at) VALUES ('old', 'utt_0001', '안녕', 'asr', 't')")
    db.commit()
    db.close()
    store = VoiceStore(path)
    row = store.utterance("old", "utt_0001")
    assert row["text"] == "안녕" and row["speaker_id"] is None and "corrected_speaker" in row
    assert store.correct_speaker("old", "utt_0001", "t2", "B")["corrected_speaker"] == "B"
    assert sqlite3.connect(path).execute("PRAGMA user_version").fetchone()[0] == 2


def test_status_reports_diarization(tmp_path):
    voice_svc = make_diar_service(tmp_path, FakeDiarBackend())
    with make_client(tmp_path, voice_svc) as client:
        d = client.get("/api/voice/status").json()["diarization"]
    assert d["available"] is True and d["default_on"] is True and d["model"] == "fake-sortformer"
