"""Pydantic schemas for the HTTP API."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Speaker = Literal["A", "B"]
# A committed turn's speaker: a participant, or "U" when automatic speaker attribution could not say who it was (no
# voice enrollment yet, overlapping speech, an unregistered voice). Never guessed from turn order.
TurnSpeaker = Literal["A", "B", "U"]
TurnSource = Literal["text", "asr"]  # "asr" reserved for the upcoming Qwen3-ASR input path
SuggestionType = Literal["deepening", "bridging", "transition"]
RecommendationStatus = Literal["ok", "skipped", "error"]
RecommendationMode = Literal["conversation", "personalized"]
# Experimental conditions (USER_MODEL.md §12). mode is kept for older clients:
# conversation <-> context_only, personalized <-> context_youtube.
Condition = Literal["context_only", "youtube_only", "context_youtube"]
MODE_TO_CONDITION: dict[str, str] = {"conversation": "context_only", "personalized": "context_youtube"}
CONDITION_TO_MODE: dict[str, str] = {"context_only": "conversation", "context_youtube": "personalized", "youtube_only": "personalized"}
FeedbackAction = Literal["used", "helpful", "not_helpful", "dismissed"]
SuggestionBasis = Literal["conversation", "interest", "search"]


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
    utterance_id: str | None = None  # stable id of the voice utterance: speaker revisions update this turn
    voice: str | None = None  # diarization voice in this voice session: "1" | "2" (first / second voice heard)
    speaker_status: str | None = None  # confirmed | provisional | unknown (diarization)
    speaker_confidence: float | None = None
    speaker_reason: str | None = None  # why "U": not_enrolled | multiple_speakers | unconfirmed_speaker | extra_speaker | no_diarization
    revisions: int = 0


class Suggestion(BaseModel):
    topic: str
    type: SuggestionType
    reason: str | None = None  # research/debug only; stripped from responses when debug is off
    basis: SuggestionBasis = "conversation"
    interest: str | None = None  # profile interest used (debug only)
    video_id: str | None = None  # search result this topic is grounded on (debug only)
    # Pipeline fields (rec-v2). id/source/type/explanation are user-facing; the rest is debug only.
    id: str | None = None
    source: Literal["context", "youtube"] = "context"
    explanation: str | None = None  # deterministic, from stored data (no video titles)
    connection_type: str | None = None
    related_interest_ids: list[str] = Field(default_factory=list)
    context_turns: list[int] = Field(default_factory=list)
    engagement: str | None = None
    score: float | None = None
    factors: dict[str, float] | None = None
    # What the model wrote vs what code verified (topics/provenance.py). User-facing; no video titles.
    provenance: dict | None = None


class Video(BaseModel):
    """A real YouTube Data API search result. url is built from video_id, never from model output."""

    video_id: str
    title: str
    channel: str
    url: str
    thumbnail_url: str | None = None
    published_at: str | None = None


SearchStatus = Literal["planned", "ok", "empty", "error"]


class SearchState(BaseModel):
    status: SearchStatus  # "planned" = decided but NOT executed yet; only "ok" means real results
    query: str
    videos: list[Video] = []
    error_type: str | None = None
    message: str | None = None
    cached: bool = False
    based_on_turn_count: int = 0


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
    mode: RecommendationMode = "conversation"
    personalization: str | None = None  # used | no_profile | no_relevant_interest | insufficient_data | not_applicable
    used_interests: list[str] | None = None  # interests passed to the model (debug only)
    condition: Condition = "context_only"
    trigger: str | None = None  # why this round ran (or "held: <reason>")
    held: bool = False  # true when the trigger policy kept the previous suggestions
    generated_at: datetime | None = None  # when this round finished (shared sessions show it on every device)


class ConditionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    condition: Condition
    profile_speaker: Speaker = "A"


class FeedbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    suggestion_id: str = Field(pattern=r"^[a-f0-9]{10}$")
    action: FeedbackAction


class ModeUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: RecommendationMode
    profile_speaker: Speaker = "A"


class SessionOut(BaseModel):
    session_id: str
    created_at: datetime
    updated_at: datetime
    turns: list[Turn]
    current_topic: str | None
    suggestions: list[Suggestion]
    recommendation: RecommendationInfo | None
    mode: RecommendationMode = "conversation"
    profile_speaker: Speaker = "A"
    search: SearchState | None = None
    condition: Condition = "context_only"
    profile_name: str | None = None  # whose User Model is used (name of the active profile slot)
    context: dict | None = None  # structured conversation context (current/recent topics, transition, ...)
    flow: dict | None = None  # presentation policy (topics/flow): warming_up | needs_help | flowing | steady + reason
    participants: dict | None = None  # shared session: A/B data-source bindings (chat/participants.py)
    pair: list[dict] | None = None  # shared session: deterministic A<->B interest connections
    join_code: str | None = None
    version: int = 0  # change counter (event stream)
    voice: dict | None = None  # shared session: attached voice session + speaker enrollment (chat/voice_bridge.py)
    traces: list[dict] | None = None  # debug only: last recommendation rounds (retrieval, candidates, ranking)
    feedback: list[dict] | None = None  # debug only: suggestion feedback (research)


class CompareItem(BaseModel):
    current_topic: str | None
    suggestions: list[Suggestion]
    recommendation: RecommendationInfo


class CompareOut(BaseModel):
    conversation: CompareItem | None
    personalized: CompareItem | None
    conditions: dict[str, CompareItem] = Field(default_factory=dict)  # all three experimental conditions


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
    profile_enabled: bool = False
    search_enabled: bool = False
    limits: Limits


class ErrorOut(BaseModel):
    detail: str
