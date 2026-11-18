"""Parse YouTube Takeout `시청 기록.html` / `watch-history.html`.

Design notes
- Streams the file with lxml iterparse and clears processed nodes, so very
  large histories (100MB+) don't need to fit in memory as a full DOM.
- Does not rely on the verb phrase ("을(를) 시청했습니다", "Watched"), which
  varies by locale and over time. It uses structure instead: the first
  watch-link is the video, a /channel/ or /@ link is the channel, and the date
  is matched by regex (Korean and English formats).
- Never drops entries silently: anything not understood is recorded in
  ParseReport. Filtering (date range, ads, ...) is a separate stage.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import IO, Iterator
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

from lxml import etree

from yeay_profiler.models import ParseReport, WatchEvent

DEFAULT_TZ = ZoneInfo("Asia/Seoul")

# Abbreviations Takeout prints. Unknown ones fall back to DEFAULT_TZ and are
# counted in ParseReport.tz_fallbacks.
TZ_ABBR: dict[str, ZoneInfo] = {
    "KST": ZoneInfo("Asia/Seoul"),
    "JST": ZoneInfo("Asia/Tokyo"),
    "UTC": ZoneInfo("UTC"),
    "GMT": ZoneInfo("UTC"),
    "PST": ZoneInfo("America/Los_Angeles"),
    "PDT": ZoneInfo("America/Los_Angeles"),
    "EST": ZoneInfo("America/New_York"),
    "EDT": ZoneInfo("America/New_York"),
    "CET": ZoneInfo("Europe/Berlin"),
    "CEST": ZoneInfo("Europe/Berlin"),
}

# 2026. 10. 13. 오후 3:21:05 KST
KO_DATE_RE = re.compile(
    r"(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.\s*(오전|오후)\s*(\d{1,2}):(\d{2}):(\d{2})\s*([A-Z]{2,5})?"
)
# Oct 13, 2026, 3:21:05 PM KST
EN_DATE_RE = re.compile(
    r"([A-Z][a-z]{2})\s+(\d{1,2}),\s*(\d{4}),\s*(\d{1,2}):(\d{2}):(\d{2})\s*([AP]M)\s*([A-Z]{2,5})?"
)
EN_MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], start=1)}

AD_MARKERS = ("Google 광고", "From Google Ads")
# Some locales/old exports render removed videos as plain text with no link.
REMOVED_MARKERS = ("삭제된 동영상", "removed", "비공개 동영상", "private video")
SHORTS_TOOL_MARKERS = ("Shorts 제작 도구", "Shorts creation tool")

_WS_RE = re.compile(r"[\s   ]+")


def _norm(s: str) -> str:
    return _WS_RE.sub(" ", s).strip()


def _to_24h(hour: int, pm: bool) -> int:
    hour %= 12
    return hour + 12 if pm else hour


def parse_timestamp(text: str, report: ParseReport | None = None) -> datetime | None:
    """Find and parse the first Korean- or English-format timestamp in text."""
    text = _norm(text)
    if m := KO_DATE_RE.search(text):
        y, mo, d, ampm, h, mi, s, tz = m.groups()
        hour = _to_24h(int(h), ampm == "오후")
        naive = datetime(int(y), int(mo), int(d), hour, int(mi), int(s))
    elif m := EN_DATE_RE.search(text):
        mon, d, y, h, mi, s, ampm, tz = m.groups()
        if mon not in EN_MONTHS:
            return None
        hour = _to_24h(int(h), ampm == "PM")
        naive = datetime(int(y), EN_MONTHS[mon], int(d), hour, int(mi), int(s))
    else:
        return None

    zone = TZ_ABBR.get(tz or "")
    if zone is None:
        zone = DEFAULT_TZ
        if report is not None:
            report.tz_fallbacks[tz or "<none>"] += 1
    return naive.replace(tzinfo=zone)


def extract_video_id(url: str) -> str | None:
    u = urlparse(url)
    host = u.netloc.lower()
    if host.endswith("youtu.be"):
        return u.path.lstrip("/") or None
    if "youtube.com" in host:
        if u.path == "/watch":
            return parse_qs(u.query).get("v", [None])[0]
        for prefix in ("/shorts/", "/live/", "/embed/"):
            if u.path.startswith(prefix):
                return u.path[len(prefix):].split("/")[0] or None
    return None


def _is_channel_url(url: str) -> bool:
    path = urlparse(url).path
    return path.startswith(("/channel/", "/@", "/user/", "/c/"))


def _class_has(el: etree._Element, name: str) -> bool:
    return name in (el.get("class") or "").split()


def _cell_lines(cell: etree._Element) -> list[str]:
    """Text of a cell split on <br>, preserving line structure."""
    lines = [cell.text or ""]
    for child in cell:
        if child.tag == "br":
            lines.append(child.tail or "")
        else:
            lines[-1] += "".join(child.itertext()) + (child.tail or "")
    return [_norm(l) for l in lines if _norm(l)]


def _parse_outer_cell(outer: etree._Element, report: ParseReport) -> WatchEvent | None:
    header = outer.xpath(".//div[contains(@class,'header-cell')]")
    header_text = _norm("".join(header[0].itertext())) if header else ""

    body_cells = outer.xpath(".//div[contains(@class,'content-cell') and contains(@class,'mdl-typography--body-1')]")
    if not body_cells:
        report.add_failure("no_body_cell", _norm("".join(outer.itertext())))
        return None
    body = body_cells[0]
    lines = _cell_lines(body)
    raw_text = " | ".join(lines)

    caption_cells = outer.xpath(".//div[contains(@class,'content-cell') and contains(@class,'mdl-typography--caption')]")
    caption_text = _norm(" ".join("".join(c.itertext()) for c in caption_cells))

    video_url = video_title = channel_url = channel_name = None
    for a in body.iter("a"):
        href = a.get("href") or ""
        text = _norm("".join(a.itertext()))
        if video_url is None and extract_video_id(href):
            video_url, video_title = href, text
        elif channel_url is None and _is_channel_url(href):
            channel_url, channel_name = href, text

    watched_at = parse_timestamp(" ".join(lines), report)
    if watched_at is None:
        report.add_failure("no_timestamp", raw_text)
        return None

    video_id = extract_video_id(video_url) if video_url else None
    # Removed videos: no link at all, or the link text is just the URL itself.
    is_unavailable = (
        video_url is None
        or not video_title
        or video_title.startswith(("http://", "https://"))
    )
    if video_url is None and not any(m in raw_text for m in REMOVED_MARKERS):
        # Non-watch activity that Takeout also puts in watch history.
        hrefs = [a.get("href") or "" for a in body.iter("a")]
        if any("/post/" in h for h in hrefs) or "목록을 확인함" in raw_text:
            report.counts["skipped:community_post"] += 1
        elif any(m in raw_text for m in SHORTS_TOOL_MARKERS):
            report.counts["skipped:shorts_tool"] += 1
        else:
            report.add_failure("no_video_link", raw_text)
        return None

    is_music = header_text == "YouTube Music" or (video_url or "").startswith("https://music.youtube.com")
    event = WatchEvent(
        title=None if is_unavailable else video_title,
        video_id=video_id,
        video_url=video_url,
        channel_name=channel_name,
        channel_url=channel_url,
        watched_at=watched_at,
        product="youtube_music" if is_music else "youtube",
        is_ad=any(m in caption_text for m in AD_MARKERS),
        is_unavailable=is_unavailable,
        raw_text=raw_text,
    )
    report.counts["product:" + event.product] += 1
    if event.is_ad:
        report.counts["ad"] += 1
    if event.is_unavailable:
        report.counts["unavailable"] += 1
    return event


def iter_watch_events(source: str | Path | IO[bytes], report: ParseReport) -> Iterator[WatchEvent]:
    """Stream WatchEvents from a Takeout HTML file path or binary file object."""
    if isinstance(source, Path):
        source = str(source)
    for _, el in etree.iterparse(source, events=("end",), tag="div", html=True, encoding="utf-8"):
        if not _class_has(el, "outer-cell"):
            continue
        report.total_cells += 1
        event = _parse_outer_cell(el, report)
        if event is not None:
            report.parsed += 1
            yield event
        # Free memory: drop this cell and already-processed siblings.
        el.clear()
        parent = el.getparent()
        if parent is not None:
            while el.getprevious() is not None:
                del parent[0]


def parse_takeout(source: str | Path | IO[bytes]) -> tuple[list[WatchEvent], ParseReport]:
    report = ParseReport()
    events = list(iter_watch_events(source, report))
    return events, report
