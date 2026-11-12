"""YouTube Data API v3 search (official API, server-side key) with rate limiting and caching.

Only the short query string leaves the server. Results are treated as untrusted external text.
"""

import html
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx

from .schemas import Video

log = logging.getLogger("topicflow.search")

API_URL = "https://www.googleapis.com/youtube/v3/search"
_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_THUMB_HOSTS = {"i.ytimg.com", "i1.ytimg.com", "i2.ytimg.com", "i3.ytimg.com", "i4.ytimg.com"}

MESSAGES = {
    "search_unavailable": "YouTube에 연결하지 못했어요. 추천은 계속 동작합니다.",
    "search_quota": "YouTube 검색 할당량을 초과했어요. 추천은 계속 동작합니다.",
    "search_failed": "YouTube 검색에 실패했어요. 추천은 계속 동작합니다.",
    "search_rate_limited": "검색을 너무 자주 해서 이번 검색은 건너뛰었어요.",
    "search_disabled": "YouTube 검색이 비활성화되어 있어요.",
}


class SearchError(Exception):
    def __init__(self, error_type: str):
        super().__init__(error_type)
        self.error_type = error_type


def _text(value: object, limit: int) -> str:
    # The API returns HTML-escaped titles ("&quot;"); unescape, drop control chars, bound length.
    text = html.unescape(str(value or ""))
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", "", text)).strip()[:limit]


def parse_items(payload: dict, limit: int) -> list[Video]:
    videos: list[Video] = []
    for item in payload.get("items", []) if isinstance(payload, dict) else []:
        if not isinstance(item, dict):
            continue
        video_id = (item.get("id") or {}).get("videoId") if isinstance(item.get("id"), dict) else None
        snippet = item.get("snippet") if isinstance(item.get("snippet"), dict) else {}
        if not isinstance(video_id, str) or not _VIDEO_ID.match(video_id):
            continue  # only real video results with a well-formed id
        title = _text(snippet.get("title"), 150)
        if not title:
            continue
        thumb = None
        thumbs = snippet.get("thumbnails") if isinstance(snippet.get("thumbnails"), dict) else {}
        for size in ("medium", "high", "default"):
            url = (thumbs.get(size) or {}).get("url") if isinstance(thumbs.get(size), dict) else None
            if isinstance(url, str):
                parsed = urlparse(url)
                if parsed.scheme == "https" and parsed.hostname in _THUMB_HOSTS:
                    thumb = url
                    break
        published = snippet.get("publishedAt")
        videos.append(
            Video(
                video_id=video_id,
                title=title,
                channel=_text(snippet.get("channelTitle"), 100),
                url=f"https://www.youtube.com/watch?v={video_id}",  # built from the id, never taken from text
                thumbnail_url=thumb,
                published_at=published if isinstance(published, str) else None,
            )
        )
        if len(videos) >= limit:
            break
    return videos


class YouTubeClient:
    def __init__(self, api_key: str, timeout_s: float = 10.0, transport: httpx.AsyncBaseTransport | None = None):
        self._key = api_key
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(timeout_s, connect=3.0), transport=transport)

    async def search(self, query: str, max_results: int = 3) -> list[Video]:
        params = {
            "part": "snippet",
            "type": "video",
            "q": query,
            "maxResults": max_results,
            "safeSearch": "moderate",
            "relevanceLanguage": "ko",
            "regionCode": "KR",
            "key": self._key,
        }
        try:
            response = await self._http.get(API_URL, params=params)
        except httpx.HTTPError:
            raise SearchError("search_unavailable") from None
        if response.status_code == 403 and "quota" in response.text.lower():
            raise SearchError("search_quota")
        if response.status_code != 200:
            raise SearchError("search_failed")
        try:
            return parse_items(response.json(), max_results)
        except ValueError:
            raise SearchError("search_failed") from None

    async def aclose(self) -> None:
        await self._http.aclose()


@dataclass
class SearchGate:
    """Process-wide limits: minimum interval between API calls, daily cap, and a query cache."""

    min_interval_s: float
    max_per_day: int
    cache_ttl_s: float
    clock: Callable[[], float] = time.monotonic
    _last_call: float | None = None
    _day: str = ""
    _count: int = 0
    _cache: dict[str, tuple[float, list[Video]]] = field(default_factory=dict)

    def cached(self, key: str) -> list[Video] | None:
        hit = self._cache.get(key)
        if hit and self.clock() - hit[0] < self.cache_ttl_s:
            return hit[1]
        self._cache.pop(key, None)
        return None

    def allowed(self) -> bool:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if today != self._day:
            self._day, self._count = today, 0
        if self._count >= self.max_per_day:
            return False
        return self._last_call is None or self.clock() - self._last_call >= self.min_interval_s

    def record(self, key: str, videos: list[Video] | None) -> None:
        self._last_call = self.clock()
        self._count += 1
        if videos is not None:
            self._cache[key] = (self.clock(), videos)
            if len(self._cache) > 200:
                self._cache.pop(next(iter(self._cache)))


def query_key(query: str) -> str:
    return re.sub(r"[\s\W_]+", " ", query.lower()).strip()


def is_similar(a: str, b: str) -> bool:
    """Treats queries with mostly the same words (or one containing the other) as duplicates."""
    ka, kb = query_key(a), query_key(b)
    if not ka or not kb:
        return False
    if ka in kb or kb in ka:
        return True
    wa, wb = set(ka.split()), set(kb.split())
    return len(wa & wb) / len(wa | wb) >= 0.5


@dataclass
class SearchResult:
    status: str  # "ok" | "empty" | "error"
    videos: list[Video] = field(default_factory=list)
    error_type: str | None = None
    cached: bool = False


class YouTubeSearchService:
    def __init__(self, client: YouTubeClient | None, gate: SearchGate, max_results: int = 3):
        self.client = client
        self.gate = gate
        self.max_results = max_results

    @property
    def enabled(self) -> bool:
        return self.client is not None

    def can_search(self, query: str) -> bool:
        return self.enabled and (self.gate.cached(query_key(query)) is not None or self.gate.allowed())

    async def search(self, query: str) -> SearchResult:
        if self.client is None:
            return SearchResult("error", error_type="search_disabled")
        key = query_key(query)
        cached = self.gate.cached(key)
        if cached is not None:
            return SearchResult("ok" if cached else "empty", cached, cached=True)
        if not self.gate.allowed():
            return SearchResult("error", error_type="search_rate_limited")
        started = time.perf_counter()
        try:
            videos = await self.client.search(query, self.max_results)
        except SearchError as exc:
            self.gate.record(key, None)
            log.warning("youtube search failed: %s", exc.error_type)  # never log the query
            return SearchResult("error", error_type=exc.error_type)
        self.gate.record(key, videos)
        log.info("youtube search ok: results=%d latency_ms=%d", len(videos), round((time.perf_counter() - started) * 1000))
        return SearchResult("ok" if videos else "empty", videos)

    async def aclose(self) -> None:
        if self.client is not None:
            await self.client.aclose()
