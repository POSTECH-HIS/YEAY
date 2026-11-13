"""Voice → shared session bridge (chat/voice_bridge.py): automatic speaker attribution with one-time voice enrollment,
UNKNOWN handling, revisions, reconnects. No manual A/B per turn anywhere."""

import asyncio

import pytest
from pydantic import ValidationError

from app.chat.participants import default_participants
from app.chat.service import ConversationService
from app.chat.session_store import SessionStore
from app.chat.voice_bridge import VoiceBridge
from app.voice.protocol import SpeakerRevisionEvent, UtteranceEvent
from tests.conftest import make_settings


def setup(diarization=True):
    service = ConversationService(SessionStore(5, 600), make_settings(max_turns_per_session=50, max_turn_chars=200))
    s = service.create_session()
    s.participants = default_participants()
    bridge = VoiceBridge(service)
    bridge.attach(s.id, "voice-session-1", diarization)
    return service, s, bridge


N = {"n": 0}


def utt(speaker, text="안녕하세요 반가워요", status="confirmed", ms=2000, vsid="voice-session-1", reason=None, uid=None):
    N["n"] += 1
    return UtteranceEvent(session_id=vsid, utterance_id=uid or f"u{N['n']}", text=text, speaker=speaker, speaker_status=status,
                          speaker_confidence=0.9 if status == "confirmed" else 0.5, speaker_reason=reason,
                          audio_start_ms=0, audio_end_ms=ms)


def run(coro):
    return asyncio.run(coro)


def test_without_enrollment_voices_stay_unidentified_never_assumed_A():
    _, s, bridge = setup()
    run(bridge.on_final(utt("A", "첫 번째 목소리예요")))
    run(bridge.on_final(utt("B", "두 번째 목소리예요")))
    assert [(t.speaker, t.voice, t.speaker_reason) for t in s.turns] == [("U", "1", "not_enrolled"), ("U", "2", "not_enrolled")]
    assert all(t.source == "asr" and t.utterance_id for t in s.turns)


def test_enrollment_maps_voices_to_participants_and_is_not_a_turn():
    _, s, bridge = setup()
    # B enrolls first: the first voice heard is B, not A
    bridge.start_enrollment(s.id, "B")
    run(bridge.on_final(utt("A", "저는 B입니다 등록할게요", ms=2500)))
    st = bridge.state(s.id)["enrollment"]
    assert st["status"] == "done" and st["mapping"] == {"1": "B"} and not s.turns
    bridge.start_enrollment(s.id, "A")
    run(bridge.on_final(utt("B", "이번에는 A가 말해요", ms=800)))
    assert bridge.state(s.id)["enrollment"]["status"] == "listening"  # not enough speech yet
    run(bridge.on_final(utt("B", "조금 더 말해 볼게요", ms=1000)))
    assert bridge.state(s.id)["enrollment"]["mapping"] == {"1": "B", "2": "A"}
    run(bridge.on_final(utt("A", "B가 말한 문장")))
    run(bridge.on_final(utt("B", "A가 말한 문장")))
    run(bridge.on_final(utt("A", "B가 또 말한 문장")))  # the same voice keeps the same participant
    assert [t.speaker for t in s.turns] == ["B", "A", "B"]


def test_same_voice_cannot_be_enrolled_as_both_people():
    _, s, bridge = setup()
    bridge.start_enrollment(s.id, "A")
    run(bridge.on_final(utt("A", ms=2000)))
    bridge.start_enrollment(s.id, "B")
    run(bridge.on_final(utt("A", ms=2000)))  # A talks again instead of B
    st = bridge.state(s.id)["enrollment"]
    assert st["status"] == "failed" and st["mapping"] == {"1": "A"}


def test_overlap_and_unregistered_voices_are_unknown_with_reason():
    _, s, bridge = setup()
    bridge.start_enrollment(s.id, "A")
    run(bridge.on_final(utt("A")))
    run(bridge.on_final(utt("unknown", "둘이 동시에 말함", status="unknown", reason="multiple_speakers")))
    run(bridge.on_final(utt("unknown", "세 번째 사람", status="unknown", reason="extra_speaker")))
    assert [(t.speaker, t.speaker_reason) for t in s.turns] == [("U", "multiple_speakers"), ("U", "extra_speaker")]


