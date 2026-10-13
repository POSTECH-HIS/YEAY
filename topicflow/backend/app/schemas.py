"""Pydantic schemas for the HTTP API."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Speaker = Literal["A", "B"]
TurnSource = Literal["text", "asr"]  # "asr" reserved for the upcoming Qwen3-ASR input path
SuggestionType = Literal["deepening", "bridging", "transition"]
RecommendationStatus = Literal["ok", "skipped", "error"]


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


class SessionOut(BaseModel):
    session_id: str
    created_at: datetime
    updated_at: datetime
    turns: list[Turn]
    current_topic: str | None
    suggestions: list[Suggestion]
    recommendation: RecommendationInfo | None


class Limits(BaseModel):
    max_turn_chars: int
    max_turns_per_session: int


class HealthOut(BaseModel):
    status: Literal["ok"]
    llm: Literal["ok", "unreachable", "model_missing", "not_configured"]
    model: str
    debug: bool
    auth_required: bool = False
    profile_enabled: bool = False
    limits: Limits


class ErrorOut(BaseModel):
    detail: str
