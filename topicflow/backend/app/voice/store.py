"""SQLite persistence for Live Voice sessions: metadata, final transcripts, STT/VAD/diarization configuration,
performance summaries, speaker predictions, speaker revisions/corrections and processing errors. Raw audio,
partial transcripts and speaker embeddings are never stored.

Stdlib sqlite3 only; the schema is versioned with PRAGMA user_version. The file is private (dir 0700, file
0600) and lives under backend/data/ (git-ignored). Calls are synchronous and short; callers run them with
asyncio.to_thread.
"""

import json
import os
import sqlite3
import threading
from pathlib import Path

from .protocol import UtteranceEvent

SCHEMA_VERSION = 2
SCHEMA = """
CREATE TABLE IF NOT EXISTS voice_sessions (
    id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    end_reason TEXT,
    protocol INTEGER NOT NULL,
    language TEXT,
    stt_config TEXT,
    vad_config TEXT,
    client_info TEXT,
    metrics TEXT
);
CREATE TABLE IF NOT EXISTS voice_utterances (
    session_id TEXT NOT NULL REFERENCES voice_sessions(id),
    utterance_id TEXT NOT NULL,
    text TEXT NOT NULL,
    language TEXT,
    language_probability REAL,
    source TEXT NOT NULL,
    audio_start_ms INTEGER,
    audio_end_ms INTEGER,
    end_reason TEXT,
    created_at TEXT NOT NULL,
    stt_ms INTEGER,
    queue_ms INTEGER,
    latency_ms INTEGER,
    model TEXT,
    PRIMARY KEY (session_id, utterance_id)
);
CREATE TABLE IF NOT EXISTS voice_errors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT,
    at TEXT NOT NULL,
    code TEXT NOT NULL,
    detail TEXT
);
"""


# v2: speaker diarization. The model's prediction at commit time (speaker_*), the latest model value after
# speaker.revised events (speaker_current*), and a researcher's manual correction (corrected_*) are separate
# columns, so diarization accuracy can be evaluated against corrections later. Every change is also a row in
# voice_speaker_revisions.
MIGRATION_V2 = """
ALTER TABLE voice_sessions ADD COLUMN diar_config TEXT;
ALTER TABLE voice_utterances ADD COLUMN speaker_id TEXT;
ALTER TABLE voice_utterances ADD COLUMN speaker_status TEXT;
ALTER TABLE voice_utterances ADD COLUMN speaker_confidence REAL;
ALTER TABLE voice_utterances ADD COLUMN speaker_reason TEXT;
ALTER TABLE voice_utterances ADD COLUMN overlap_ms INTEGER;
ALTER TABLE voice_utterances ADD COLUMN speaker_segments TEXT;
ALTER TABLE voice_utterances ADD COLUMN diar_wait_ms INTEGER;
ALTER TABLE voice_utterances ADD COLUMN speaker_current TEXT;
ALTER TABLE voice_utterances ADD COLUMN speaker_current_status TEXT;
ALTER TABLE voice_utterances ADD COLUMN corrected_speaker TEXT;
ALTER TABLE voice_utterances ADD COLUMN corrected_at TEXT;
CREATE TABLE IF NOT EXISTS voice_speaker_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    utterance_id TEXT NOT NULL,
    at TEXT NOT NULL,
    kind TEXT NOT NULL,
    from_speaker TEXT,
    from_status TEXT,
    to_speaker TEXT,
    to_status TEXT,
    reason TEXT,
    label_latency_ms INTEGER
);
"""


class UtteranceNotFound(Exception):
    pass


