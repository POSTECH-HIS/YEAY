"""Conversation script loader for the Explorer. One validation pipeline for every source (built-in scenario,
server folder, uploaded file, pasted text) and every format:

- txt:  one utterance per line, `A: 안녕하세요` / `B: ...` (half- or full-width colon). Consecutive turns by the same
        speaker are allowed (no alternation is assumed). Empty lines are skipped, `#` lines are comments.
- json: `{"title": "...", "turns": [{"speaker": "A", "text": "..."}, ...]}` (or just the list of turns).
- csv:  two columns `speaker,text` (header row optional); quoted fields may contain commas.

Strict on purpose (research data integrity): a line or entry that cannot be read is reported with its line number
(or JSON index) and reason, never guessed or silently dropped; the client refuses to load a script with errors,
because a missing line would shift every later turn. The input is untrusted data: it is only parsed, never executed
or rendered as HTML, and the supplied name/title are display text only (sanitized, never sent to the model). The
script id is a hash of the parsed turns, so the same dialogue gets the same id whatever its source or format.
"""

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass, field

from ..conversation_service import normalize_text

_LINE = re.compile(r"^\s*([ABab])\s*[:：]\s*(.*\S)\s*$")
_LABEL_ONLY = re.compile(r"^\s*([ABab])\s*[:：]\s*$")
FORMATS = ("txt", "json", "csv")
MAX_TURNS = 500
MAX_TURN_CHARS = 500
MAX_SCRIPT_BYTES = 64 * 1024  # UTF-8 bytes of the script text (file or paste)
MAX_ERRORS = 50  # reported per script (the rest are counted)


@dataclass
class Turn:
    index: int  # 1-based
    id: str  # "t1", ... (the ids the model sees and cites as evidence)
    speaker: str  # "A" | "B"
    text: str


@dataclass
class Script:
    id: str
    name: str
    turns: list[Turn]
    errors: list[str] = field(default_factory=list)
    format: str = "txt"
    source: str = "paste"  # library | server | upload | paste (display / export only)
    title: str = ""
    scenario_id: str | None = None

    def view(self) -> dict:
        return {"id": self.id, "name": self.name, "title": self.title or self.name, "format": self.format, "source": self.source,
                "scenario_id": self.scenario_id, "turns": [t.__dict__ for t in self.turns], "errors": self.errors,
                "speakers": sorted({t.speaker for t in self.turns})}

    def upto(self, turn: int) -> list[Turn]:
        """Only what was said up to (and including) `turn`: future turns never reach the model."""
        return self.turns[: max(0, min(turn, len(self.turns)))]


class ScriptError(ValueError):
    pass


def clean_label(value: object, limit: int = 60) -> str:
    """A name or title from an untrusted file: printable text only, collapsed whitespace, bounded length."""
    text = re.sub(r"[\x00-\x1f\x7f<>]", " ", str(value) if value is not None else "")
    return re.sub(r"\s+", " ", text).strip()[:limit]


def context_hash(turns: list[Turn]) -> str:
    """Identifies exactly what the model saw (speakers + texts of the visible turns)."""
    return hashlib.sha256(json.dumps([(t.speaker, t.text) for t in turns], ensure_ascii=False).encode()).hexdigest()[:16]


def detect_format(text: str, filename: str = "") -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext in FORMATS:
        return ext
    return "json" if text.lstrip("﻿ \t\r\n")[:1] in ("{", "[") else "txt"


class _Collector:
    def __init__(self) -> None:
        self.turns: list[Turn] = []
        self.errors: list[str] = []
        self.error_count = 0

    def error(self, where: str, reason: str) -> None:
        self.error_count += 1
        if len(self.errors) < MAX_ERRORS:
            self.errors.append(f"{where}: {reason}")

    def add(self, where: str, speaker: object, text: object) -> None:
        spk = str(speaker).strip().upper() if isinstance(speaker, str) else ""
        if spk not in ("A", "B"):
            self.error(where, "speaker must be A or B")
            return
        if not isinstance(text, str):
            self.error(where, "text must be a string")
            return
        utterance = normalize_text(text)
        if not utterance:
            self.error(where, "empty utterance")
            return
        if len(utterance) > MAX_TURN_CHARS:
            self.error(where, f"longer than {MAX_TURN_CHARS} characters")
            return
        if len(self.turns) >= MAX_TURNS:
            raise ScriptError(f"more than {MAX_TURNS} turns")
        idx = len(self.turns) + 1
        self.turns.append(Turn(idx, f"t{idx}", spk, utterance))


def _parse_txt(text: str, c: _Collector) -> str:
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = _LINE.match(line)
        if m:
            c.add(f"line {n}", m.group(1), m.group(2))
        elif _LABEL_ONLY.match(line):
            c.error(f"line {n}", "empty utterance")
        else:
            c.error(f"line {n}", "no 'A:' / 'B:' speaker label")
    return ""


def _parse_json(text: str, c: _Collector) -> str:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ScriptError(f"invalid JSON (line {exc.lineno}, column {exc.colno}: {exc.msg})") from None
    title = ""
    if isinstance(data, dict):
        title = clean_label(data.get("title", ""), 80)
        data = data.get("turns")
    if not isinstance(data, list):
        raise ScriptError('JSON must be {"turns": [{"speaker": "A", "text": "..."}, ...]} or a list of turns')
    for i, item in enumerate(data):
        if not isinstance(item, dict):
            c.error(f"turns[{i}]", 'expected {"speaker": ..., "text": ...}')
            continue
        c.add(f"turns[{i}]", item.get("speaker"), item.get("text"))
    return title


def _parse_csv(text: str, c: _Collector) -> str:
    reader = csv.reader(io.StringIO(text))
    try:
        for row in reader:
            n = reader.line_num
            cells = [x.strip() for x in row]
            if not any(cells) or cells[0].startswith("#"):
                continue
            if len(c.turns) == 0 and not c.error_count and [x.lower() for x in cells[:2]] == ["speaker", "text"]:
                continue  # header row
            if len(cells) < 2:
                c.error(f"line {n}", "expected two columns: speaker,text")
                continue
            if len(cells) > 2 and any(cells[2:]):
                c.error(f"line {n}", "more than two columns (quote text that contains commas)")
                continue
            c.add(f"line {n}", cells[0], cells[1])
    except csv.Error as exc:
        raise ScriptError(f"invalid CSV (line {reader.line_num}: {exc})") from None
    return ""


def parse_script(text: str, name: str = "script", fmt: str = "txt", source: str = "paste") -> Script:
    if fmt not in FORMATS:
        raise ScriptError(f"unsupported format (use {', '.join(FORMATS)})")
    if len(text.encode("utf-8", "surrogatepass")) > MAX_SCRIPT_BYTES:
        raise ScriptError(f"script larger than {MAX_SCRIPT_BYTES // 1024} KB")
    if "\x00" in text:
        raise ScriptError("binary content (NUL bytes) is not a conversation script")
    text = text.lstrip("﻿")
    c = _Collector()
    title = {"txt": _parse_txt, "json": _parse_json, "csv": _parse_csv}[fmt](text, c)
    if c.error_count > len(c.errors):
        c.errors.append(f"... and {c.error_count - len(c.errors)} more")
    if not c.turns:
        raise ScriptError("no speaker-labelled turns found" + (f" ({c.errors[0]})" if c.errors else ""))
    return Script(context_hash(c.turns), clean_label(name) or "script", c.turns, c.errors, fmt, source, title)
