"""Takeout upload: the watch history inside a Takeout .zip (or the .html itself) -> parsed, filtered watch events.

Adapted from feat/interest-profiler (`participants.py`: zip member lookup, Korean/English file names, macOS NFD names,
zip-bomb guard). Different from the original on purpose: the raw file is never kept. The upload is streamed to a
private temporary file, the history member is parsed in place, and only the minimal fields of the events inside the
analysis period (title, video id, channel name/url, time, YouTube vs YouTube Music) are returned for storage; ads,
removed videos and everything outside the period are dropped. Parse/filter statistics are counts only.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import unicodedata
import zipfile
from dataclasses import dataclass
from pathlib import Path

from .filtering import FilterConfig, filter_events
from .models import WatchEvent
from .takeout import parse_takeout

# Takeout file name of the watch history, per export language.
HISTORY_NAMES = {"시청 기록.html", "watch-history.html"}
MAX_HISTORY_BYTES = 1024 * 1024 * 1024  # zip-bomb guard: no real watch history is near 1 GB
ZIP_MAGIC = b"PK\x03\x04"


class UploadError(ValueError):
    """`code` goes to the API; the Korean message is shown to the person as is (never contains file content)."""

    def __init__(self, code: str, message: str):
        super().__init__(code)
        self.code = code
        self.message = message


@dataclass
class TakeoutResult:
    events: list[WatchEvent]  # kept events only (in the period, no ads, no removed videos)
    summary: dict  # counts and dates only


def _history_member(zf: zipfile.ZipFile) -> zipfile.ZipInfo:
    found = [i for i in zf.infolist()
             if not i.is_dir() and unicodedata.normalize("NFC", Path(i.filename).name) in HISTORY_NAMES]
    if not found:
        raise UploadError("no_watch_history", "zip 안에서 시청 기록 파일(시청 기록.html / watch-history.html)을 찾지 못했어요. "
                          "Takeout에서 'YouTube 및 YouTube Music'의 기록을 HTML 형식으로 내보냈는지 확인해 주세요.")
    if len(found) > 1:
        raise UploadError("several_histories", "zip 안에 시청 기록 파일이 여러 개 있어요. 한 계정의 Takeout만 올려 주세요.")
    return found[0]


def _private_tmp(directory: Path, suffix: str) -> Path:
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".takeout-", suffix=suffix, dir=directory)  # mode 0600
    os.close(fd)
    return Path(name)


def history_html(upload: Path, work_dir: Path) -> Path:
    """Path of the watch-history HTML for an uploaded file: the file itself, or the history member extracted from a
    zip into a private temporary file (the rest of the zip is never written). The caller deletes what it gets back."""
    with upload.open("rb") as fh:
        head = fh.read(4)
    if head == ZIP_MAGIC:
        try:
            zf = zipfile.ZipFile(upload)
        except zipfile.BadZipFile:
            raise UploadError("bad_zip", "zip 파일을 열 수 없어요. 파일이 손상되지 않았는지 확인해 주세요.") from None
        with zf:
            info = _history_member(zf)
            if info.file_size > MAX_HISTORY_BYTES:
                raise UploadError("history_too_large", "시청 기록 파일이 너무 커요.")
            out = _private_tmp(work_dir, ".html")
            try:
                with zf.open(info) as src, out.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
            except Exception:
                out.unlink(missing_ok=True)
                raise
            return out
    if head[:1] in (b"<", b"\xef") or head.lower().startswith(b"<!do"):  # HTML (or UTF-8 BOM + HTML)
        return upload
    raise UploadError("unsupported_file", "Takeout zip 파일이나 시청 기록 .html 파일을 올려 주세요.")


def read_takeout(upload: Path, work_dir: Path, cfg: FilterConfig = FilterConfig()) -> TakeoutResult:
    """Parse + filter an uploaded Takeout file. Seconds, no LLM. Temporary files are removed before returning."""
    html = history_html(upload, work_dir)
    try:
        events, prep = parse_takeout(html)
    finally:
        if html != upload:
            html.unlink(missing_ok=True)
    if prep.parsed == 0:
        raise UploadError("no_records", "시청 기록을 하나도 읽지 못했어요. Takeout의 시청 기록 HTML 파일이 맞는지 확인해 주세요.")
    kept, frep = filter_events(events, cfg)
    summary = {
        "parsed": prep.parsed,
        "skipped": prep.skipped,
        "failed": prep.failed,
        "earliest": frep.earliest.isoformat() if frep.earliest else None,
        "latest": frep.latest.isoformat() if frep.latest else None,
        "period": [str(cfg.start), str(cfg.end)],
        "kept": frep.kept,
        "kept_by_product": dict(frep.kept_by_product),
        "excluded": dict(frep.excluded),
        "coverage_warnings": frep.coverage_warnings,
    }
    for e in kept:
        e.raw_text = ""  # debugging aid of the parser; never stored
    return TakeoutResult(events=kept, summary=summary)