class VoiceStore:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(path.parent, 0o700)
        if not path.exists():
            os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
        os.chmod(path, 0o600)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._migrate()

    def _migrate(self) -> None:
        with self._lock:
            version = self._db.execute("PRAGMA user_version").fetchone()[0]
            if version < 1:
                self._db.executescript(SCHEMA)
                self._db.execute("PRAGMA user_version = 1")
            if version < 2:
                self._db.executescript("BEGIN;" + MIGRATION_V2 + "PRAGMA user_version = 2; COMMIT;")

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def start_session(self, session_id: str, started_at: str, protocol: int, language: str, stt_config: dict, vad_config: dict, client_info: dict, diar_config: dict | None = None) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO voice_sessions (id, started_at, protocol, language, stt_config, vad_config, client_info, diar_config) VALUES (?,?,?,?,?,?,?,?)",
                (session_id, started_at, protocol, language, json.dumps(stt_config), json.dumps(vad_config), json.dumps(client_info),
                 None if diar_config is None else json.dumps(diar_config)),
            )

    def end_session(self, session_id: str, ended_at: str, reason: str, metrics: dict) -> None:
        with self._lock:
            self._db.execute(
                "UPDATE voice_sessions SET ended_at=?, end_reason=?, metrics=? WHERE id=? AND ended_at IS NULL",
                (ended_at, reason, json.dumps(metrics), session_id),
            )

    def add_utterance(
        self, event: UtteranceEvent, *, language_probability: float | None, end_reason: str, stt_ms: int | None, queue_ms: int | None,
        latency_ms: int | None, model: str | None, speaker: dict | None = None,
    ) -> bool:
        """Returns False if this utterance was already stored (commit exactly once). `speaker`: Attribution.fields()
        plus diar_wait_ms, when diarization is on."""
        sp = speaker or {}
        segments = sp.get("speaker_segments")
        with self._lock:
            cur = self._db.execute(
                "INSERT OR IGNORE INTO voice_utterances (session_id, utterance_id, text, language, language_probability, source,"
                " audio_start_ms, audio_end_ms, end_reason, created_at, stt_ms, queue_ms, latency_ms, model,"
                " speaker_id, speaker_status, speaker_confidence, speaker_reason, overlap_ms, speaker_segments, diar_wait_ms,"
                " speaker_current, speaker_current_status)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    event.session_id, event.utterance_id, event.text, event.language, language_probability, event.source,
                    event.audio_start_ms, event.audio_end_ms, end_reason, event.event_time.isoformat(), stt_ms, queue_ms, latency_ms, model,
                    sp.get("speaker_id"), sp.get("speaker_status"), sp.get("speaker_confidence"), sp.get("speaker_reason"), sp.get("overlap_ms"),
                    None if segments is None else json.dumps(segments), sp.get("diar_wait_ms"), sp.get("speaker_id"), sp.get("speaker_status"),
                ),
            )
            return cur.rowcount == 1

    def revise_speaker(self, session_id: str, utterance_id: str, at: str, speaker: str, status: str, reason: str | None, label_latency_ms: int | None) -> None:
        """Model revision (speaker.revised): updates the current model value; the commit-time prediction is kept."""
        with self._lock:
            row = self._db.execute(
                "SELECT speaker_current, speaker_current_status FROM voice_utterances WHERE session_id=? AND utterance_id=?", (session_id, utterance_id)
            ).fetchone()
            if row is None:
                return
            self._db.execute(
                "UPDATE voice_utterances SET speaker_current=?, speaker_current_status=? WHERE session_id=? AND utterance_id=?",
                (speaker, status, session_id, utterance_id),
            )
            self._db.execute(
                "INSERT INTO voice_speaker_revisions (session_id, utterance_id, at, kind, from_speaker, from_status, to_speaker, to_status, reason, label_latency_ms)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (session_id, utterance_id, at, "model", row[0], row[1], speaker, status, reason, label_latency_ms),
            )

    def correct_speaker(self, session_id: str, utterance_id: str, at: str, speaker: str | None) -> dict:
        """Manual correction by a researcher (speaker None = remove the correction). Model columns are untouched."""
        with self._lock:
            row = self._db.execute(
                "SELECT corrected_speaker FROM voice_utterances WHERE session_id=? AND utterance_id=?", (session_id, utterance_id)
            ).fetchone()
            if row is None:
                raise UtteranceNotFound()
            self._db.execute(
                "UPDATE voice_utterances SET corrected_speaker=?, corrected_at=? WHERE session_id=? AND utterance_id=?",
                (speaker, at if speaker is not None else None, session_id, utterance_id),
            )
            self._db.execute(
                "INSERT INTO voice_speaker_revisions (session_id, utterance_id, at, kind, from_speaker, to_speaker, reason) VALUES (?,?,?,?,?,?,?)",
                (session_id, utterance_id, at, "manual", row[0], speaker, "researcher_correction"),
            )
        return self.utterance(session_id, utterance_id)

    def utterance(self, session_id: str, utterance_id: str) -> dict:
        with self._lock:
            cur = self._db.execute("SELECT * FROM voice_utterances WHERE session_id=? AND utterance_id=?", (session_id, utterance_id))
            row = cur.fetchone()
            if row is None:
                raise UtteranceNotFound()
            return dict(zip([c[0] for c in cur.description], row))

    def revisions(self, session_id: str) -> list[dict]:
        with self._lock:
            cur = self._db.execute("SELECT * FROM voice_speaker_revisions WHERE session_id=? ORDER BY id", (session_id,))
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]

    def add_error(self, session_id: str | None, at: str, code: str, detail: str | None = None) -> None:
        with self._lock:
            self._db.execute("INSERT INTO voice_errors (session_id, at, code, detail) VALUES (?,?,?,?)", (session_id, at, code, detail))

    def utterances(self, session_id: str) -> list[dict]:
        with self._lock:
            cur = self._db.execute("SELECT * FROM voice_utterances WHERE session_id=? ORDER BY audio_start_ms", (session_id,))
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]

    def session(self, session_id: str) -> dict | None:
        with self._lock:
            cur = self._db.execute("SELECT * FROM voice_sessions WHERE id=?", (session_id,))
            row = cur.fetchone()
            return dict(zip([c[0] for c in cur.description], row)) if row else None
