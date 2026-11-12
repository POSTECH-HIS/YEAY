"""Schemas for the uploaded Takeout extract and the generated interest profile."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

EXTRACT_FORMAT = "topicflow-youtube-extract"  # produced by tools/takeout_extract.py


# ---------- uploaded extract (minimal data produced on the user's computer) ----------


class ExtractWatch(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    channel: str = Field(default="", max_length=150)
    time: datetime


class ExtractSearch(BaseModel):
    query: str = Field(min_length=1, max_length=150)
    time: datetime


class ExtractSubscription(BaseModel):
    channel: str = Field(min_length=1, max_length=150)


class ExtractIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    format: Literal["topicflow-youtube-extract"]
    version: Literal[1]
    watch: list[ExtractWatch] = Field(default_factory=list, max_length=20_000)
    searches: list[ExtractSearch] = Field(default_factory=list, max_length=10_000)
    subscriptions: list[ExtractSubscription] = Field(default_factory=list, max_length=5_000)


# ---------- generated profile ----------

ConfidenceLabel = Literal["높음", "보통", "낮음"]


class InterestSignals(BaseModel):
    watch: int = 0
    search: int = 0
    subscription: int = 0


class Interest(BaseModel):
    id: str
    name: str = Field(max_length=30)
    category: str = Field(default="", max_length=30)
    keywords: list[str] = Field(default_factory=list, max_length=10)
    signals: InterestSignals = Field(default_factory=InterestSignals)
    recent_ratio: float = 0.0  # share of dated signals within RECENT_DAYS of the newest record
    last_seen: datetime | None = None
    confidence: float = 0.0
    confidence_label: ConfidenceLabel = "낮음"
    evidence: list[str] = Field(default_factory=list, max_length=3)  # example titles/queries (private)
    top_channels: list[str] = Field(default_factory=list, max_length=3)
    user_edited: bool = False


class ChannelStat(BaseModel):
    name: str
    watch_count: int
    subscribed: bool


class ProfileSummary(BaseModel):
    watch_count: int
    search_count: int
    subscription_count: int
    first_time: datetime | None
    last_time: datetime | None
    analyzed_items: int
    llm_chunks: int
    failed_chunks: int


class Profile(BaseModel):
    version: Literal[1] = 1
    created_at: datetime
    updated_at: datetime
    model: str
    summary: ProfileSummary
    top_channels: list[ChannelStat]
    interests: list[Interest]
    note: str = "시청·검색 기록은 관심 '신호'일 뿐 선호의 확정적 증거가 아닙니다."


# ---------- API ----------

JobStatus = Literal["idle", "running", "done", "error"]


class ProfileJob(BaseModel):
    status: JobStatus
    stage: str | None = None
    progress: float = 0.0  # 0..1
    error: str | None = None  # user-facing message


class ProfileSlotOut(BaseModel):
    id: str
    name: str
    created_at: datetime
    has_profile: bool
    interest_count: int
    building: bool


class ProfileOut(BaseModel):
    enabled: bool
    has_extract: bool
    job: ProfileJob  # build job of the active profile
    profile: Profile | None  # the active profile, used for personalized recommendations
    active_id: str | None = None
    profiles: list[ProfileSlotOut] = Field(default_factory=list)


class ProfileSlotIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=20)


class InterestUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=30)
    category: str | None = Field(default=None, max_length=30)
    keywords: list[str] | None = Field(default=None, max_length=10)