def test_model_revision_updates_the_same_turn():
    _, s, bridge = setup()
    bridge.start_enrollment(s.id, "A")
    run(bridge.on_final(utt("A")))
    bridge.start_enrollment(s.id, "B")
    run(bridge.on_final(utt("B")))
    run(bridge.on_final(utt("unknown", "아직 누군지 모름", status="unknown", reason="unconfirmed_speaker", uid="late")))
    v = s.version
    run(bridge.on_revision(SpeakerRevisionEvent(session_id="voice-session-1", utterance_id="late", kind="model",
                                                previous_speaker="unknown", previous_status="unknown", speaker="B", status="confirmed")))
    t = s.turns[-1]
    assert (t.speaker, t.voice, t.speaker_status, t.revisions) == ("B", "2", "confirmed", 1) and s.version > v
    # there is no manual relabelling: only the diarization model revises a speaker
    with pytest.raises(ValidationError):
        SpeakerRevisionEvent(session_id="voice-session-1", utterance_id="late", kind="manual",
                             previous_speaker="B", previous_status="confirmed", speaker="A", status="confirmed")
    assert s.turns[-1].speaker == "B"


def test_enrollment_waits_for_a_late_speaker_label():
    _, s, bridge = setup()
    bridge.start_enrollment(s.id, "A")
    run(bridge.on_final(utt("unknown", status="unknown", reason="unconfirmed_speaker", uid="e1")))
    assert bridge.state(s.id)["enrollment"]["status"] == "listening"
    run(bridge.on_revision(SpeakerRevisionEvent(session_id="voice-session-1", utterance_id="e1", kind="model",
                                                previous_speaker="unknown", previous_status="unknown", speaker="A", status="confirmed")))
    assert bridge.state(s.id)["enrollment"]["mapping"] == {"1": "A"} and not s.turns


def test_new_voice_session_clears_the_mapping():
    _, s, bridge = setup()
    bridge.start_enrollment(s.id, "A")
    run(bridge.on_final(utt("A")))
    bridge.attach(s.id, "voice-session-2", True)
    st = bridge.state(s.id)["enrollment"]
    assert st["mapping"] == {} and "다시 등록" in st["message"]
    run(bridge.on_final(utt("A", vsid="voice-session-1")))  # the old voice session is no longer attached
    run(bridge.on_final(utt("A", vsid="voice-session-2")))
    assert [t.speaker for t in s.turns] == ["U"]


def test_without_diarization_everything_is_unknown_and_enrollment_is_refused():
    _, s, bridge = setup(diarization=False)
    run(bridge.on_final(utt(None, status=None)))
    assert s.turns[-1].speaker == "U" and s.turns[-1].speaker_reason == "no_diarization"
    assert bridge.start_enrollment(s.id, "A") == {"error": "diarization_off"}


def test_fast_alternation_keeps_utterance_order():
    _, s, bridge = setup()
    bridge.start_enrollment(s.id, "A")
    run(bridge.on_final(utt("A")))
    bridge.start_enrollment(s.id, "B")
    run(bridge.on_final(utt("B")))

    async def burst():
        await asyncio.gather(*(bridge.on_final(utt("A" if k % 2 == 0 else "B", f"발화 {k}번", ms=400)) for k in range(8)))

    run(burst())
    assert [t.text for t in s.turns] == [f"발화 {k}번" for k in range(8)]
    assert [t.speaker for t in s.turns] == ["A", "B"] * 4


def test_utterances_are_added_while_a_slow_recommendation_round_runs():
    """Regression (real run 2026-11-13): turns waited for each ~27 s LLM round, so most of a 3-minute conversation was
    missing from the session. Turns must be appended at once; rounds run in the background, one at a time."""

    class SlowRecommender:
        def __init__(self):
            self.calls, self.running, self.max_running = 0, 0, 0

        async def recommend(self, ctx):
            from app.chat.service import RecommendationOutcome
            self.calls += 1
            self.running += 1
            self.max_running = max(self.max_running, self.running)
            await asyncio.sleep(0.2)
            self.running -= 1
            return RecommendationOutcome(status="ok", current_topic=f"주제 {self.calls}")

    async def scenario():
        rec = SlowRecommender()
        service = ConversationService(SessionStore(5, 600), make_settings(max_turns_per_session=50, max_turn_chars=200), rec)
        s = service.create_session()
        s.participants = default_participants()
        bridge = VoiceBridge(service)
        bridge.attach(s.id, "voice-session-1", True)
        for k in range(6):
            await bridge.on_final(utt("A", f"빠른 발화 {k}번 어때요?"))  # questions: each one may open a round
            await asyncio.sleep(0.05)  # turns keep arriving while the first round runs
        assert len(s.turns) == 6  # all there immediately, nothing waited for the LLM
        await asyncio.sleep(1.5)
        return rec, s

    rec, s = run(scenario())
    assert rec.max_running == 1 and 1 <= rec.calls < 6 and s.last_round_turns == 6
    # results of rounds that finished while newer turns arrived are applied, not dropped
    assert s.recommendation is not None and s.recommendation.status == "ok" and s.current_topic == f"주제 {rec.calls}"
