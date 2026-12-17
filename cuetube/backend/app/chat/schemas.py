"""Pydantic schemas for the HTTP API."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Speaker = Literal["A", "B"]
# A committed turn's speaker: a participant, or "U" when automatic speaker attribution could not say who it was (no
# voice enrollment yet, overlapping speech, an unregistered voice). Never guessed from turn order.
TurnSpeaker = Literal["A", "B", "U"]
TurnSource = Literal["text", "asr"]  # "asr": a phone voice turn (chat/voice_bridge.py); "text": a typed turn (tests / tools)
SuggestionType = Literal["deepening", "bridging", "transition"]
RecommendationStatus = Literal["ok", "skipped", "error"]
# Personalization off / on (the operator's toggle): the conversation only, or the conversation plus the participants'
# YouTube interests that retrieval connects to it.
Condition = Literal["context_only", "context_youtube"]
SuggestionBasis = Literal["conversation", "interest"]


class TurnCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    speaker: Speaker
    # Hard upper bound only; the configured limit (MAX_TURN_CHARS) is enforced by ConversationService.
    text: str = Field(max_length=4000)
    source: TurnSource = "text"


class Turn(BaseModel):
    speaker: TurnSpeaker
    text: str
    timestamp: datetime
    source: TurnSource = "text"
    # Automatic speaker attribution (asr turns from a voice session attached to a shared session; chat/voice_bridge.py)
    utterance_id: str | None = None  # stable segment id "<voice session>:<utterance>": speaker revisions update this turn
    start_ms: int | None = None  # audio time within the voice session (voice turns)
    end_ms: int | None = None
    voice: str | None = None  # diarization voice in this voice session: "1" | "2" (first / second voice heard)
    speaker_status: str | None = None  # confirmed | provisional | unknown (diarization)
    speaker_confidence: float | None = None
    speaker_reason: str | None = None  # why "U": not_enrolled | multiple_speakers | unconfirmed_speaker | extra_speaker | no_diarization
    revisions: int = 0


class Suggestion(BaseModel):
    topic: str
    type: SuggestionType
    reason: str | None = None  # debug only; stripped from responses when debug is off
    basis: SuggestionBasis = "conversation"
    interest: str | None = None  # profile interest used (debug only)
    # Pipeline fields (rec-v2). id/source/type/explanation are user-facing; the rest is debug only.
    id: str | None = None
    source: Literal["context", "youtube", "fallback"] = "context"  # fallback: topics/fallback.py (no model call)
    explanation: str | None = None  # deterministic, from stored data (no video titles)
    connection_type: str | None = None
    related_interest_ids: list[str] = Field(default_factory=list)
    context_turns: list[int] = Field(default_factory=list)
    engagement: str | None = None
    score: float | None = None
    factors: dict[str, float] | None = None
    # What the model wrote vs what code verified (topics/provenance.py). User-facing; no video titles.
    provenance: dict | None = None
    # Why this was suggested (topics/rationale.py): written by a second model call after the card is shown. Stored with
    # tokens + the data they stand for; responses carry it rendered for the viewer (status pending | ready | failed).
    rationale: dict | None = None
    # Two-person study: the condition the card was made under, and what the people said about it on the phone
    # ("talked": we talked about it, "skip": not for us). Never sent to the model.
    condition: Condition | None = None
    feedback: Literal["talked", "skip"] | None = None


class RecommendationInfo(BaseModel):
    status: RecommendationStatus
    based_on_turn_count: int
    error_type: str | None = None
    message: str | None = None  # short, user-facing (Korean); never contains internal details
    # Debug metadata (stripped when debug is off)
    request_id: str | None = None
    model: str | None = None
    latency_ms: int | None = None
    context_turn_count: int | None = None
    personalization: str | None = None  # used | no_profile | no_relevant_interest | insufficient_data | not_applicable
    # what A's and B's profiles have in common: shared | none | one_profile | no_profiles (chat/participants.pair_state)
    pair_state: str | None = None
    # per participant: data source kind, profile slot / persona, User Model revision used by this round
    model_versions: dict[str, dict] | None = None
    used_interests: list[str] | None = None  # interests passed to the model (debug only)
    condition: Condition = "context_only"
    trigger: str | None = None  # why this round ran (or "held: <reason>")
    held: bool = False  # true when the trigger policy kept the previous suggestions
    generated_at: datetime | None = None  # when this round finished (shared sessions show it on every device)


class SessionOut(BaseModel):
    session_id: str
    created_at: datetime
    updated_at: datetime
    turns: list[Turn]
    current_topic: str | None
    suggestions: list[Suggestion]
    recommendation: RecommendationInfo | None
    condition: Condition = "context_youtube"
    context: dict | None = None  # structured conversation context (current/recent topics, transition, ...)
    flow: dict | None = None  # presentation policy (topics/flow): warming_up | needs_help | flowing | steady + reason
    participants: dict | None = None  # shared session: A/B data-source bindings (chat/participants.py)
    pair: list[dict] | None = None  # shared session: deterministic A<->B interest connections
    status: str = "active"  # stored lifecycle: active | ended | archived
    live_status: str | None = None  # created | ready | recording | paused | ended | archived (derived from facts)
    ended_at: datetime | None = None
    active: bool = False  # the session every device shows
    generating: bool = False  # a recommendation round is running in the background (live voice)
    display: str = "cards"  # how the phone shows suggestions: cards | keywords | notify (chosen with the session)
    progress: dict | None = None  # the latest round's stages and timings (ConversationService; demo screen)
    version: int = 0  # change counter (event stream)
    voice: dict | None = None  # shared session: attached voice session + speaker enrollment (chat/voice_bridge.py)
    mobile: list[dict] | None = None  # operator view: phones connected to this session (chat/devices.py)
    traces: list[dict] | None = None  # debug only: last recommendation rounds (retrieval, candidates, ranking)


class Limits(BaseModel):
    max_turn_chars: int
    max_turns_per_session: int


class HealthOut(BaseModel):
    status: Literal["ok"]
    llm: Literal["ok", "unreachable", "model_missing", "not_configured"]
    model: str
    debug: bool
    voice: bool = False  # Live Voice (local STT) available
    auth_required: bool = False
    login_enabled: bool = False  # the operator logs in with an ID + password (app/login.py) instead of the token
    profile_enabled: bool = False
    limits: Limits


class ErrorOut(BaseModel):
    detail: str


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)
