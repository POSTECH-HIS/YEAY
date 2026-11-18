"""Stage 2: restrict parsed events to the study period and drop non-signal entries.

YouTube Music is deliberately *not* excluded here; it is split off and
aggregated by artist in `aggregate.py` (see stage-2 design decision).
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Iterable
from zoneinfo import ZoneInfo

from yeay_profiler.models import WatchEvent

STUDY_TZ = ZoneInfo("Asia/Seoul")
STUDY_START = date(2026, 7, 13)
STUDY_END = date(2026, 10, 13)  # inclusive


@dataclass(frozen=True)
class FilterConfig:
    start: date = STUDY_START
    end: date = STUDY_END  # inclusive: the whole end day is kept
    tz: ZoneInfo = STUDY_TZ
    exclude_ads: bool = True
    exclude_unavailable: bool = True

    @property
    def start_dt(self) -> datetime:
        return datetime.combine(self.start, time.min, self.tz)

    @property
    def end_dt_exclusive(self) -> datetime:
        return datetime.combine(self.end + timedelta(days=1), time.min, self.tz)


@dataclass
class FilterReport:
    total: int = 0
    kept: int = 0
    excluded: Counter = field(default_factory=Counter)  # reason -> count
    kept_by_product: Counter = field(default_factory=Counter)
    earliest: datetime | None = None  # over the whole input, before filtering
    latest: datetime | None = None
    coverage_warnings: list[str] = field(default_factory=list)


def _exclusion_reason(e: WatchEvent, cfg: FilterConfig) -> str | None:
    # Order matters: report each event under its first reason only.
    if not (cfg.start_dt <= e.watched_at < cfg.end_dt_exclusive):
        return "out_of_range"
    if cfg.exclude_ads and e.is_ad:
        return "ad"
    if cfg.exclude_unavailable and e.is_unavailable:
        return "unavailable"
    return None


def filter_events(
    events: Iterable[WatchEvent], cfg: FilterConfig = FilterConfig()
) -> tuple[list[WatchEvent], FilterReport]:
    report = FilterReport()
    kept: list[WatchEvent] = []
    for e in events:
        report.total += 1
        if report.earliest is None or e.watched_at < report.earliest:
            report.earliest = e.watched_at
        if report.latest is None or e.watched_at > report.latest:
            report.latest = e.watched_at
        reason = _exclusion_reason(e, cfg)
        if reason:
            report.excluded[reason] += 1
            continue
        kept.append(e)
        report.kept_by_product[e.product] += 1
    report.kept = len(kept)

    # Takeout can truncate old history; flag when the export doesn't reach
    # back to (or forward to) the study window, so a short period isn't
    # mistaken for low activity.
    if report.earliest is None:
        report.coverage_warnings.append("no events in file")
    else:
        if report.earliest > cfg.start_dt:
            report.coverage_warnings.append(
                f"history starts {report.earliest.astimezone(cfg.tz).date()}, after study start {cfg.start}"
            )
        if report.latest < cfg.end_dt_exclusive - timedelta(days=1):
            report.coverage_warnings.append(
                f"history ends {report.latest.astimezone(cfg.tz).date()}, before study end {cfg.end}"
            )
    return kept, report
