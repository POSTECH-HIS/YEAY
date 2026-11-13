"""Live Voice WebSocket protocol (version 1) and the utterance event shared with downstream consumers.

Client -> server
  text   {"type": "session.start", "protocol": 1, "sample_rate": 16000, "encoding": "pcm_s16le", "channels": 1,
          "language": "auto"|"ko"|"en", "client": {...}, "vad": {...},
          "diarization": true|false}                                        (must be the first message)
  text   {"type": "session.config", "language": ..., "vad": {...}}            (optional, any time)
  text   {"type": "session.stop"}                                            (flush, finalize, close)
  binary [uint32 LE frame sequence number][PCM16 LE mono samples at 16 kHz]   (after session.ready)

Server -> client: JSON events, each with "type", "protocol", "session_id", "event_seq" (per session, increasing),
"server_time" (wall clock, ISO 8601 UTC). Types: session.ready, audio.status, vad.speech_start, vad.speech_end,
transcript.partial, transcript.final, transcript.empty, session.error, session.stopped, and with automatic speaker
detection: speaker.registered, speaker.change, speaker.revised, diarization.status.

Cue Engine (additive): client text messages cue.config {enabled, assisted_speaker, mode, representation},
cue.trigger, cue.force (development only), cue.dismiss, cue.reset; server events cue.context, cue.state,
cue.decision, cue.update (cue lifecycle), cue.suppressed, cue.config, cue.reset (see app/cue/engine.py).

Speaker fields (additive; absent when diarization is off for the session): transcript.partial and
transcript.final carry speaker_id ("A" | "B" | "unknown"), speaker_status ("confirmed" | "provisional" |
"unknown"), speaker_confidence, speaker_reason, overlap_ms and speaker_segments (speaker-homogeneous runs inside
the utterance). Partials are never "confirmed". A final's speaker can change only through an explicit
speaker.revised event that names the same utterance_id; the final itself is never re-sent. transcript.final
also carries audio_start_ms / audio_end_ms (= start_ms / end_ms).

Timing fields: *_ms without prefix are AUDIO time (milliseconds of received audio since the session's first
frame, derived from sample counts). stt_ms / queue_ms / latency_ms are measured on the server with a monotonic
clock. Frame sequence numbers (audio_seq / trigger_seq) let the browser measure client-side latency with its own
clock. transcript.partial is provisional and is replaced by later partials or the final of the same utterance;
transcript.final is committed exactly once per utterance.
"""

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..cue.schemas import CueConfigUpdate

PROTOCOL_VERSION = 1
SAMPLE_RATE = 16000
FRAME_HEADER_BYTES = 4
MAX_FRAME_BYTES = FRAME_HEADER_BYTES + SAMPLE_RATE * 2  # at most 1 s of audio per frame
MAX_TEXT_MESSAGE_CHARS = 4096

Language = Literal["auto", "ko", "en"]


class VadParams(BaseModel):
    """Per-session VAD overrides (dashboard debugging). Bounds keep a session from disabling segmentation."""

    model_config = ConfigDict(extra="forbid")

    threshold: float | None = Field(default=None, ge=0.1, le=0.95)
    min_speech_ms: int | None = Field(default=None, ge=32, le=2000)
    min_silence_ms: int | None = Field(default=None, ge=96, le=3000)
    speech_pad_ms: int | None = Field(default=None, ge=0, le=1000)
    max_utterance_ms: int | None = Field(default=None, ge=2000, le=30000)


class ClientInfo(BaseModel):
    """Self-reported capture details, shown in the dashboard. Never trusted for processing."""

    model_config = ConfigDict(extra="ignore")

    input_sample_rate: int | None = Field(default=None, ge=8000, le=192000)
    chunk_ms: int | None = Field(default=None, ge=10, le=1000)


class SessionStart(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["session.start"]
    protocol: Literal[1]
    sample_rate: Literal[16000] = SAMPLE_RATE
    encoding: Literal["pcm_s16le"] = "pcm_s16le"
    channels: Literal[1] = 1
    language: Language | None = None
    client: ClientInfo = Field(default_factory=ClientInfo)
    vad: VadParams = Field(default_factory=VadParams)
    diarization: bool | None = None  # automatic speaker detection; None = server default
    cue: CueConfigUpdate | None = None  # conversational cue engine settings for this session
    # Access token (TOPICFLOW_ACCESS_TOKEN) when the server has one: sent here, never in the URL (URLs end up in
    # logs and browser history). Additive field: servers without a token ignore it.
    token: str | None = Field(default=None, max_length=256, repr=False)


class SessionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["session.config"]
    language: Language | None = None
    vad: VadParams | None = None


class SessionStop(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["session.stop"]


class UtteranceEvent(BaseModel):
    """One committed utterance, independent of where it came from.

    Produced by the live STT pipeline (source="asr") and, later, by a text chat simulator (source="text"), so a
    cue engine can be developed and tested against either input.
    """

    session_id: str
    utterance_id: str
    text: str
    language: str | None = None
    source: Literal["asr", "text"] = "asr"
    speaker: str | None = None  # "A" | "B" | "unknown" from diarization; None when diarization is off
    speaker_status: Literal["confirmed", "provisional", "unknown"] | None = None
    speaker_confidence: float | None = None
    speaker_reason: str | None = None  # why "unknown" (multiple_speakers, unconfirmed_speaker, extra_speaker, ...); additive
    audio_start_ms: int | None = None  # audio time; None for text input
    audio_end_ms: int | None = None
    event_time: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class SpeakerRevisionEvent(BaseModel):
    """A committed utterance's speaker changed: by the model (more context) or by a researcher (manual)."""

    session_id: str
    utterance_id: str
    kind: Literal["model", "manual"]
    previous_speaker: str | None
    previous_status: str | None
    speaker: str | None
    status: str | None
    event_time: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
