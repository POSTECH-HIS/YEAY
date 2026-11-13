"""Reads a connected person's own YouTube data through the official YouTube Data API v3 (youtube.readonly).

What the API gives an authorized user (and what it does not):
  channels.list(mine=true)                 the person's own channel (title, id) — used only to label the connection
  subscriptions.list(mine=true)            subscribed channels (+ when subscribed)
  videos.list(myRating=like)               liked videos with tags and topicDetails (the "liked at" time is NOT exposed)
  playlists.list(mine=true) + playlistItems.list   the person's own playlists and their videos
NOT available: watch history and search history (empty in the API since 2016; use the Takeout import), Watch Later.

Pages are merged into one list response per kind and parsed by the same code as uploaded API responses
(usermodel/sources.py), so OAuth data and uploaded data become identical Evidence records. Quota: every list call
costs 1 unit (default project quota 10,000/day); a full sync of 1,000 items per source is ~70 calls.
"""

from datetime import datetime, timezone

import httpx

from ..usermodel.schemas import Evidence
from ..usermodel.sources import from_api_response

API = "https://www.googleapis.com/youtube/v3"
MAX_PLAYLISTS = 25


class CollectError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


async def _pages(http: httpx.AsyncClient, token: str, path: str, params: dict, limit: int) -> tuple[dict | None, list[dict]]:
    items: list[dict] = []
    first: dict | None = None
    page = None
    while len(items) < limit:
        q = {**params, "maxResults": 50, **({"pageToken": page} if page else {})}
        r = await http.get(f"{API}/{path}", params=q, headers={"Authorization": f"Bearer {token}"})
        if r.status_code == 401:
            raise CollectError("unauthorized")
        if r.status_code == 403:
            reason = ""
            try:
                reason = r.json()["error"]["errors"][0]["reason"]
            except (KeyError, IndexError, ValueError, TypeError):
                pass
            raise CollectError("quota_exceeded" if "quota" in reason.lower() else "api_disabled" if "accessNotConfigured" in reason
                               else "forbidden")
        if r.status_code == 404:
            return first, items  # e.g. a playlist that is gone
        if r.status_code != 200:
            raise CollectError("api_error")
        body = r.json()
        first = first or body
        items += [i for i in body.get("items", []) if isinstance(i, dict)]
        page = body.get("nextPageToken")
        if not page:
            break
    return first, items[:limit]


def _as_response(kind: str, items: list[dict]) -> dict:
    return {"kind": kind, "items": items}


async def collect(http: httpx.AsyncClient, token: str, limit: int) -> tuple[dict, list[Evidence], dict]:
    """Returns (own channel {id, title} | {}, evidence, counts per source)."""
    _, mine = await _pages(http, token, "channels", {"part": "snippet", "mine": "true"}, 1)
    channel = {"channel_id": mine[0].get("id"), "channel_title": (mine[0].get("snippet") or {}).get("title")} if mine else {}
    now = datetime.now(timezone.utc)
    evidence: list[Evidence] = []
    counts: dict[str, int] = {}

    _, subs = await _pages(http, token, "subscriptions", {"part": "snippet", "mine": "true", "order": "relevance"}, limit)
    _, liked = await _pages(http, token, "videos", {"part": "snippet,topicDetails", "myRating": "like"}, limit)
    _, playlists = await _pages(http, token, "playlists", {"part": "snippet", "mine": "true"}, MAX_PLAYLISTS)
    plist_items: list[dict] = []
    for pl in playlists:
        if len(plist_items) >= limit or not isinstance(pl.get("id"), str):
            break
        _, got = await _pages(http, token, "playlistItems", {"part": "snippet", "playlistId": pl["id"]}, limit - len(plist_items))
        plist_items += got
    for kind, items in (("youtube#subscriptionListResponse", subs), ("youtube#videoListResponse", liked),
                        ("youtube#playlistItemListResponse", plist_items)):
        if not items:
            continue
        source, ev = from_api_response(_as_response(kind, items))
        for e in ev:
            e.collected_via, e.collected_at = "oauth", now
        counts[source] = len(ev)
        evidence += ev
    counts["playlists"] = len(playlists)
    return channel, evidence, counts
