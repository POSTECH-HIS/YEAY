"""Per-participant storage and Takeout upload handling.

Each participant gets data/participants/<ID>/ (gitignored, like all of data/):

    watch-history.html   raw Takeout watch history (deletable after analysis)
    summary.json         parse + filter stats shown before analysis
    status.json          background analysis job state
    analysis.log         worker output
    interests.json       inferred interests
    review.json          Keep / Hide / Not me decisions (+ history)
    interest_profile.json  Keep-only export

IDs are pseudonymous codes (P01), never names: they end up in folder names
and in the exported file.
"""
from __future__ import annotations

import json
import re
import shutil
import unicodedata
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from yeay_profiler.filtering import FilterConfig, filter_events
from yeay_profiler.parsing.takeout import parse_takeout

DEFAULT_ROOT = Path("data/participants")
PID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
# Takeout file name of the watch history, per export language.
HISTORY_NAMES = {"시청 기록.html", "watch-history.html"}
MAX_HISTORY_BYTES = 1024 * 1024 * 1024  # zip-bomb guard: no real watch history is near 1 GB


class UploadError(ValueError):
    """Shown to the participant as is, so messages are in Korean."""


def valid_pid(pid: str) -> bool:
    return bool(PID_RE.match(pid))


@dataclass(frozen=True)
class Participant:
    pid: str
    root: Path = DEFAULT_ROOT

    def __post_init__(self):
        if not valid_pid(self.pid):  # also blocks path traversal ('../x')
            raise ValueError(f"invalid participant id: {self.pid!r}")

    @property
    def dir(self) -> Path:
        return self.root / self.pid

    raw = property(lambda self: self.dir / "watch-history.html")
    summary_path = property(lambda self: self.dir / "summary.json")
    status_path = property(lambda self: self.dir / "status.json")
    log_path = property(lambda self: self.dir / "analysis.log")
    interests_path = property(lambda self: self.dir / "interests.json")
    review_path = property(lambda self: self.dir / "review.json")
    export_path = property(lambda self: self.dir / "interest_profile.json")

    def summary(self) -> dict | None:
        if not self.summary_path.exists():
            return None
        return json.loads(self.summary_path.read_text(encoding="utf-8"))

    def delete_raw(self) -> None:
        self.raw.unlink(missing_ok=True)


def list_participants(root: Path = DEFAULT_ROOT) -> list[str]:
    if not root.exists():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir() and valid_pid(p.name))


def _history_member(zf: zipfile.ZipFile) -> zipfile.ZipInfo:
    found = [i for i in zf.infolist()
             if not i.is_dir() and unicodedata.normalize("NFC", Path(i.filename).name) in HISTORY_NAMES]
    if not found:
        raise UploadError("zip 안에서 시청 기록 파일(시청 기록.html / watch-history.html)을 찾지 못했어요. "
                          "Takeout에서 'YouTube 및 YouTube Music'의 시청 기록을 HTML 형식으로 내보냈는지 확인해 주세요.")
    if len(found) > 1:
        raise UploadError("zip 안에 시청 기록 파일이 여러 개 있어요. 한 계정의 Takeout만 올려 주세요.")
    return found[0]


def save_upload(p: Participant, filename: str, data: IO[bytes]) -> None:
    """Store the watch history from an uploaded Takeout .zip or the .html itself.
    Only the history member is extracted; the rest of the zip is never written."""
    p.dir.mkdir(parents=True, exist_ok=True)
    tmp = p.raw.with_suffix(".part")
    name = filename.lower()
    try:
        if name.endswith(".zip"):
            try:
                zf = zipfile.ZipFile(data)
            except zipfile.BadZipFile as exc:
                raise UploadError("zip 파일을 열 수 없어요. 파일이 손상되지 않았는지 확인해 주세요.") from exc
            with zf:
                info = _history_member(zf)
                if info.file_size > MAX_HISTORY_BYTES:
                    raise UploadError("시청 기록 파일이 너무 커요.")
                with zf.open(info) as src, tmp.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
        elif name.endswith(".html"):
            with tmp.open("wb") as dst:
                shutil.copyfileobj(data, dst)
        else:
            raise UploadError("Takeout zip 파일이나 시청 기록 .html 파일을 올려 주세요.")
        tmp.replace(p.raw)
    finally:
        tmp.unlink(missing_ok=True)
    # a new upload invalidates anything computed from the previous one
    for path in (p.summary_path, p.status_path, p.interests_path):
        path.unlink(missing_ok=True)


def summarize(p: Participant, cfg: FilterConfig = FilterConfig()) -> dict:
    """Parse + filter the stored history (seconds, no LLM) and save the stats
    shown before analysis starts."""
    events, prep = parse_takeout(p.raw)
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
    if prep.parsed == 0:
        raise UploadError("시청 기록을 하나도 읽지 못했어요. Takeout의 시청 기록 HTML 파일이 맞는지 확인해 주세요.")
    p.summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary
