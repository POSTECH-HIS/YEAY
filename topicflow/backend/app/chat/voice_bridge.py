"""Voice → shared session, with automatic speaker attribution (no manual A/B turn switching).

The phone streams audio to Live Voice (STT + streaming diarization). Committed utterances come in on the voice bus;
for a voice session attached to a shared session this bridge adds them as turns, server-side:

  diarization voice ("1" = the first voice the model registered in this voice session, "2" = the second)
    --(voice enrollment, done once before the conversation)-->  participant A / B
  no enrollment for that voice, overlapping speech, an unregistered or third voice  -->  "U" (+ reason)

Diarization (who spoke: voice 1/2) and identification (which participant that voice is) are separate. Voice 1 is
never assumed to be A. Enrollment is optional (user decision 2026-12-12): the conversation can start at once, its turns
stay "U" until a voice is known, and recommendations use both profiles either way. Two ways to name a voice: enrollment
(participant X, called by the name of X's profile, talks for a few seconds; the voice the model attributes that speech
to, confirmed or provisional, single speaker, becomes X), or later on the dashboard ("목소리 1은 AY예요"), which also
gives that voice's unassigned turns so far the participant's letter. A later speaker revision of an
already added turn updates that turn (same utterance id). A new voice session (reconnect) has new voice numbers, so the
mapping is cleared and enrollment must be repeated: identities are not carried across voice sessions because the
speaker embeddings never leave the diarization worker.
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field

from ..voice.protocol import SpeakerRevisionEvent, UtteranceEvent
from .service import ConversationService, InvalidTurn, TurnLimitReached
from .session_store import SessionEnded, SessionNotFound

log = logging.getLogger("topicflow.voice")
ENROLL_TIMEOUT_S = 30.0
DIAR_TO_VOICE = {"A": "1", "B": "2"}  # SpeakerManager's arrival-order labels -> neutral voice numbers


@dataclass
class Enrollment:
    mapping: dict[str, str] = field(default_factory=dict)  # voice "1"/"2" -> participant "A"/"B"
    enrolling: str | None = None  # participant being enrolled now
    started: float = 0.0
    heard: dict[str, float] = field(default_factory=dict)  # voice -> speech seconds heard during this enrollment
    pending: dict[str, float] = field(default_factory=dict)  # utterance_id -> seconds, speaker not known yet
    message: str | None = None
    status: str = "idle"  # idle | listening | done | failed

    def public(self) -> dict:
        return {"mapping": dict(self.mapping), "enrolling": self.enrolling, "status": self.status, "message": self.message,
                "heard": {k: round(v, 1) for k, v in self.heard.items()}}


@dataclass
class Link:
    shared_id: str
    voice_sid: str
    enrollment: Enrollment = field(default_factory=Enrollment)
    diarization: bool = True
    voices: set[str] = field(default_factory=set)  # voices heard in the conversation (for the later mapping)


def segment_id(voice_session_id: str, utterance_id: str) -> str:
    """Utterance ids restart in every voice session (utt_0001, ...); a shared session can see several voice sessions
    (reconnects), so the stored segment id carries the voice session too."""
    return f"{voice_session_id}:{utterance_id}"


class VoiceBridge:
    MIN_ENROLL_S = 1.5  # speech needed from one voice before it is accepted as the participant's voice

    def __init__(self, service: ConversationService, clock=time.monotonic):
        self.service = service
        self.by_voice: dict[str, Link] = {}
        self.by_shared: dict[str, Link] = {}
        self._clock = clock
        self._lock = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()

    # ---- attach / enrollment ----

    def attach(self, shared_id: str, voice_sid: str, diarization: bool) -> Link:
        old = self.by_shared.pop(shared_id, None)
        if old is not None:
            self.by_voice.pop(old.voice_sid, None)
        link = Link(shared_id, voice_sid, diarization=diarization)
        if old is not None and old.voice_sid == voice_sid:
            link.enrollment = old.enrollment  # same voice session: keep the mapping
        elif old is not None and old.enrollment.mapping:
            link.enrollment.message = "음성 연결이 새로 시작되어 목소리를 다시 등록해야 해요."
        self.by_voice[voice_sid] = link
        self.by_shared[shared_id] = link
        self._touch(shared_id)
        return link

    def detach_shared(self, shared_id: str) -> None:
        link = self.by_shared.pop(shared_id, None)
        if link:
            self.by_voice.pop(link.voice_sid, None)

    def state(self, shared_id: str) -> dict:
        link = self.by_shared.get(shared_id)
        if link is None:
            return {"attached": False, "enrollment": Enrollment().public()}
        e = link.enrollment
        if e.enrolling and self._clock() - e.started > ENROLL_TIMEOUT_S:
            e.status, e.message, e.enrolling = "failed", "목소리를 충분히 듣지 못했어요. 다시 시도해 주세요.", None
        return {"attached": True, "voice_session": link.voice_sid[:6], "diarization": link.diarization, "enrollment": e.public(),
                "voices": sorted(link.voices)}

    def _name(self, shared_id: str, participant: str) -> str:
        """How the person is called on the screens: their profile's name, else the letter."""
        try:
            p = (self.service.store.get(shared_id).participants or {}).get(participant)
        except SessionNotFound:
            p = None
        return p.label if p is not None and p.kind != "none" and p.label else participant

    def start_enrollment(self, shared_id: str, participant: str) -> dict:
        link = self.by_shared.get(shared_id)
        if link is None:
            return {"error": "voice_not_attached"}
        if not link.diarization:
            return {"error": "diarization_off"}
        e = link.enrollment
        e.mapping = {v: p for v, p in e.mapping.items() if p != participant}
        e.enrolling, e.started, e.heard, e.pending = participant, self._clock(), {}, {}
        e.status, e.message = "listening", f"{self._name(shared_id, participant)}님, 몇 초 동안 편하게 말해 주세요."
        self._touch(shared_id)
        return self.state(shared_id)

    def assign_voice(self, shared_id: str, voice: str, participant: str) -> dict:
        """The operator names a voice the microphone has heard (instead of, or after, enrollment)."""
        link = self.by_shared.get(shared_id)
        if link is None:
            return {"error": "voice_not_attached"}
        if not link.diarization:
            return {"error": "diarization_off"}
        e = link.enrollment
        e.mapping = {v: p for v, p in e.mapping.items() if p != participant and v != voice}
        e.mapping[voice] = participant
        if e.enrolling == participant:
            e.enrolling = None
        e.status, e.message = "done", f"목소리 {voice}: {self._name(shared_id, participant)}님으로 정했어요."
        prefix = link.voice_sid + ":"
        for t in list(self.service.store.get(shared_id).turns):  # this voice's turns so far that had nobody
            if (t.speaker == "U" and t.voice == voice and t.speaker_reason == "not_enrolled"
                    and (t.utterance_id or "").startswith(prefix)):
                self.service.revise_turn(shared_id, t.utterance_id, participant, {"speaker_reason": None})
        self._touch(shared_id)
        return self.state(shared_id)

    def reset_enrollment(self, shared_id: str) -> dict:
        link = self.by_shared.get(shared_id)
        if link is not None:
            link.enrollment = Enrollment()
            self._touch(shared_id)
        return self.state(shared_id)

    def recording(self, shared_id: str, live_voice_ids) -> bool:
        """A microphone is streaming into this session right now (the voice session is still open)."""
        link = self.by_shared.get(shared_id)
        return link is not None and link.voice_sid in live_voice_ids

    def _touch(self, shared_id: str) -> None:
        try:
            self.service.store.get(shared_id).touch()
        except SessionNotFound:
            self.detach_shared(shared_id)

    def _enroll_heard(self, link: Link, voice: str | None, seconds: float) -> None:
        e = link.enrollment
        if voice is None:
            return
        e.heard[voice] = e.heard.get(voice, 0.0) + seconds
        if e.heard[voice] < self.MIN_ENROLL_S:
            return
        other = e.mapping.get(voice)
        name = self._name(link.shared_id, e.enrolling or "")
        if other is not None and other != e.enrolling:
            # either the same person spoke again, or the model hears the two people as one voice
            e.status, e.message = "failed", (f"이 목소리는 이미 {self._name(link.shared_id, other)}님으로 등록되어 있어요. "
                                             f"같은 분이 다시 말했다면 {name}님이 말해 주세요. 두 분이 각자 말했는데도 이렇게 "
                                             "나오면 두 목소리가 하나로 들린 거예요: ‘다시 등록’을 눌러 주세요.")
            e.enrolling = None
            return
        e.mapping[voice] = e.enrolling  # type: ignore[assignment]
        e.status, e.message, e.enrolling = "done", f"{name}님의 목소리를 등록했어요 (목소리 {voice}).", None

    # ---- attribution ----

    @staticmethod
    def _voice(diar_speaker: str | None) -> str | None:
        return DIAR_TO_VOICE.get(diar_speaker or "")

    def attribute(self, link: Link, diar_speaker: str | None, status: str | None, confidence: float | None,
                  reason: str | None = None) -> tuple[str, dict]:
        voice = self._voice(diar_speaker)
        meta = {"voice": voice, "speaker_status": status, "speaker_confidence": confidence}
        if not link.diarization or diar_speaker is None:
            return "U", {**meta, "speaker_reason": "no_diarization"}
        if voice is None:
            return "U", {**meta, "speaker_reason": reason or "unknown"}
        participant = link.enrollment.mapping.get(voice)
        if participant is None:
            return "U", {**meta, "speaker_reason": "not_enrolled"}
        return participant, {**meta, "speaker_reason": None}

    async def on_final(self, ev: UtteranceEvent) -> None:  # UtteranceBus subscriber
        link = self.by_voice.get(ev.session_id)
        if link is None or not ev.text.strip():
            return
        seconds = max(0.0, ((ev.audio_end_ms or 0) - (ev.audio_start_ms or 0)) / 1000)
        async with self._lock:  # keep turn order = utterance order
            if link.enrollment.enrolling:
                # enrollment speech is not part of the conversation
                voice = self._voice(ev.speaker) if ev.speaker_status in ("confirmed", "provisional") else None
                if voice is None:
                    link.enrollment.pending[ev.utterance_id] = seconds
                self._enroll_heard(link, voice, seconds)
                self._touch(link.shared_id)
                return
            speaker, meta = self.attribute(link, ev.speaker, ev.speaker_status, ev.speaker_confidence, ev.speaker_reason)
            if meta.get("voice"):
                link.voices.add(meta["voice"])
            try:
                self.service.append_turn(link.shared_id, speaker, ev.text, "asr",
                                         {**meta, "utterance_id": segment_id(ev.session_id, ev.utterance_id),
                                          "start_ms": ev.audio_start_ms, "end_ms": ev.audio_end_ms})
            except (SessionNotFound, SessionEnded):
                self.detach_shared(link.shared_id)
                return
            except (InvalidTurn, TurnLimitReached) as exc:
                log.warning("voice turn not added: %s", type(exc).__name__)
                return
        # the recommendation round runs outside the lock: the next utterance never waits for the LLM
        task = asyncio.create_task(self.service.background_round(link.shared_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def on_revision(self, ev: SpeakerRevisionEvent) -> None:  # UtteranceBus revision subscriber
        link = self.by_voice.get(ev.session_id)
        if link is None:
            return
        e = link.enrollment
        if ev.utterance_id in e.pending and ev.status in ("confirmed", "provisional"):
            self._enroll_heard(link, self._voice(ev.speaker), e.pending.pop(ev.utterance_id))
            self._touch(link.shared_id)
            return
        speaker, meta = self.attribute(link, ev.speaker, ev.status, None, "unknown" if ev.speaker == "unknown" else None)
        meta.pop("speaker_confidence")
        try:
            self.service.revise_turn(link.shared_id, segment_id(ev.session_id, ev.utterance_id), speaker, meta)
        except (SessionNotFound, SessionEnded):
            self.detach_shared(link.shared_id)
