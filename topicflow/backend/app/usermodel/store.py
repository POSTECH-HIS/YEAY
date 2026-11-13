"""SQLite storage of one person's User Model (profiles/<slot>/user_model.db, dir 0700, file 0600).

Tables: evidence (one row per Evidence), interest (one row per Interest, ordered), meta (model-level fields),
edit_log (user actions on interests: what changed, when; for research and for undoing mistakes).
Rows hold JSON documents validated by the Pydantic schemas on read. Deleting the slot deletes the file.
"""

import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from .schemas import BuildInfo, Evidence, Interest, SourceStatus, UserModel

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS evidence (evidence_id TEXT PRIMARY KEY, doc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS interest (interest_id TEXT PRIMARY KEY, position INTEGER NOT NULL, doc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS edit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, interest_id TEXT, action TEXT NOT NULL, fields TEXT NOT NULL
);
"""


class UserModelStore:
    FILE = "user_model.db"

    def __init__(self, directory: Path):
        self.dir = directory
        self.path = directory / self.FILE
        self._lock = threading.Lock()

    def _connect(self) -> sqlite3.Connection:
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)
        if not self.path.exists():
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT, 0o600)
            os.close(fd)
        os.chmod(self.path, 0o600)
        con = sqlite3.connect(self.path)
        con.executescript(SCHEMA)
        return con

    def exists(self) -> bool:
        if not self.path.is_file():
            return False
        with self._lock, self._connect() as con:
            return con.execute("SELECT 1 FROM meta WHERE key='created_at'").fetchone() is not None

    def save(self, model: UserModel, evidence: list[Evidence]) -> None:
        """Replaces the whole model (build / rebuild). The edit log is kept."""
        with self._lock, self._connect() as con:
            row = con.execute("SELECT value FROM meta WHERE key='revision'").fetchone()
            revision = (int(row[0]) if row else 0) + 1
            con.execute("DELETE FROM meta")
            con.execute("DELETE FROM evidence")
            con.execute("DELETE FROM interest")
            meta = {
                "created_at": model.created_at.isoformat(), "updated_at": model.updated_at.isoformat(),
                "sources": json.dumps([s.model_dump(mode="json") for s in model.sources]),
                "build": model.build.model_dump_json(), "rejected": json.dumps(model.rejected, ensure_ascii=False),
                "revision": str(revision),
            }
            con.executemany("INSERT INTO meta VALUES (?, ?)", list(meta.items()))
            con.executemany("INSERT INTO evidence VALUES (?, ?)", [(e.evidence_id, e.model_dump_json()) for e in evidence])
            con.executemany("INSERT INTO interest VALUES (?, ?, ?)",
                            [(i.interest_id, n, i.model_dump_json()) for n, i in enumerate(model.interests)])

    def load(self) -> UserModel | None:
        if not self.path.is_file():
            return None
        with self._lock, self._connect() as con:
            meta = dict(con.execute("SELECT key, value FROM meta").fetchall())
            if "created_at" not in meta:
                return None
            interests = [Interest.model_validate_json(d) for (d,) in con.execute("SELECT doc FROM interest ORDER BY position")]
        return UserModel(
            created_at=datetime.fromisoformat(meta["created_at"]), updated_at=datetime.fromisoformat(meta["updated_at"]),
            sources=[SourceStatus.model_validate(s) for s in json.loads(meta["sources"])],
            build=BuildInfo.model_validate_json(meta["build"]), interests=interests, rejected=json.loads(meta["rejected"]),
            revision=int(meta.get("revision", "0")),
        )

    def evidence(self, ids: list[str] | None = None) -> list[Evidence]:
        if not self.path.is_file():
            return []
        with self._lock, self._connect() as con:
            if ids is None:
                rows = con.execute("SELECT doc FROM evidence").fetchall()
            else:
                rows = []
                for i in range(0, len(ids), 500):
                    part = ids[i : i + 500]
                    rows += con.execute(f"SELECT doc FROM evidence WHERE evidence_id IN ({','.join('?' * len(part))})", part).fetchall()
        return [Evidence.model_validate_json(d) for (d,) in rows]

    def put_interests(self, interests: list[Interest], rejected: list[str], action: str, interest_id: str | None, fields: dict) -> None:
        """Writes the edited interest list and one edit-log row in one transaction."""
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as con:
            con.execute("DELETE FROM interest")
            con.executemany("INSERT INTO interest VALUES (?, ?, ?)", [(i.interest_id, n, i.model_dump_json()) for n, i in enumerate(interests)])
            con.execute("INSERT OR REPLACE INTO meta VALUES ('updated_at', ?)", (now,))
            row = con.execute("SELECT value FROM meta WHERE key='revision'").fetchone()
            con.execute("INSERT OR REPLACE INTO meta VALUES ('revision', ?)", (str((int(row[0]) if row else 0) + 1),))
            con.execute("INSERT OR REPLACE INTO meta VALUES ('rejected', ?)", (json.dumps(rejected, ensure_ascii=False),))
            con.execute("INSERT INTO edit_log (at, interest_id, action, fields) VALUES (?, ?, ?, ?)",
                        (now, interest_id, action, json.dumps(fields, ensure_ascii=False, default=str)))

    def edit_log(self, limit: int = 200) -> list[dict]:
        if not self.path.is_file():
            return []
        with self._lock, self._connect() as con:
            rows = con.execute("SELECT at, interest_id, action, fields FROM edit_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [{"at": a, "interest_id": i, "action": act, "fields": json.loads(f)} for a, i, act, f in rows]

    def delete(self) -> None:
        for suffix in ("", "-journal", "-wal", "-shm"):
            Path(str(self.path) + suffix).unlink(missing_ok=True)
