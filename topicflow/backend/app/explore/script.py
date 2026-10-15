"""Conversation script loader for the Explorer: lines like `A: 안녕하세요` / `B: ...` (consecutive turns allowed).

Strict on purpose (research data integrity): every non-empty line needs an A/B label; anything else is reported
with its line number instead of being guessed. `#` lines are comments. The script id is a hash of the parsed
turns, so every later request refers to exactly this text.
"""

import hashlib
import json
import re
from dataclasses import dataclass, field

from ..conversation_service import normalize_text

_LINE = re.compile(r"^\s*([ABab])\s*[:：]\s*(.*\S)\s*$")
MAX_TURNS = 500
MAX_TURN_CHARS = 500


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

    def view(self) -> dict:
        return {"id": self.id, "name": self.name, "turns": [t.__dict__ for t in self.turns], "errors": self.errors}

    def upto(self, turn: int) -> list[Turn]:
        """Only what was said up to (and including) `turn`: future turns never reach the model."""
        return self.turns[: max(0, min(turn, len(self.turns)))]


class ScriptError(ValueError):
    pass


def parse_script(text: str, name: str = "script") -> Script:
    turns: list[Turn] = []
    errors: list[str] = []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip().lstrip("﻿")
        if not line or line.startswith("#"):
            continue
        m = _LINE.match(line)
        if not m:
            errors.append(f"line {n}: no 'A:' / 'B:' speaker label")
            continue
        utterance = normalize_text(m.group(2))
        if not utterance:
            errors.append(f"line {n}: empty utterance")
            continue
        if len(utterance) > MAX_TURN_CHARS:
            errors.append(f"line {n}: longer than {MAX_TURN_CHARS} characters")
            continue
        idx = len(turns) + 1
        turns.append(Turn(idx, f"t{idx}", m.group(1).upper(), utterance))
        if len(turns) > MAX_TURNS:
            raise ScriptError(f"more than {MAX_TURNS} turns")
    if not turns:
        raise ScriptError("no speaker-labelled turns found" + (f" ({errors[0]})" if errors else ""))
    digest = hashlib.sha256(json.dumps([(t.speaker, t.text) for t in turns], ensure_ascii=False).encode()).hexdigest()[:16]
    return Script(digest, name, turns, errors)
