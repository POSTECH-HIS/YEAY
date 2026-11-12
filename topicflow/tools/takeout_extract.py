#!/usr/bin/env python3
"""Extract a minimal YouTube activity file from a Google Takeout export. Run it on YOUR OWN computer.

Only the standard library is used, so this single file can be copied and run anywhere with Python 3.9+:

    python3 takeout_extract.py ~/Downloads/takeout-2026....zip -o youtube_extract.json
    python3 takeout_extract.py ~/Downloads/Takeout/            -o youtube_extract.json

Then upload youtube_extract.json in the TopicFlow profile screen. Only the fields needed for the
interest profile leave your computer: video title, channel name and time for watches; query text and
time for searches; channel names for subscriptions. URLs, video IDs, ads and everything else are dropped.

Files are recognised by their content, not by their (localised) names:
  * activity JSON (watch/search history): a list of entries with "time" and "titleUrl";
    titleUrl ".../watch?v=" -> watch, ".../results?search_query=" -> search
  * activity HTML (Takeout's default "HTML" history format): each activity card is converted to the
    same entry shape as the JSON export (English and Korean date formats; other locales are reported)
  * subscriptions CSV: a column of channel IDs (UC...) and a column of channel URLs
ZIP archives are read in memory (never extracted to disk) with size, ratio and entry-count limits.
"""

from __future__ import annotations

import argparse
import csv
import html
import io
import json
import os
import re
import stat
import sys
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qs, urlparse

FORMAT = "topicflow-youtube-extract"
VERSION = 1

# Safety limits
MAX_FILE_BYTES = 200 * 1024 * 1024  # any single candidate file
MAX_TOTAL_BYTES = 1024 * 1024 * 1024  # all candidate files together
MAX_ZIP_ENTRIES = 200_000
MAX_COMPRESSION_RATIO = 200  # uncompressed/compressed, for entries > 1 MB
CANDIDATE_SUFFIXES = {".json", ".csv", ".html", ".htm"}

# Title wrappers Takeout adds around video titles (English / Korean / Japanese). Unknown locales keep the full title.
_WATCH_TITLE_PATTERNS = [
    re.compile(r"^Watched\s+(.+)$", re.S),
    re.compile(r"^(.+?)\s*을\(를\)\s*시청했습니다\.?$", re.S),
    re.compile(r"^(.+?)\s*시청함\.?$", re.S),
    re.compile(r"^(.+?)\s*を視聴しました$", re.S),
]
_CHANNEL_ID = re.compile(r"^UC[\w-]{20,24}$")
_CHANNEL_URL = re.compile(r"^https?://(www\.)?youtube\.com/(channel|@|c/|user/)", re.I)
_HTML_CELL = re.compile(r'<div class="outer-cell\b')
_HTML_HEADER = re.compile(r'mdl-typography--title">(.*?)<br', re.S)
_HTML_BODY = re.compile(r'<div class="content-cell [^"]*mdl-typography--body-1">(.*?)</div>', re.S)
_HTML_CAPTION = re.compile(r'<div class="content-cell [^"]*mdl-typography--caption">(.*?)</div>', re.S)
_HTML_LINK = re.compile(r'<a href="([^"]*)">(.*?)</a>', re.S)
_HTML_DETAILS = re.compile(r'<b>(?:세부정보|Details):</b><br>(.*?)(?:<b>|$)', re.S)
_HTML_TAG = re.compile(r"<[^>]+>")
# "2026. 10. 13. 오후 2:38:27 KST" / "Oct 13, 2026, 2:38:27 PM KST"
_KO_TIME = re.compile(r"^(\d{4})\. (\d{1,2})\. (\d{1,2})\. (오전|오후) (\d{1,2}):(\d{2}):(\d{2}) (\S+)$")
_EN_TIME = re.compile(r"^([A-Z][a-z]{2}) (\d{1,2}), (\d{4}), (\d{1,2}):(\d{2}):(\d{2}) (AM|PM) (\S+)$")
_MONTHS = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}
_TZ_HOURS = {
    "UTC": 0, "GMT": 0, "KST": 9, "JST": 9, "CET": 1, "CEST": 2, "BST": 1, "IST": 5.5,
    "EST": -5, "EDT": -4, "CST": -6, "CDT": -5, "MST": -7, "MDT": -6, "PST": -8, "PDT": -7,
}
_ISO_TIME = re.compile(r"^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})(?:\.(\d+))?(Z|[+-]\d{2}:\d{2})?$")


