"""Build the compact, ID-tagged inputs sent to the LLM.

Only titles, channel/artist names and counts leave the machine: no
timestamps, URLs or account identifiers.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from yeay_profiler.aggregate import ArtistStat, ChannelStat, VideoStat
from yeay_profiler.inference.schema import Evidence


@dataclass
class InputLimits:
    min_channel_days: int = 3       # channels revisited on >= N days
    max_channels: int = 300
    titles_per_channel: int = 3
    max_extra_videos: int = 400     # videos outside those channels
    max_artists: int = 50
    min_artist_days: int = 2


@dataclass
class PreparedInput:
    """ID-tagged prompt input: sections of (ID, line) + lookup from ID to evidence."""

    sections: list[tuple[str, list[tuple[str, str]]]] = field(default_factory=list)
    lookup: dict[str, Evidence] = field(default_factory=dict)

    @property
    def text(self) -> str:
        parts = []
        for header, rows in self.sections:
            if rows:
                parts.append(header + "\n" + "\n".join(line for _, line in rows))
        return "\n\n".join(parts)

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(self.text.encode()).hexdigest()[:16]

    def chunks(self, size: int | None) -> list["PreparedInput"]:
        """Split into pieces of <= size items, keeping IDs and section headers."""
        rows = [(h, rid, line) for h, rs in self.sections for rid, line in rs]
        if not size or len(rows) <= size:
            return [self]
        out = []
        for start in range(0, len(rows), size):
            part = PreparedInput()
            for h, rid, line in rows[start:start + size]:
                if not part.sections or part.sections[-1][0] != h:
                    part.sections.append((h, []))
                part.sections[-1][1].append((rid, line))
                part.lookup[rid] = self.lookup[rid]
            out.append(part)
        return out


def _clip(s: str, n: int = 90) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _stable_pick(items: list[VideoStat], k: int) -> list[VideoStat]:
    """Deterministic 'random' sample: same input -> same sample (cache-friendly, reproducible)."""
    if len(items) <= k:
        return items
    return sorted(items, key=lambda v: hashlib.md5(v.video_id.encode()).hexdigest())[:k]


def build_video_input(
    channels: list[ChannelStat], videos: list[VideoStat], limits: InputLimits = InputLimits()
) -> PreparedInput:
    by_channel: dict[str | None, list[VideoStat]] = {}
    for v in videos:  # already ranked by active_days, plays
        by_channel.setdefault(v.channel_url or v.channel_name, []).append(v)

    prepared = PreparedInput()
    lookup = prepared.lookup
    ch_rows: list[tuple[str, str]] = []
    prepared.sections.append(("## 반복 시청 채널 (ID | 채널 | 시청일수 | 시청수 | 대표 영상 제목)", ch_rows))
    picked = [c for c in channels if c.active_days >= limits.min_channel_days][: limits.max_channels]
    picked_keys = set()
    for i, c in enumerate(picked, 1):
        key = c.channel_url or c.channel_name
        picked_keys.add(key)
        titles = [_clip(v.title, 60) for v in by_channel.get(key, [])[: limits.titles_per_channel]]
        rid = f"c{i}"
        lookup[rid] = Evidence(
            ref_id=rid, kind="channel", label=c.channel_name, detail=" / ".join(titles) or None,
            url=c.channel_url, plays=c.plays, active_days=c.active_days,
        )
        ch_rows.append((rid, f"{rid} | {_clip(c.channel_name, 40)} | {c.active_days}일 | {c.plays}회 | {' / '.join(titles)}"))

    rest = [v for v in videos if (v.channel_url or v.channel_name) not in picked_keys and v.title]
    rewatched = [v for v in rest if v.active_days >= 2]
    once = [v for v in rest if v.active_days < 2]
    extra = rewatched[: limits.max_extra_videos]
    extra += _stable_pick(once, limits.max_extra_videos - len(extra))

    v_rows: list[tuple[str, str]] = []
    prepared.sections.append(("## 기타 시청 영상 (ID | 제목 | 채널 | 시청일수)", v_rows))
    for i, v in enumerate(extra, 1):
        rid = f"v{i}"
        lookup[rid] = Evidence(
            ref_id=rid, kind="video", label=v.title, detail=v.channel_name,
            url=f"https://www.youtube.com/watch?v={v.video_id}", plays=v.plays, active_days=v.active_days,
        )
        v_rows.append((rid, f"{rid} | {_clip(v.title)} | {_clip(v.channel_name or '-', 30)} | {v.active_days}일"))
    return prepared


def build_music_input(artists: list[ArtistStat], limits: InputLimits = InputLimits()) -> PreparedInput:
    prepared = PreparedInput()
    lookup = prepared.lookup
    rows: list[tuple[str, str]] = []
    prepared.sections.append(("## 자주 들은 아티스트 (ID | 아티스트 | 들은 날 수 | 재생수 | 곡 수 | 많이 들은 곡)", rows))
    picked = [a for a in artists if a.active_days >= limits.min_artist_days and a.artist != "(unknown)"]
    for i, a in enumerate(picked[: limits.max_artists], 1):
        rid = f"a{i}"
        tracks = [_clip(t, 40) for t, _ in a.top_tracks[:3]]
        lookup[rid] = Evidence(
            ref_id=rid, kind="artist", label=a.artist, detail=" / ".join(tracks) or None,
            plays=a.plays, active_days=a.active_days,
        )
        rows.append((rid, f"{rid} | {a.artist} | {a.active_days}일 | {a.plays}회 | {a.unique_tracks}곡 | {' / '.join(tracks)}"))
    return prepared
