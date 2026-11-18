"""Core data models shared across pipeline stages."""
from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Product = Literal["youtube", "youtube_music"]


class WatchEvent(BaseModel):
    """One entry in the Takeout watch history."""

    title: str | None  # None when the video was removed/private
    video_id: str | None
    video_url: str | None
    channel_name: str | None
    channel_url: str | None
    watched_at: datetime  # tz-aware
    product: Product
    is_ad: bool = False
    is_unavailable: bool = False  # removed / private video, no usable title
    raw_text: str = Field(default="", repr=False)  # for debugging only; never export


class ParseFailure(BaseModel):
    reason: str
    raw_text: str


class ParseReport(BaseModel):
    """Summary of a parse run, so silent data loss is visible."""

    total_cells: int = 0
    parsed: int = 0
    counts: Counter = Field(default_factory=Counter)
    tz_fallbacks: Counter = Field(default_factory=Counter)
    failures: list[ParseFailure] = Field(default_factory=list)
    max_failure_samples: int = 20

    model_config = {"arbitrary_types_allowed": True}

    def add_failure(self, reason: str, raw_text: str) -> None:
        self.counts[f"failed:{reason}"] += 1
        if len(self.failures) < self.max_failure_samples:
            self.failures.append(ParseFailure(reason=reason, raw_text=raw_text[:300]))

    @property
    def skipped(self) -> int:
        """Recognised non-watch activities (community posts, Shorts tool...)."""
        return sum(v for k, v in self.counts.items() if k.startswith("skipped:"))

    @property
    def failed(self) -> int:
        """Entries the parser could not understand: these need investigating."""
        return self.total_cells - self.parsed - self.skipped
