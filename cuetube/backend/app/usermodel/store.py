"""SQLite storage of one person's User Model (profiles/<slot>/user_model.db, dir 0700, file 0600).

Tables (schema version in PRAGMA user_version):
  meta            model-level fields of the current model (revision, build info, rejected names)
  interest        the current interests (one JSON document per row, ordered)
  evidence        aggregated evidence records referenced by interests (channel / video / artist from the Takeout
                  watch history, or a record read through the YouTube account connection). Upserted, never pruned
                  by a rebuild, so interests of earlier revisions stay explainable.
  edit_log        user actions on interests (what changed, when)
  -- schema 2 (interest profiler, 2026-11-18) --
  model_version   a snapshot of the model (without evidence rows) for every revision: rebuilds never overwrite an
                  earlier version, and a past recommendation can be explained with the revision it used
  watch_event     minimal fields of the Takeout watch-history events inside the analysis period (no raw file)
  account_record  records read through the YouTube account connection (OAuth), input of the next build
  source_info     counts-only summaries (last Takeout upload)

Migration 1 -> 2 is additive (new tables; OAuth-collected evidence rows are copied into account_record). Before it
runs, the file is copied once to user_model.v1.bak (0600) as the rollback point. Deleting the slot deletes all files.
"""

import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from .schemas import BuildInfo, Evidence, Interest, SourceStatus, UserModel

SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS evidence (evidence_id TEXT PRIMARY KEY, doc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS interest (interest_id TEXT PRIMARY KEY, position INTEGER NOT NULL, doc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS edit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, interest_id TEXT, action TEXT NOT NULL, fields TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS model_version (
    revision INTEGER PRIMARY KEY, at TEXT NOT NULL, action TEXT NOT NULL, doc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS watch_event (
    id INTEGER PRIMARY KEY AUTOINCREMENT, watched_at TEXT NOT NULL, product TEXT NOT NULL, video_id TEXT,
    title TEXT, channel_name TEXT, channel_url TEXT
);
CREATE TABLE IF NOT EXISTS account_record (evidence_id TEXT PRIMARY KEY, doc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS source_info (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

_MIGRATION_LOCK = threading.Lock()


def _private_file(path: Path) -> None:
    if not path.exists():
        fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
        os.close(fd)
    os.chmod(path, 0o600)


class UserModelStore:
    FILE = "user_model.db"
    BACKUP_V1 = "user_model.v1.bak"

    def __init__(self, directory: Path):
        self.dir = directory
        self.path = directory / self.FILE
        self._lock = threading.Lock()

    def _connect(self) -> sqlite3.Connection:
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)
        _private_file(self.path)
        con = sqlite3.connect(self.path)
        version = con.execute("PRAGMA user_version").fetchone()[0]
        if version < SCHEMA_VERSION:
            self._migrate(con, version)
        else:
            con.executescript(SCHEMA)
        return con

    def _migrate(self, con: sqlite3.Connection, version: int) -> None:
        """Idempotent and transactional: re-running it (or a crash half-way) leaves the same result."""
        with _MIGRATION_LOCK:
            has_tables = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone()
            backup = self.dir / self.BACKUP_V1
            if version < 2 and has_tables and not backup.exists():
                _private_file(backup)
                dst = sqlite3.connect(backup)
                with dst:
                    con.backup(dst)
                dst.close()
            con.executescript(SCHEMA)
            with con:
                if version < 2:
                    for evidence_id, doc in con.execute("SELECT evidence_id, doc FROM evidence").fetchall():
                        try:
                            via = json.loads(doc).get("collected_via")
                        except ValueError:
                            continue
                        if via == "oauth":
                            con.execute("INSERT OR IGNORE INTO account_record VALUES (?, ?)", (evidence_id, doc))
                    meta = dict(con.execute("SELECT key, value FROM meta").fetchall())
                    if "created_at" in meta:  # keep the model that exists now as its revision's version
                        revision = int(meta.get("revision", "0"))
                        con.execute("INSERT OR IGNORE INTO model_version VALUES (?, ?, ?, ?)",
                                    (revision, meta["updated_at"], "migrated", self._snapshot(con)))
                con.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    # ---- current model ----

    def exists(self) -> bool:
        if not self.path.is_file():
            return False
        with self._lock, self._connect() as con:
            return con.execute("SELECT 1 FROM meta WHERE key='created_at'").fetchone() is not None

    def save(self, model: UserModel, evidence: list[Evidence]) -> int:
        """Stores a new build as the next revision (the previous one stays in model_version). Evidence rows are
        upserted. The edit log is kept. Returns the revision."""
        with self._lock, self._connect() as con:
            row = con.execute("SELECT value FROM meta WHERE key='revision'").fetchone()
            revision = (int(row[0]) if row else 0) + 1
            con.execute("DELETE FROM meta")
            con.execute("DELETE FROM interest")
            meta = {
                "created_at": model.created_at.isoformat(), "updated_at": model.updated_at.isoformat(),
                "sources": json.dumps([s.model_dump(mode="json") for s in model.sources]),
                "build": model.build.model_dump_json(), "rejected": json.dumps(model.rejected, ensure_ascii=False),
                "revision": str(revision),
            }
            con.executemany("INSERT INTO meta VALUES (?, ?)", list(meta.items()))
            con.executemany("INSERT OR REPLACE INTO evidence VALUES (?, ?)", [(e.evidence_id, e.model_dump_json()) for e in evidence])
            con.executemany("INSERT INTO interest VALUES (?, ?, ?)",
                            [(i.interest_id, n, i.model_dump_json()) for n, i in enumerate(model.interests)])
            con.execute("INSERT OR REPLACE INTO model_version VALUES (?, ?, ?, ?)",
                        (revision, model.updated_at.isoformat(), "build", self._snapshot(con)))
        return revision

    @staticmethod
    def _load(con: sqlite3.Connection) -> UserModel | None:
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

    def _snapshot(self, con: sqlite3.Connection) -> str:
        model = self._load(con)
        return model.model_dump_json() if model is not None else "{}"

    def load(self) -> UserModel | None:
        if not self.path.is_file():
            return None
        with self._lock, self._connect() as con:
            return self._load(con)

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
        """Writes the edited interest list, one edit-log row and the new revision's snapshot in one transaction."""
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as con:
            con.execute("DELETE FROM interest")
            con.executemany("INSERT INTO interest VALUES (?, ?, ?)", [(i.interest_id, n, i.model_dump_json()) for n, i in enumerate(interests)])
            con.execute("INSERT OR REPLACE INTO meta VALUES ('updated_at', ?)", (now,))
            row = con.execute("SELECT value FROM meta WHERE key='revision'").fetchone()
            revision = (int(row[0]) if row else 0) + 1
            con.execute("INSERT OR REPLACE INTO meta VALUES ('revision', ?)", (str(revision),))
            con.execute("INSERT OR REPLACE INTO meta VALUES ('rejected', ?)", (json.dumps(rejected, ensure_ascii=False),))
            con.execute("INSERT INTO edit_log (at, interest_id, action, fields) VALUES (?, ?, ?, ?)",
                        (now, interest_id, action, json.dumps(fields, ensure_ascii=False, default=str)))
            con.execute("INSERT OR REPLACE INTO model_version VALUES (?, ?, ?, ?)", (revision, now, action, self._snapshot(con)))

    def edit_log(self, limit: int = 200) -> list[dict]:
        if not self.path.is_file():
            return []
        with self._lock, self._connect() as con:
            rows = con.execute("SELECT at, interest_id, action, fields FROM edit_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [{"at": a, "interest_id": i, "action": act, "fields": json.loads(f)} for a, i, act, f in rows]

    # ---- versions ----

    def versions(self, limit: int = 200) -> list[dict]:
        """Newest first: revision, time, what made it (build / patch / add / remove / migrated), engine, counts."""
        if not self.path.is_file():
            return []
        with self._lock, self._connect() as con:
            rows = con.execute("SELECT revision, at, action, doc FROM model_version ORDER BY revision DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for revision, at, action, doc in rows:
            d = json.loads(doc)
            interests = d.get("interests") or []
            out.append({"revision": revision, "at": at, "action": action, "engine": (d.get("build") or {}).get("engine"),
                        "model": (d.get("build") or {}).get("model"), "interest_count": len(interests),
                        "validated_count": sum(1 for i in interests if i.get("validation"))})
        return out

    def version(self, revision: int) -> UserModel | None:
        if not self.path.is_file():
            return None
        with self._lock, self._connect() as con:
            row = con.execute("SELECT doc FROM model_version WHERE revision=?", (revision,)).fetchone()
        return UserModel.model_validate_json(row[0]) if row and row[0] != "{}" else None

    # ---- inputs of the next build ----

    def replace_watch_events(self, events: list[dict], summary: dict) -> None:
        """A new Takeout upload replaces the previous one (same as the original profiler)."""
        with self._lock, self._connect() as con:
            con.execute("DELETE FROM watch_event")
            con.executemany(
                "INSERT INTO watch_event (watched_at, product, video_id, title, channel_name, channel_url) VALUES (?, ?, ?, ?, ?, ?)",
                [(e["watched_at"], e["product"], e.get("video_id"), e.get("title"), e.get("channel_name"), e.get("channel_url"))
                 for e in events])
            con.execute("INSERT OR REPLACE INTO source_info VALUES ('takeout', ?)", (json.dumps(summary, ensure_ascii=False),))

    def watch_events(self) -> list[dict]:
        if not self.path.is_file():
            return []
        with self._lock, self._connect() as con:
            rows = con.execute("SELECT watched_at, product, video_id, title, channel_name, channel_url FROM watch_event ORDER BY id").fetchall()
        keys = ("watched_at", "product", "video_id", "title", "channel_name", "channel_url")
        return [dict(zip(keys, r)) for r in rows]

    def watch_event_count(self) -> int:
        if not self.path.is_file():
            return 0
        with self._lock, self._connect() as con:
            return con.execute("SELECT COUNT(*) FROM watch_event").fetchone()[0]

    def delete_watch_events(self) -> None:
        """Deletes the stored watch history (the model and its evidence stay; a rebuild then needs a new upload)."""
        with self._lock, self._connect() as con:
            con.execute("DELETE FROM watch_event")
            con.execute("DELETE FROM source_info WHERE key='takeout'")

    def takeout_summary(self) -> dict | None:
        if not self.path.is_file():
            return None
        with self._lock, self._connect() as con:
            row = con.execute("SELECT value FROM source_info WHERE key='takeout'").fetchone()
        return json.loads(row[0]) if row else None

    def merge_account_records(self, records: list[Evidence]) -> int:
        """Merges records of an account sync (same id = same record). Returns how many are stored."""
        with self._lock, self._connect() as con:
            con.executemany("INSERT OR REPLACE INTO account_record VALUES (?, ?)", [(e.evidence_id, e.model_dump_json()) for e in records])
            return con.execute("SELECT COUNT(*) FROM account_record").fetchone()[0]

    def account_records(self) -> list[Evidence]:
        if not self.path.is_file():
            return []
        with self._lock, self._connect() as con:
            rows = con.execute("SELECT doc FROM account_record").fetchall()
        return [Evidence.model_validate_json(d) for (d,) in rows]

    def delete_account_records(self) -> None:
        with self._lock, self._connect() as con:
            con.execute("DELETE FROM account_record")

    def delete(self) -> None:
        for suffix in ("", "-journal", "-wal", "-shm"):
            Path(str(self.path) + suffix).unlink(missing_ok=True)
        (self.dir / self.BACKUP_V1).unlink(missing_ok=True)
