"""Deterministic (non-LLM) aggregation that feeds stage-3 inference.

Two tracks, because the data behaves differently:
- YouTube Music: ~94% of plays come from auto-generated "<Artist> - Topic"
  channels and tracks repeat (~2.7 plays/track), so we aggregate by artist.
  Only the top artists go to the LLM, not thousands of song titles.
- YouTube: almost every video is watched once, so we dedupe by video and
  also summarise channels (revisits are the stronger interest signal).

Ranking uses *active days* (distinct calendar days) before raw plays, so a
single day of looping one song/channel doesn't dominate.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Iterable
from zoneinfo import ZoneInfo

from yeay_profiler.filtering import STUDY_TZ
from yeay_profiler.models import WatchEvent

TOPIC_SUFFIX = " - Topic"
UNKNOWN = "(unknown)"


def artist_name(channel_name: str | None) -> str:
    if not channel_name:
        return UNKNOWN
    if channel_name.endswith(TOPIC_SUFFIX):
        return channel_name[: -len(TOPIC_SUFFIX)].strip()
    return channel_name.strip()


@dataclass
class ArtistStat:
    artist: str
    plays: int = 0
    active_days: int = 0
    unique_tracks: int = 0
    first_played: datetime | None = None
    last_played: datetime | None = None
    top_tracks: list[tuple[str, int]] = field(default_factory=list)  # (title, plays)


@dataclass
class VideoStat:
    video_id: str
    title: str
    channel_name: str | None
    channel_url: str | None
    plays: int = 0
    active_days: int = 0
    first_watched: datetime | None = None
    last_watched: datetime | None = None


@dataclass
class ChannelStat:
    channel_name: str
    channel_url: str | None
    plays: int = 0
    unique_videos: int = 0
    active_days: int = 0


def _day(dt: datetime, tz: ZoneInfo) -> date:
    return dt.astimezone(tz).date()


def _rank_key(s) -> tuple:
    return (-s.active_days, -s.plays)


def aggregate_music(
    events: Iterable[WatchEvent], top_tracks: int = 5, tz: ZoneInfo = STUDY_TZ
) -> list[ArtistStat]:
    plays: Counter = Counter()
    days: dict[str, set[date]] = defaultdict(set)
    tracks: dict[str, Counter] = defaultdict(Counter)
    first: dict[str, datetime] = {}
    last: dict[str, datetime] = {}
    for e in events:
        if e.product != "youtube_music":
            continue
        a = artist_name(e.channel_name)
        plays[a] += 1
        days[a].add(_day(e.watched_at, tz))
        tracks[a][e.title or e.video_id or UNKNOWN] += 1
        first[a] = min(first.get(a, e.watched_at), e.watched_at)
        last[a] = max(last.get(a, e.watched_at), e.watched_at)
    stats = [
        ArtistStat(
            artist=a,
            plays=plays[a],
            active_days=len(days[a]),
            unique_tracks=len(tracks[a]),
            first_played=first[a],
            last_played=last[a],
            top_tracks=tracks[a].most_common(top_tracks),
        )
        for a in plays
    ]
    return sorted(stats, key=lambda s: (*_rank_key(s), s.artist))


def aggregate_videos(events: Iterable[WatchEvent], tz: ZoneInfo = STUDY_TZ) -> list[VideoStat]:
    by_id: dict[str, VideoStat] = {}
    days: dict[str, set[date]] = defaultdict(set)
    for e in events:
        if e.product != "youtube" or not e.video_id:
            continue
        s = by_id.get(e.video_id)
        if s is None:
            s = by_id[e.video_id] = VideoStat(
                video_id=e.video_id, title=e.title or "", channel_name=e.channel_name,
                channel_url=e.channel_url, first_watched=e.watched_at, last_watched=e.watched_at,
            )
        s.plays += 1
        days[e.video_id].add(_day(e.watched_at, tz))
        s.first_watched = min(s.first_watched, e.watched_at)
        s.last_watched = max(s.last_watched, e.watched_at)
    for vid, s in by_id.items():
        s.active_days = len(days[vid])
    return sorted(by_id.values(), key=lambda s: (*_rank_key(s), s.video_id))


def aggregate_channels(events: Iterable[WatchEvent], tz: ZoneInfo = STUDY_TZ) -> list[ChannelStat]:
    """YouTube (non-Music) channels. Keyed by URL when present, else by name."""
    stats: dict[str, ChannelStat] = {}
    videos: dict[str, set[str]] = defaultdict(set)
    days: dict[str, set[date]] = defaultdict(set)
    for e in events:
        if e.product != "youtube":
            continue
        key = e.channel_url or e.channel_name or UNKNOWN
        s = stats.get(key)
        if s is None:
            s = stats[key] = ChannelStat(channel_name=e.channel_name or UNKNOWN, channel_url=e.channel_url)
        s.plays += 1
        if e.video_id:
            videos[key].add(e.video_id)
        days[key].add(_day(e.watched_at, tz))
    for k, s in stats.items():
        s.unique_videos = len(videos[k])
        s.active_days = len(days[k])
    return sorted(stats.values(), key=lambda s: (*_rank_key(s), s.channel_name))
