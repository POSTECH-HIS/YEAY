"""Data sources -> Evidence (docs/ARCHITECTURE.md §4).

Supported inputs (all local; the server never calls Google for the user model):
  * Takeout extract (tools/takeout_extract.py): watch history, search history, subscriptions (titles/names only).
  * Saved YouTube Data API v3 responses (JSON the user fetched with their own OAuth consent):
      - subscriptions.list(mine=true)          kind youtube#subscriptionListResponse
      - videos.list(myRating=like)             kind youtube#videoListResponse  (liked videos, with topicDetails)
      - playlistItems.list(playlistId=<own>)   kind youtube#playlistItemListResponse
    Watch history and Watch Later are NOT readable through the Data API (empty since Sept 2016).
  * A user-provided list {"format": "topicflow-user-videos", "items": [{"title", "channel"?}]}.
Fields a source does not provide stay None/empty; nothing is guessed.
"""

import hashlib
import re
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from ..profile.schemas import ExtractIn
from .schemas import Evidence, SourceStatus, SourceType

MAX_API_ITEMS = 5000
_CTRL = re.compile(r"[\x00-\x1f\x7f]")
_WIKI = re.compile(r"^https://(?:[a-z]{2}\.)?wikipedia\.org/wiki/([^/?#]{1,80})$")
_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_CHANNEL_ID = re.compile(r"^UC[A-Za-z0-9_-]{22}$")


class SourceError(ValueError):
    pass


def _clean(text: Any, limit: int) -> str:
    if not isinstance(text, str):
        return ""
    return re.sub(r"\s+", " ", _CTRL.sub(" ", text)).strip()[:limit]


def evidence_id(source_type: str, key: str, timestamp: datetime | None) -> str:
    raw = f"{source_type}|{key}|{timestamp.isoformat() if timestamp else ''}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _ts(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _merge(evidence: list[Evidence]) -> list[Evidence]:
    """Same id (identical record) -> one evidence with summed weight."""
    out: dict[str, Evidence] = {}
    for e in evidence:
        if e.evidence_id in out:
            out[e.evidence_id].weight += e.weight
        else:
            out[e.evidence_id] = e
    return list(out.values())


# ---------- Takeout extract ----------


def from_takeout(extract: ExtractIn) -> list[Evidence]:
    ev: list[Evidence] = []
    # Rewatches of the same title collapse into one evidence (weight = count): repetition is not independence.
    by_title: dict[str, list] = {}
    for w in extract.watch:
        by_title.setdefault(_clean(w.title, 300).lower(), []).append(w)
    for group in by_title.values():
        newest = max(group, key=lambda w: w.time)
        title = _clean(newest.title, 300)
        if not title:
            continue
        ev.append(Evidence(
            evidence_id=evidence_id("watch_history", title.lower(), None), source_type="watch_history", title=title,
            channel_title=_clean(newest.channel, 150) or None, timestamp=newest.time, weight=len(group),
        ))
    by_query: dict[str, list] = {}
    for s in extract.searches:
        by_query.setdefault(_clean(s.query, 150).lower(), []).append(s)
    for group in by_query.values():
        newest = max(group, key=lambda s: s.time)
        q = _clean(newest.query, 150)
        if q:
            ev.append(Evidence(
                evidence_id=evidence_id("search_history", q.lower(), None), source_type="search_history", title=q,
                timestamp=newest.time, weight=len(group),
            ))
    for sub in extract.subscriptions:
        name = _clean(sub.channel, 150)
        if name:
            ev.append(Evidence(
                evidence_id=evidence_id("subscription", name.lower(), None), source_type="subscription", title=name,
                channel_title=name,
            ))
    return _merge(ev)


# ---------- YouTube Data API v3 responses ----------


def _topic_names(item: dict) -> list[str]:
    urls = (item.get("topicDetails") or {}).get("topicCategories") or []
    names = []
    for u in urls[:10]:
        m = _WIKI.match(u) if isinstance(u, str) else None
        if m:
            names.append(m.group(1).replace("_", " ")[:60])
    return names


def _api_items(data: dict, kind: str) -> list[dict]:
    items = data.get("items")
    if not isinstance(items, list):
        raise SourceError("items_missing")
    if len(items) > MAX_API_ITEMS:
        raise SourceError("too_many_items")
    return [i for i in items if isinstance(i, dict)]


