"""User Model data structures (docs/ARCHITECTURE.md §4).

Evidence = one observable YouTube record (what the user subscribed to / liked / saved / watched / searched).
Interest = an aggregated, categorized topic with links to its evidence ids and an explainable confidence.
Evidence shows *possible interest*, never experience or identity.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .taxonomy import Category, EngagementType

SourceType = Literal[
    "subscription",  # OAuth subscriptions.list / Takeout subscriptions.csv
    "liked_video",  # OAuth videos.list(myRating=like)
    "playlist_item",  # OAuth playlistItems.list of the user's own playlists
    "watch_history",  # Takeout only (not available through the Data API)
    "search_history",  # Takeout only
    "user_provided",  # videos/channels the user listed by hand
]

# Reliability of one record as a signal of interest (design values, unvalidated).
SOURCE_RELIABILITY: dict[str, float] = {
    "liked_video": 1.0,  # explicit positive action on one video
    "playlist_item": 0.9,  # deliberately saved
    "user_provided": 1.0,
    "subscription": 0.8,  # explicit, but often old and about a channel, not a topic
    "search_history": 0.7,  # intent, but also one-off curiosity
    "watch_history": 0.5,  # passive; autoplay and recommendations inflate it
}

Visibility = Literal["private", "shareable"]  # shareable = the owner allows a partner's session to use it
InterestStatus = Literal["active", "disabled"]
Origin = Literal["inferred", "manual"]
# The person's answer about an inferred interest ("맞아요" / "아니에요" / "잘 모르겠어요"). None = not answered yet.
# rejected: never used for recommendations; unsure: neither agreement nor rejection (the interest stays as inferred).
Validation = Literal["confirmed", "rejected", "unsure"]


class Evidence(BaseModel):
    evidence_id: str  # stable hash of (source_type, source_id or title, timestamp)
    source_type: SourceType
    source_id: str | None = None  # video_id / channel_id when the source provides one (Takeout extract: none)
    title: str = Field(max_length=300)
    channel_id: str | None = None
    channel_title: str | None = Field(default=None, max_length=150)
    timestamp: datetime | None = None  # when the user acted (watched/searched); for API data the item's date
    description: str | None = Field(default=None, max_length=500)  # trimmed; only from API data
    tags: list[str] = Field(default_factory=list, max_length=15)
    topic_categories: list[str] = Field(default_factory=list, max_length=10)  # API topicDetails (Wikipedia names)
    weight: int = 1  # raw records this evidence stands for (a repeated search / rewatch)
    extracted_topics: list[str] = Field(default_factory=list)  # canonical interest names assigned by the pipeline
    # How the record reached the server: "oauth" (YouTube Data API with the person's consent), "takeout" (Google
    # Takeout extract), "api_file" (a saved API response), "user_list" (typed by the person). None = older imports.
    collected_via: str | None = None
    collected_at: datetime | None = None


class ConfidenceBreakdown(BaseModel):
    """Every factor that went into the confidence, so the number can be explained (and re-weighted)."""

    distinct_items: int
    distinct_channels: int
    source_types: list[str]
    reliability: float  # mean source reliability of the evidence
    volume: float  # 0..1, log-scaled distinct items
    diversity: float  # 0..1, channels / source types (penalizes one channel)
    concentration: float  # share of the largest channel (0..1)
    specificity: float  # 0..1 (broad names like "음악" are less informative)
    recency: float  # 0..1, decays with age of the newest evidence
    user_confirmed: bool
    formula: str
    weights_version: str


class Interest(BaseModel):
    interest_id: str
    canonical_name: str = Field(max_length=40)
    categories: list[Category] = Field(min_length=1, max_length=3)
    related_topics: list[str] = Field(default_factory=list, max_length=12)
    evidence_ids: list[str] = Field(default_factory=list)
    evidence_count: int = 0  # distinct evidence records
    evidence_sources: dict[str, int] = Field(default_factory=dict)  # source_type -> count
    confidence: float = 0.0
    confidence_breakdown: ConfidenceBreakdown | None = None
    engagement_type: EngagementType = "unknown"
    first_seen: datetime | None = None
    last_seen: datetime | None = None
    recency_days: int | None = None  # age of the newest evidence relative to the data's newest record
    user_confirmed: bool = False
    validation: Validation | None = None
    validated_at: datetime | None = None
    status: InterestStatus = "active"
    visibility: Visibility = "private"
    origin: Origin = "inferred"
    user_edited_fields: list[str] = Field(default_factory=list)  # kept across rebuilds (interest_id is stable)
    inferred_at: datetime
    updated_at: datetime


class SourceStatus(BaseModel):
    source_type: SourceType
    available: bool
    records: int = 0
    note: str = ""


class BuildInfo(BaseModel):
    model: str | None = None
    prompt_versions: dict[str, str] = Field(default_factory=dict)
    weights_version: str = ""
    analyzed_items: int = 0
    llm_chunks: int = 0
    failed_chunks: int = 0
    excluded_sensitive: int = 0  # labels dropped by the hard filter (counts only, never the labels)
    dropped_unsupported: int = 0  # model labels citing no valid item
    data_first: datetime | None = None
    data_last: datetime | None = None
    duration_ms: int | None = None


class UserModel(BaseModel):
    version: Literal[2] = 2
    revision: int = 0  # +1 on every rebuild or edit; recommendations record the revision they used
    created_at: datetime
    updated_at: datetime
    sources: list[SourceStatus]
    build: BuildInfo
    interests: list[Interest]
    rejected: list[str] = Field(default_factory=list)  # canonical names the user removed; rebuilds skip them
    note: str = "YouTube 활동은 관심 가능성의 근거일 뿐, 실제 경험이나 정체성의 증거가 아닙니다."


# ---------- API inputs ----------


class InterestPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    canonical_name: str | None = Field(default=None, min_length=1, max_length=40)
    categories: list[Category] | None = Field(default=None, min_length=1, max_length=3)
    related_topics: list[str] | None = Field(default=None, max_length=12)
    user_confirmed: bool | None = None
    participation_confirmed: bool | None = None  # "I actually do this" -> engagement confirmed_participation
    validation: Literal["confirmed", "rejected", "unsure", "clear"] | None = None  # "clear" = answer again later
    status: InterestStatus | None = None
    visibility: Visibility | None = None


class InterestCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    canonical_name: str = Field(min_length=1, max_length=40)
    categories: list[Category] = Field(min_length=1, max_length=3)
    related_topics: list[str] = Field(default_factory=list, max_length=12)
    participation_confirmed: bool = False