class TakeoutError(Exception):
    """User-facing error (message is safe to print: contains no personal data)."""


@dataclass
class Extract:
    watch: list[dict] = field(default_factory=list)
    searches: list[dict] = field(default_factory=list)
    subscriptions: list[dict] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)  # "kind: file name" for the summary
    skipped: dict[str, int] = field(default_factory=lambda: {"ads": 0, "removed_or_private": 0, "other_activity": 0})
    html_files: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- helpers


def parse_time(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    m = _ISO_TIME.match(value.strip())
    if not m:
        return None
    date, clock, frac, tz = m.groups()
    micro = (frac or "0")[:6].ljust(6, "0")
    offset = "+00:00" if tz in (None, "Z") else tz
    try:
        return datetime.fromisoformat(f"{date}T{clock}.{micro}{offset}").astimezone(timezone.utc)
    except ValueError:
        return None


def _tz_offset(name: str) -> timezone | None:
    if name in _TZ_HOURS:
        return timezone(timedelta(hours=_TZ_HOURS[name]))
    m = re.match(r"^(?:GMT|UTC)([+-])(\d{1,2})(?::?(\d{2}))?$", name)
    if m:
        sign = 1 if m.group(1) == "+" else -1
        return timezone(sign * timedelta(hours=int(m.group(2)), minutes=int(m.group(3) or 0)))
    return None


def parse_html_time(value: str) -> str | None:
    """Localised Takeout HTML timestamp -> ISO 8601 string accepted by parse_time, or None."""
    value = re.sub(r"\s+", " ", value.replace("\u202f", " ")).strip()
    m = _KO_TIME.match(value)
    if m:
        y, mo, d, ampm, h, mi, sec, tz = m.groups()
        pm = ampm == "오후"
    else:
        m = _EN_TIME.match(value)
        if not m or m.group(1) not in _MONTHS:
            return None
        mon, d, y, h, mi, sec, ampm, tz = m.groups()
        mo, pm = _MONTHS[mon], ampm == "PM"
    offset = _tz_offset(tz)
    if offset is None:
        return None
    hour = int(h) % 12 + (12 if pm else 0)
    try:
        dt = datetime(int(y), int(mo), int(d), hour, int(mi), int(sec), tzinfo=offset)
    except ValueError:
        return None
    return dt.isoformat()


def _html_text(fragment: str) -> str:
    return html.unescape(_HTML_TAG.sub("", fragment)).strip()


def html_activity_entries(text: str) -> list[dict]:
    """Converts Takeout's HTML activity cards into JSON-export-shaped entries."""
    entries = []
    for cell in _HTML_CELL.split(text)[1:]:
        body = _HTML_BODY.search(cell)
        if not body:
            continue
        lines = [ln for ln in body.group(1).split("<br>") if ln.strip()]
        if not lines:
            continue
        entry: dict = {"time": parse_html_time(_html_text(lines[-1])) or _html_text(lines[-1])}
        header = _HTML_HEADER.search(cell)
        if header:
            entry["header"] = _html_text(header.group(1))
        link = _HTML_LINK.search(lines[0])
        if link:
            entry["titleUrl"] = html.unescape(link.group(1))
            entry["title"] = _html_text(link.group(2))
        else:
            entry["title"] = _html_text(lines[0])
        for line in lines[1:-1]:
            sub = _HTML_LINK.fullmatch(line.strip())
            if sub and "/channel/" in sub.group(1):
                entry["subtitles"] = [{"name": _html_text(sub.group(2)), "url": html.unescape(sub.group(1))}]
                break
        caption = _HTML_CAPTION.search(cell)
        details = _HTML_DETAILS.search(caption.group(1)) if caption else None
        if details:
            names = [_html_text(d) for d in details.group(1).split("<br>")]
            entry["details"] = [{"name": n} for n in names if n]
        entries.append(entry)
    return entries


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _clean(text: str, limit: int = 200) -> str:
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _is_ad(entry: dict) -> bool:
    details = entry.get("details")
    if not isinstance(details, list):
        return False
    names = " ".join(str(d.get("name", "")) for d in details if isinstance(d, dict))
    return bool(re.search(r"ads|광고|広告", names, re.I))


def watch_title(raw_title: str) -> str | None:
    title = raw_title.strip()
    for pattern in _WATCH_TITLE_PATTERNS:
        m = pattern.match(title)
        if m:
            title = m.group(1).strip()
            break
    # Removed/private videos have the URL instead of a title
    if not title or title.startswith(("http://", "https://")):
        return None
    return _clean(title)


def search_query(title_url: str) -> str | None:
    values = parse_qs(urlparse(title_url).query).get("search_query")
    return _clean(values[0], 100) if values and values[0].strip() else None


# ---------------------------------------------------------------- content parsers


def parse_activity_json(data: object, out: Extract, name: str) -> bool:
    """Returns True if the JSON looked like a Takeout activity list (watch/search history)."""
    if not isinstance(data, list) or not data:
        return False
    sample = [e for e in data[:50] if isinstance(e, dict)]
    if not sample or not any("time" in e and ("titleUrl" in e or "title" in e) for e in sample):
        return False

    found = {"watch": 0, "search": 0}
    for entry in data:
        if not isinstance(entry, dict):
            continue
        when = parse_time(entry.get("time"))
        url = entry.get("titleUrl") if isinstance(entry.get("titleUrl"), str) else ""
        if when is None:
            out.skipped["other_activity"] += 1
            continue
        if _is_ad(entry):
            out.skipped["ads"] += 1
            continue
        parsed = urlparse(url)
        if "youtube.com" in parsed.netloc and parsed.path == "/watch":
            title = watch_title(str(entry.get("title", "")))
            if title is None:
                out.skipped["removed_or_private"] += 1
                continue
            subtitles = entry.get("subtitles")
            channel = ""
            if isinstance(subtitles, list) and subtitles and isinstance(subtitles[0], dict):
                channel = _clean(str(subtitles[0].get("name", "")), 100)
            out.watch.append({"title": title, "channel": channel, "time": _iso(when)})
            found["watch"] += 1
        elif "youtube.com" in parsed.netloc and parsed.path == "/results":
            query = search_query(url)
            if query is None:
                out.skipped["other_activity"] += 1
                continue
            out.searches.append({"query": query, "time": _iso(when)})
            found["search"] += 1
        else:
            out.skipped["other_activity"] += 1
    for kind, n in found.items():
        if n:
            out.sources.append(f"{kind} history ({n}): {name}")
    return True


def parse_subscriptions_csv(text: str, out: Extract, name: str) -> bool:
    rows = [r for r in csv.reader(io.StringIO(text)) if any(c.strip() for c in r)]
    if len(rows) < 2:
        return False
    header, body = rows[0], rows[1:]
    width = len(header)
    columns = [[r[i].strip() for r in body if len(r) > i] for i in range(width)]

    def share(col: list[str], pattern: re.Pattern) -> float:
        return sum(bool(pattern.match(v)) for v in col) / max(len(col), 1)

    id_col = next((i for i, c in enumerate(columns) if share(c, _CHANNEL_ID) > 0.8), None)
    url_col = next((i for i, c in enumerate(columns) if share(c, _CHANNEL_URL) > 0.8), None)
    if id_col is None or url_col is None:
        return False
    title_cols = [i for i in range(width) if i not in (id_col, url_col)]
    if not title_cols:
        return False
    title_col = title_cols[0]
    n = 0
    for r in body:
        if len(r) > title_col and r[title_col].strip():
            out.subscriptions.append({"channel": _clean(r[title_col], 100)})
            n += 1
    out.sources.append(f"subscriptions ({n}): {name}")
    return True


def _looks_like_activity_html(text: str) -> bool:
    head = text[:200_000]
    return "youtube.com/watch?v=" in head or "search_query=" in head


def parse_candidate(name: str, raw: bytes, out: Extract) -> None:
    suffix = PurePosixPath(name).suffix.lower()
    text = raw.decode("utf-8-sig", errors="replace")
    if suffix == ".json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return
        parse_activity_json(data, out, name)
    elif suffix == ".csv":
        parse_subscriptions_csv(text, out, name)
    elif suffix in (".html", ".htm") and _looks_like_activity_html(text):
        entries = html_activity_entries(text)
        before = len(out.watch) + len(out.searches)
        if not parse_activity_json(entries, out, name) or len(out.watch) + len(out.searches) == before:
            out.html_files.append(name)  # layout or date locale not recognised


# ---------------------------------------------------------------- input walkers


def _read_zip(path: Path, out: Extract) -> None:
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise TakeoutError(f"올바른 ZIP 파일이 아닙니다: {path.name}") from None
    with archive:
        entries = archive.infolist()
        if len(entries) > MAX_ZIP_ENTRIES:
            raise TakeoutError("ZIP 안의 파일 수가 너무 많습니다.")
        total = 0
        for info in entries:
            name = info.filename
            pure = PurePosixPath(name.replace("\\", "/"))
            if info.is_dir() or pure.suffix.lower() not in CANDIDATE_SUFFIXES:
                continue
            if pure.is_absolute() or ".." in pure.parts or re.match(r"^[A-Za-z]:", name):
                continue  # suspicious path: ignored (nothing is ever written to disk anyway)
            if info.file_size > MAX_FILE_BYTES:
                raise TakeoutError(f"ZIP 안의 파일이 너무 큽니다: {pure.name}")
            if info.file_size > 1024 * 1024 and info.file_size > MAX_COMPRESSION_RATIO * max(info.compress_size, 1):
                raise TakeoutError(f"압축률이 비정상적으로 높은 파일이 있어 중단합니다(압축 폭탄 의심): {pure.name}")
            total += info.file_size
            if total > MAX_TOTAL_BYTES:
                raise TakeoutError("ZIP 안의 대상 파일 총 크기가 너무 큽니다.")
            with archive.open(info) as fh:
                raw = fh.read(MAX_FILE_BYTES + 1)  # header sizes can lie: cap the actual read
            if len(raw) > MAX_FILE_BYTES:
                raise TakeoutError(f"ZIP 안의 파일이 너무 큽니다: {pure.name}")
            parse_candidate(str(pure), raw, out)


def _read_file(path: Path, out: Extract, display: str) -> None:
    st = path.lstat()
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        return
    if st.st_size > MAX_FILE_BYTES:
        raise TakeoutError(f"파일이 너무 큽니다: {path.name}")
    parse_candidate(display, path.read_bytes(), out)


def _read_dir(root: Path, out: Extract) -> None:
    total = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [d for d in dirnames if not (Path(dirpath) / d).is_symlink()]
        for fn in filenames:
            p = Path(dirpath) / fn
            if p.suffix.lower() not in CANDIDATE_SUFFIXES or p.is_symlink():
                continue
            total += p.stat().st_size
            if total > MAX_TOTAL_BYTES:
                raise TakeoutError("대상 파일 총 크기가 너무 큽니다.")
            _read_file(p, out, str(p.relative_to(root)))


def collect(paths: list[Path]) -> Extract:
    out = Extract()
    for path in paths:
        if not path.exists():
            raise TakeoutError(f"경로를 찾을 수 없습니다: {path}")
        if path.is_dir():
            _read_dir(path, out)
        elif zipfile.is_zipfile(path):
            _read_zip(path, out)
        elif path.suffix.lower() in CANDIDATE_SUFFIXES:
            _read_file(path, out, path.name)
        else:
            raise TakeoutError(f"지원하지 않는 입력입니다(ZIP, 폴더, JSON/CSV 파일만 지원): {path.name}")
    return out


# ---------------------------------------------------------------- output


def _dedupe(items: list[dict], keys: tuple[str, ...]) -> list[dict]:
    seen, result = set(), []
    for it in items:
        k = tuple(it.get(x) for x in keys)
        if k not in seen:
            seen.add(k)
            result.append(it)
    return result


def build_extract(
    paths: list[Path],
    since_days: int | None = 730,
    max_watch: int = 5000,
    max_searches: int = 2000,
    now: datetime | None = None,
) -> tuple[dict, Extract]:
    ex = collect(paths)
    if not (ex.watch or ex.searches or ex.subscriptions):
        if ex.html_files:
            raise TakeoutError(
                "시청/검색 기록이 해석할 수 없는 HTML 형식입니다(영어·한국어만 지원). Google Takeout에서 'YouTube 및 YouTube Music' → "
                "'여러 형식' → 기록 형식을 JSON으로 바꿔 다시 내보내 주세요."
            )
        raise TakeoutError(
            "YouTube 시청 기록, 검색 기록, 구독 정보를 찾지 못했습니다. "
            "Takeout에 'YouTube 및 YouTube Music' 데이터가 포함되어 있는지 확인해 주세요."
        )
    now = now or datetime.now(timezone.utc)
    cutoff = _iso(now - timedelta(days=since_days)) if since_days else None

    def recent(items: list[dict], limit: int) -> list[dict]:
        items = [i for i in items if cutoff is None or i["time"] >= cutoff]
        items.sort(key=lambda i: i["time"], reverse=True)
        return items[:limit]

    watch = recent(_dedupe(ex.watch, ("time", "title")), max_watch)
    searches = recent(_dedupe(ex.searches, ("time", "query")), max_searches)
    subs = _dedupe(ex.subscriptions, ("channel",))
    result = {
        "format": FORMAT,
        "version": VERSION,
        "generated_at": _iso(now),
        "since": cutoff,
        "watch": watch,
        "searches": searches,
        "subscriptions": subs,
    }
    return result, ex


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Google Takeout YouTube 데이터에서 TopicFlow용 최소 추출 파일을 만듭니다.")
    ap.add_argument("inputs", nargs="+", type=Path, help="Takeout ZIP, 압축 해제한 폴더, 또는 JSON/CSV 파일")
    ap.add_argument("-o", "--output", type=Path, default=Path("youtube_extract.json"))
    ap.add_argument("--since-days", type=int, default=730, help="최근 N일 기록만 포함 (0 = 전체, 기본 730)")
    ap.add_argument("--max-watch", type=int, default=5000)
    ap.add_argument("--max-searches", type=int, default=2000)
    args = ap.parse_args(argv)
    try:
        result, ex = build_extract(args.inputs, args.since_days or None, args.max_watch, args.max_searches)
    except TakeoutError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2

    fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=1)
    # Summary only — never print the records themselves
    print("발견한 데이터:")
    for s in ex.sources:
        print(f"  - {s}")
    if ex.html_files:
        print(f"  (해석하지 못한 HTML 기록 파일 {len(ex.html_files)}개는 건너뜀 — JSON으로 내보내 주세요)")
    print(f"제외: 광고 {ex.skipped['ads']}, 삭제/비공개 영상 {ex.skipped['removed_or_private']}, 기타 활동 {ex.skipped['other_activity']}")
    print(
        f"저장: {args.output} (시청 {len(result['watch'])}, 검색 {len(result['searches'])}, "
        f"구독 {len(result['subscriptions'])}; 기간 제한: {result['since'] or '없음'})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
