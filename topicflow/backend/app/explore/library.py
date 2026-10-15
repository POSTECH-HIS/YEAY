"""Built-in Scenario Library: synthetic two-person scripts shipped with the code (`scenarios/*.txt`, dialogue only)
plus their metadata in `scenarios/catalog.json` (kept separate from the dialogue).

Metadata is for navigation only. It is returned to the dashboard but never to the model: titles, descriptions and
roles could reveal how a conversation continues, and the model may only see turns 1..N. Turn counts and checksums
are computed from the parsed script, not trusted from the catalog.
"""

import json
import logging
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from .script import MAX_SCRIPT_BYTES, Script, ScriptError, parse_script

log = logging.getLogger("topicflow.explore")

LIBRARY_DIR = Path(__file__).parent / "scenarios"
_ID = r"^[a-z0-9][a-z0-9_-]{1,40}$"
_FILE = r"^[a-z0-9][a-z0-9_-]{1,60}\.txt$"


class ScenarioMeta(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=_ID)
    title: str = Field(min_length=1, max_length=60)
    description: str = Field(default="", max_length=200)
    category: str = Field(min_length=1, max_length=40)
    language: str = Field(default="ko", pattern=r"^[a-z]{2}$")
    roles: dict[str, str] = Field(default_factory=dict)  # {"A": "교수", "B": "학생"} when known
    file: str = Field(pattern=_FILE)
    source: str = Field(default="", max_length=200)


class ScenarioLibrary:
    def __init__(self, directory: Path = LIBRARY_DIR):
        self.dir = directory
        self.meta: dict[str, ScenarioMeta] = {}
        self.scripts: dict[str, Script] = {}
        self.problems: list[str] = []
        self._load()

    def _load(self) -> None:
        catalog = self.dir / "catalog.json"
        if not catalog.is_file():
            self.problems.append("catalog.json missing")
            return
        for raw in json.loads(catalog.read_text(encoding="utf-8")).get("scenarios", []):
            try:
                meta = ScenarioMeta.model_validate(raw)
                if set(meta.roles) - {"A", "B"}:
                    raise ValueError("roles may only name A and B")
                path = (self.dir / meta.file).resolve()
                if path.parent != self.dir.resolve() or not path.is_file() or path.stat().st_size > MAX_SCRIPT_BYTES:
                    raise ValueError(f"script file {meta.file} missing or too large")
                script = parse_script(path.read_text(encoding="utf-8"), meta.file, "txt", "library")
                if script.errors:
                    raise ValueError(f"{meta.file}: {script.errors[0]}")
            except (ValueError, ScriptError, UnicodeDecodeError) as exc:
                self.problems.append(f"{raw.get('id', '?') if isinstance(raw, dict) else '?'}: {exc}")
                continue
            if meta.id in self.meta:
                self.problems.append(f"{meta.id}: duplicate id")
                continue
            script.title, script.scenario_id = meta.title, meta.id
            self.meta[meta.id], self.scripts[meta.id] = meta, script
        for problem in self.problems:
            log.warning("scenario library: %s", problem)

    def listing(self) -> list[dict]:
        out = []
        for sid, meta in self.meta.items():
            s = self.scripts[sid]
            out.append(meta.model_dump() | {"turns": len(s.turns), "checksum": s.id,
                                             "speakers": {k: sum(t.speaker == k for t in s.turns) for k in ("A", "B")}})
        return out

    def get(self, scenario_id: str) -> Script | None:
        if not re.match(_ID, scenario_id):
            return None
        return self.scripts.get(scenario_id)