def from_api_response(data: dict) -> tuple[SourceType, list[Evidence]]:
    kind = data.get("kind")
    ev: list[Evidence] = []
    if kind == "youtube#subscriptionListResponse":
        for item in _api_items(data, kind):
            sn = item.get("snippet") or {}
            cid = (sn.get("resourceId") or {}).get("channelId")
            cid = cid if isinstance(cid, str) and _CHANNEL_ID.match(cid) else None
            title = _clean(sn.get("title"), 150)
            if not title:
                continue
            ts = _ts(sn.get("publishedAt"))  # when the subscription was made
            ev.append(Evidence(
                evidence_id=evidence_id("subscription", cid or title.lower(), None), source_type="subscription",
                source_id=cid, title=title, channel_id=cid, channel_title=title, timestamp=ts,
                description=_clean(sn.get("description"), 500) or None,
            ))
        return "subscription", _merge(ev)
    if kind == "youtube#videoListResponse":
        for item in _api_items(data, kind):
            vid = item.get("id") if isinstance(item.get("id"), str) and _VIDEO_ID.match(item.get("id")) else None
            sn = item.get("snippet") or {}
            title = _clean(sn.get("title"), 300)
            if not title or vid is None:
                continue
            cid = sn.get("channelId") if isinstance(sn.get("channelId"), str) and _CHANNEL_ID.match(sn.get("channelId")) else None
            tags = [_clean(t, 40) for t in (sn.get("tags") or [])[:15] if _clean(t, 40)]
            ev.append(Evidence(
                evidence_id=evidence_id("liked_video", vid, None), source_type="liked_video", source_id=vid, title=title,
                channel_id=cid, channel_title=_clean(sn.get("channelTitle"), 150) or None,
                timestamp=_ts(sn.get("publishedAt")),  # video publish date: the API does not expose when it was liked
                description=_clean(sn.get("description"), 500) or None, tags=tags, topic_categories=_topic_names(item),
            ))
        return "liked_video", _merge(ev)
    if kind == "youtube#playlistItemListResponse":
        for item in _api_items(data, kind):
            sn = item.get("snippet") or {}
            vid = (sn.get("resourceId") or {}).get("videoId")
            vid = vid if isinstance(vid, str) and _VIDEO_ID.match(vid) else None
            title = _clean(sn.get("title"), 300)
            if not title or vid is None or title in {"Deleted video", "Private video"}:
                continue
            ev.append(Evidence(
                evidence_id=evidence_id("playlist_item", vid, None), source_type="playlist_item", source_id=vid, title=title,
                channel_title=_clean(sn.get("videoOwnerChannelTitle"), 150) or None,
                timestamp=_ts(sn.get("publishedAt")),  # when it was added to the playlist
                description=_clean(sn.get("description"), 500) or None,
            ))
        return "playlist_item", _merge(ev)
    raise SourceError("unsupported_kind")


# ---------- user-provided list ----------


class UserVideo(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    channel: str = Field(default="", max_length=150)


class UserVideos(BaseModel):
    format: str
    items: list[UserVideo] = Field(max_length=2000)


def from_user_list(data: dict) -> list[Evidence]:
    try:
        parsed = UserVideos.model_validate(data)
    except ValidationError:
        raise SourceError("invalid_user_list") from None
    if parsed.format != "topicflow-user-videos":
        raise SourceError("invalid_user_list")
    ev = []
    for v in parsed.items:
        title = _clean(v.title, 300)
        if title:
            ev.append(Evidence(
                evidence_id=evidence_id("user_provided", title.lower(), None), source_type="user_provided",
                title=title, channel_title=_clean(v.channel, 150) or None,
            ))
    return _merge(ev)


def parse_upload(data: Any) -> tuple[str, list[Evidence]]:
    """Detects the upload type. Returns (kind label, evidence)."""
    if not isinstance(data, dict):
        raise SourceError("invalid_json")
    if data.get("format") == "topicflow-youtube-extract":
        try:
            return "takeout", from_takeout(ExtractIn.model_validate(data))
        except ValidationError:
            raise SourceError("invalid_extract") from None
    if data.get("format") == "topicflow-user-videos":
        return "user_provided", from_user_list(data)
    if isinstance(data.get("kind"), str):
        source, ev = from_api_response(data)
        return f"api:{source}", ev
    raise SourceError("unsupported_format")


# ---------- availability (shown in the UI and docs) ----------

SOURCE_NOTES: dict[str, str] = {
    "subscription": "OAuth subscriptions.list 또는 Takeout 구독 목록. 채널 단위, 구독 시점이 오래됐을 수 있음.",
    "liked_video": "OAuth videos.list(myRating=like) 응답. 좋아요 시각은 API에 없어 영상 게시일만 있음.",
    "playlist_item": "OAuth playlistItems.list (내 재생목록). 나중에 볼 동영상(WL)은 API로 읽을 수 없음.",
    "watch_history": "Takeout 전용. YouTube Data API로는 시청 기록을 읽을 수 없음(2016년 9월 이후 빈 목록).",
    "search_history": "Takeout 전용. API로는 제공되지 않음.",
    "user_provided": "사용자가 직접 적은 영상/채널 목록.",
}


def source_status(evidence: list[Evidence]) -> list[SourceStatus]:
    counts: dict[str, int] = {}
    for e in evidence:
        counts[e.source_type] = counts.get(e.source_type, 0) + 1
    return [
        SourceStatus(source_type=st, available=counts.get(st, 0) > 0, records=counts.get(st, 0), note=note)  # type: ignore[arg-type]
        for st, note in SOURCE_NOTES.items()
    ]
