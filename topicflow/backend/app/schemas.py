"""Pydantic schemas for the HTTP API."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Speaker = Literal["A", "B"]
TurnSource = Literal["text", "asr"]  # "asr" reserved for the upcoming Qwen3-ASR input path
SuggestionType = Literal["deepening", "bridging", "transition"]
RecommendationStatus = Literal["ok", "skipped", "error"]
RecommendationMode = Literal["conversation", "personalized"]
SuggestionBasis = Literal["conversation", "interest", "search"]


class TurnCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    speaker: Speaker
    # Hard upper bound only; the configured limit (MAX_TURN_CHARS) is enforced by ConversationService.
    text: str = Field(max_length=4000)
    source: TurnSource = "text"


class Turn(BaseModel):
    speaker: Speaker
    text: str
    timestamp: datetime
    source: TurnSource = "text"


class Suggestion(BaseModel):
    topic: str
    type: SuggestionType
    reason: str | None = None  # research/debug only; stripped from responses when debug is off
    basis: SuggestionBasis = "conversation"
    interest: str | None = None  # profile interest used (debug only)
    video_id: str | None = None  # search result this topic is grounded on (debug only)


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
    personalization: str | None = None  # "used" | "no_profile" | "no_relevant_interest"
    used_interests: list[str] | None = None  # interests passed to the model (debug only)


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


class CompareItem(BaseModel):
    current_topic: str | None
    suggestions: list[Suggestion]
    recommendation: RecommendationInfo


class CompareOut(BaseModel):
    conversation: CompareItem | None
    personalized: CompareItem | None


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
