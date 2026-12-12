"""SQLite persistence of conversation sessions (backend/data/topicflow.db, dir 0700, file 0600).

The server is the source of truth for sessions; this database makes it durable across browser reloads, reconnects
and backend restarts. Nothing here holds raw audio or speaker embeddings (those never leave memory).

Tables
  sessions        one row per session: lifecycle status, participants (bindings only), the recommendation state
                  (JSON), the change counter `version` (monotonic across restarts, so clients never see it go back)
  turns           committed transcript segments, upserted by (session_id, segment_id): a later speaker revision
                  updates the same row and bumps `revision`; never duplicated when an event is replayed
  recommendations every suggestion ever shown, with its evidence (provenance) and the User Model revisions the round
                  used, so a past suggestion can still be explained after the model changes; status shown | replaced
  session_events  lifecycle log (created, ended, archived, resumed, recording started/stopped, ...)
  devices         connected phones and operator logins: only a SHA-256 hash of the token is stored; role, the one
                  session a phone is bound to, when its access expires; revocable. Rows of an erased session are deleted
                  with it; expired / revoked rows older than DEVICE_RETENTION_DAYS are pruned (prune_devices)
  join_tokens     single-use QR join tokens / fallback codes (hashes only) for one session, short-lived
  app_state       key/value: the active session id
Writes happen before the change is announced to clients (persistence before acknowledgement).
"""

