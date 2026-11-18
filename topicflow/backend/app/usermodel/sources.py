"""YouTube Data API v3 responses (the account connection, app/youtube) -> Evidence records.

  - subscriptions.list(mine=true)          kind youtube#subscriptionListResponse
  - videos.list(myRating=like)             kind youtube#videoListResponse  (liked videos, with topicDetails)
  - playlistItems.list(playlistId=<own>)   kind youtube#playlistItemListResponse
Watch history and Watch Later are NOT readable through the Data API (empty since Sept 2016); the watch history comes
from the Takeout upload (app/profiler). Fields a source does not provide stay None/empty; nothing is guessed.
The Takeout-extract JSON, saved-API-file and hand-written-list imports of the retired pipeline were removed
2026-11-18 (one implementation: app/profiler).
"""

import hashlib
import re
from datetime import datetime
from typing import Any

from .schemas import Evidence, SourceType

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