import hashlib
import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 2  # 2: device role / session / expiry, join_tokens (additive migration from 1)
SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY, trace_id TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    ended_at TEXT, version INTEGER NOT NULL, condition TEXT NOT NULL, participants TEXT NOT NULL, state TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS turns (
    session_id TEXT NOT NULL, seq INTEGER NOT NULL, segment_id TEXT NOT NULL, speaker TEXT NOT NULL, text TEXT NOT NULL,
    doc TEXT NOT NULL, revision INTEGER NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    PRIMARY KEY (session_id, seq)
);
CREATE UNIQUE INDEX IF NOT EXISTS turns_segment ON turns (session_id, segment_id);
CREATE TABLE IF NOT EXISTS recommendations (
    id TEXT PRIMARY KEY, session_id TEXT NOT NULL, created_at TEXT NOT NULL, based_on_turn_count INTEGER NOT NULL,
    topic TEXT NOT NULL, type TEXT NOT NULL, source TEXT NOT NULL, status TEXT NOT NULL, doc TEXT NOT NULL,
    model_versions TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS recommendations_session ON recommendations (session_id, created_at);
CREATE TABLE IF NOT EXISTS session_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, at TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT
);
CREATE TABLE IF NOT EXISTS devices (
    id TEXT PRIMARY KEY, token_hash TEXT NOT NULL UNIQUE, label TEXT NOT NULL, created_at TEXT NOT NULL,
    last_seen TEXT, revoked_at TEXT, role TEXT NOT NULL DEFAULT 'mobile', session_id TEXT, expires_at REAL
);
CREATE TABLE IF NOT EXISTS join_tokens (
    token_hash TEXT PRIMARY KEY, code_hash TEXT NOT NULL, session_id TEXT NOT NULL, created_at TEXT NOT NULL,
    expires_at REAL NOT NULL, used_at TEXT, device_id TEXT, revoked_at TEXT
);
CREATE INDEX IF NOT EXISTS join_tokens_code ON join_tokens (code_hash);
CREATE TABLE IF NOT EXISTS app_state (key TEXT PRIMARY KEY, value TEXT);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class SessionDB:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        memory = str(path) == ":memory:"
        if not memory:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(path.parent, 0o700)
            if not path.exists():
                os.close(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600))
            os.chmod(path, 0o600)
        self._con = sqlite3.connect(":memory:" if memory else path, check_same_thread=False, isolation_level=None)
        self._con.row_factory = sqlite3.Row
        self._con.execute("PRAGMA journal_mode=WAL")
        self._con.execute("PRAGMA synchronous=NORMAL")
        self._con.execute("PRAGMA foreign_keys=ON")
        self._con.executescript(SCHEMA)
        self._migrate()
        self._con.execute(f"PRAGMA user_version={SCHEMA_VERSION}")

    def _migrate(self) -> None:
        """Version 1 -> 2: devices get role / session_id / expires_at. Devices paired before roles existed become
        mobile devices bound to no session: they keep no access until the phone scans a QR code again (nothing is
        deleted)."""
        cols = {r["name"] for r in self._con.execute("PRAGMA table_info(devices)")}
        for name, ddl in (("role", "TEXT NOT NULL DEFAULT 'mobile'"), ("session_id", "TEXT"), ("expires_at", "REAL")):
            if name not in cols:
                self._con.execute(f"ALTER TABLE devices ADD COLUMN {name} {ddl}")

    def close(self) -> None:
        with self._lock:
            self._con.close()

    # ---------------------------------------------------------------- sessions

    def save_session(self, row: dict, turns: list[dict], recommendations: list[dict], shown_ids: list[str]) -> None:
        """One transaction: session row, upserted turns, new suggestions, replaced ones marked."""
        with self._lock:
            con = self._con
            con.execute("BEGIN")
            try:
                con.execute(
                    "INSERT INTO sessions (id, trace_id, status, created_at, updated_at, ended_at, version, condition, participants, state)"
                    " VALUES (:id, :trace_id, :status, :created_at, :updated_at, :ended_at, :version, :condition, :participants, :state)"
                    " ON CONFLICT(id) DO UPDATE SET status=excluded.status, updated_at=excluded.updated_at, ended_at=excluded.ended_at,"
                    " version=excluded.version, condition=excluded.condition, participants=excluded.participants, state=excluded.state",
                    row)
                for t in turns:
                    con.execute(
                        "INSERT INTO turns (session_id, seq, segment_id, speaker, text, doc, revision, created_at, updated_at)"
                        " VALUES (:session_id, :seq, :segment_id, :speaker, :text, :doc, :revision, :created_at, :updated_at)"
                        " ON CONFLICT(session_id, seq) DO UPDATE SET speaker=excluded.speaker, text=excluded.text, doc=excluded.doc,"
                        " revision=excluded.revision, updated_at=excluded.updated_at WHERE turns.doc != excluded.doc",
                        t)
                for r in recommendations:
                    con.execute(
                        "INSERT INTO recommendations (id, session_id, created_at, based_on_turn_count, topic, type, source, status, doc, model_versions)"
                        " VALUES (:id, :session_id, :created_at, :based_on_turn_count, :topic, :type, :source, 'shown', :doc, :model_versions)"
                        # a card's reason is written after it is shown (topics/rationale.py): update the stored document
                        " ON CONFLICT(id) DO UPDATE SET doc=excluded.doc WHERE recommendations.doc != excluded.doc",
                        r)
                marks = ",".join("?" * len(shown_ids))
                con.execute(f"UPDATE recommendations SET status='replaced' WHERE session_id=? AND status='shown'"
                            f"{f' AND id NOT IN ({marks})' if shown_ids else ''}", [row["id"], *shown_ids])
                con.execute("COMMIT")
            except BaseException:
                con.execute("ROLLBACK")
                raise

    def load_session(self, session_id: str) -> tuple[dict, list[dict]] | None:
        with self._lock:
            row = self._con.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
            if row is None:
                return None
            turns = self._con.execute("SELECT * FROM turns WHERE session_id=? ORDER BY seq", (session_id,)).fetchall()
            return dict(row), [dict(t) for t in turns]

    def list_sessions(self, limit: int = 50, include_archived: bool = False) -> list[dict]:
        where = "" if include_archived else "WHERE s.status != 'archived'"
        with self._lock:
            rows = self._con.execute(
                f"SELECT s.id, s.status, s.created_at, s.updated_at, s.ended_at, s.condition, s.participants,"
                f" (SELECT COUNT(*) FROM turns t WHERE t.session_id = s.id) AS turn_count,"
                f" (SELECT COUNT(*) FROM recommendations r WHERE r.session_id = s.id) AS recommendation_count,"
                f" json_extract(s.state, '$.current_topic') AS current_topic"
                f" FROM sessions s {where} ORDER BY s.created_at DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

    def recommendations(self, session_id: str) -> list[dict]:
        with self._lock:
            rows = self._con.execute("SELECT * FROM recommendations WHERE session_id=? ORDER BY created_at, rowid",
                                     (session_id,)).fetchall()
            return [dict(r) for r in rows]

    def recommendation(self, rec_id: str) -> dict | None:
        with self._lock:
            row = self._con.execute("SELECT * FROM recommendations WHERE id=?", (rec_id,)).fetchone()
            return dict(row) if row else None

    def delete_session(self, session_id: str) -> bool:
        """Erases a session and everything recorded for it (explicit user action)."""
        with self._lock:
            con = self._con
            con.execute("BEGIN")
            try:
                n = con.execute("DELETE FROM sessions WHERE id=?", (session_id,)).rowcount
                for table in ("turns", "recommendations", "session_events", "join_tokens"):
                    con.execute(f"DELETE FROM {table} WHERE session_id=?", (session_id,))
                # phones bound to the erased session lose their access and nothing of them is kept
                con.execute("DELETE FROM devices WHERE session_id=?", (session_id,))
                if self._get_state(con, "active_session") == session_id:
                    con.execute("DELETE FROM app_state WHERE key='active_session'")
                con.execute("COMMIT")
            except BaseException:
                con.execute("ROLLBACK")
                raise
            return n > 0

    def event(self, session_id: str, kind: str, detail: str | None = None) -> None:
        with self._lock:
            self._con.execute("INSERT INTO session_events (session_id, at, kind, detail) VALUES (?, ?, ?, ?)",
                              (session_id, now_iso(), kind, detail))

    def events(self, session_id: str) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._con.execute(
                "SELECT at, kind, detail FROM session_events WHERE session_id=? ORDER BY id", (session_id,)).fetchall()]

    # ---------------------------------------------------------------- app state

    @staticmethod
    def _get_state(con: sqlite3.Connection, key: str) -> str | None:
        row = con.execute("SELECT value FROM app_state WHERE key=?", (key,)).fetchone()
        return row["value"] if row else None

    def get_state(self, key: str) -> str | None:
        with self._lock:
            return self._get_state(self._con, key)

    def set_state(self, key: str, value: str | None) -> None:
        with self._lock:
            if value is None:
                self._con.execute("DELETE FROM app_state WHERE key=?", (key,))
            else:
                self._con.execute("INSERT INTO app_state (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                                  (key, value))

    # ---------------------------------------------------------------- devices

    def add_device(self, device_id: str, token: str, label: str, role: str = "mobile", session_id: str | None = None,
                   expires_at: float | None = None) -> None:
        with self._lock:
            self._con.execute("INSERT INTO devices (id, token_hash, label, created_at, role, session_id, expires_at)"
                              " VALUES (?, ?, ?, ?, ?, ?, ?)",
                              (device_id, token_hash(token), label, now_iso(), role, session_id, expires_at))

    def device_by_token(self, token: str) -> dict | None:
        with self._lock:
            row = self._con.execute("SELECT * FROM devices WHERE token_hash=? AND revoked_at IS NULL",
                                    (token_hash(token),)).fetchone()
            return dict(row) if row else None

    def device(self, device_id: str) -> dict | None:
        with self._lock:
            row = self._con.execute("SELECT id, label, created_at, last_seen, revoked_at, role, session_id, expires_at"
                                    " FROM devices WHERE id=?", (device_id,)).fetchone()
            return dict(row) if row else None

    def touch_device(self, device_id: str) -> None:
        with self._lock:
            self._con.execute("UPDATE devices SET last_seen=? WHERE id=?", (now_iso(), device_id))

    def devices(self, session_id: str | None = None) -> list[dict]:
        where, args = ("WHERE session_id=?", (session_id,)) if session_id else ("", ())
        with self._lock:
            return [dict(r) for r in self._con.execute(
                f"SELECT id, label, created_at, last_seen, revoked_at, role, session_id, expires_at FROM devices {where}"
                f" ORDER BY created_at DESC", args).fetchall()]

    def prune_devices(self, before: float) -> int:
        """Deletes device rows (phones and operator logins) that expired or were revoked before `before` (epoch seconds),
        and join tokens that expired before it. Returns the number of device rows deleted."""
        cutoff = datetime.fromtimestamp(before, timezone.utc).isoformat()
        with self._lock:
            n = self._con.execute("DELETE FROM devices WHERE (expires_at IS NOT NULL AND expires_at < ?)"
                                  " OR (revoked_at IS NOT NULL AND revoked_at < ?)", (before, cutoff)).rowcount
            self._con.execute("DELETE FROM join_tokens WHERE expires_at < ?", (before,))
            return n

    def revoke_device(self, device_id: str) -> bool:
        with self._lock:
            return self._con.execute("UPDATE devices SET revoked_at=? WHERE id=? AND revoked_at IS NULL",
                                     (now_iso(), device_id)).rowcount > 0

    # ---------------------------------------------------------------- join tokens (QR code / fallback code)

    def add_join_token(self, token: str, code: str, session_id: str, expires_at: float) -> None:
        """A new QR code for a session replaces that session's earlier unused ones (they stop working at once)."""
        with self._lock:
            con = self._con
            con.execute("BEGIN")
            try:
                con.execute("UPDATE join_tokens SET revoked_at=? WHERE session_id=? AND used_at IS NULL AND revoked_at IS NULL",
                            (now_iso(), session_id))
                con.execute("INSERT INTO join_tokens (token_hash, code_hash, session_id, created_at, expires_at)"
                            " VALUES (?, ?, ?, ?, ?)", (token_hash(token), token_hash("code:" + code), session_id, now_iso(), expires_at))
                con.execute("COMMIT")
            except BaseException:
                con.execute("ROLLBACK")
                raise

    def join_token(self, *, token: str | None = None, code: str | None = None) -> dict | None:
        with self._lock:
            if token is not None:
                row = self._con.execute("SELECT * FROM join_tokens WHERE token_hash=?", (token_hash(token),)).fetchone()
            else:  # a code is only looked up among live join tokens (codes repeat over time)
                row = self._con.execute("SELECT * FROM join_tokens WHERE code_hash=? AND used_at IS NULL AND revoked_at IS NULL"
                                        " ORDER BY created_at DESC LIMIT 1", (token_hash(f"code:{code}"),)).fetchone()
            return dict(row) if row else None

    def use_join_token(self, token_hash_value: str, device_id: str, device_token: str, label: str, session_id: str,
                       access_expires_at: float) -> bool:
        """Atomically: marks the join token used (only if still unused) and creates the session-bound mobile device.
        False when someone else used it first (no device is created)."""
        with self._lock:
            con = self._con
            con.execute("BEGIN IMMEDIATE")
            try:
                n = con.execute("UPDATE join_tokens SET used_at=?, device_id=? WHERE token_hash=? AND used_at IS NULL"
                                " AND revoked_at IS NULL", (now_iso(), device_id, token_hash_value)).rowcount
                if n == 1:
                    con.execute("INSERT INTO devices (id, token_hash, label, created_at, role, session_id, expires_at)"
                                " VALUES (?, ?, ?, ?, 'mobile', ?, ?)",
                                (device_id, token_hash(device_token), label, now_iso(), session_id, access_expires_at))
                con.execute("COMMIT")
            except BaseException:
                con.execute("ROLLBACK")
                raise
            return n == 1

    def revoke_join_tokens(self, session_id: str) -> None:
        with self._lock:
            self._con.execute("UPDATE join_tokens SET revoked_at=? WHERE session_id=? AND used_at IS NULL AND revoked_at IS NULL",
                              (now_iso(), session_id))


def dumps(x) -> str:
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"))
