"""Session storage: an in-memory cache in front of the SQLite session database (chat/db.py).

Every visible change (`Session.touch`) is written to the database before streams are woken, so a reload, a reconnect
or a backend restart restores exactly what clients last saw. Sessions are never created implicitly: only
`create()` makes one (an explicit "new session"). Lifecycle: active -> ended -> archived; `erase()` deletes on request.
"""

import asyncio
import json
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .db import SessionDB, dumps
from .participants import binding_spec, default_participants
from .schemas import Condition, RecommendationInfo, Suggestion, Turn


class SessionNotFound(Exception):
    pass


class SessionEnded(Exception):
    """The session has ended: it can be viewed (history) but not changed."""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Session:
    id: str
    # Random id for logs/metrics so the session_id never appears in logs.
    trace_id: str
    created_at: datetime
    updated_at: datetime
    last_active: float
    turns: list[Turn] = field(default_factory=list)
    current_topic: str | None = None
    suggestions: list[Suggestion] = field(default_factory=list)
    recommendation: RecommendationInfo | None = None
    # Lightweight long-term memory: interests the model found earlier in the conversation
    interest_memory: list[str] = field(default_factory=list)
    # Every topic suggested so far, used to reduce repeated suggestions
    suggested_history: list[str] = field(default_factory=list)
    condition: Condition = "context_youtube"  # personalization on (the operator can switch it off)
    context: object | None = None  # topics.context.ConversationContext of the last round
    last_round_turns: int = 0  # turn count of the last recommendation round (trigger policy)
    last_link_signature: tuple[str, ...] | None = None
    traces: list[dict] = field(default_factory=list)  # last rounds, memory only, bounded
    # Participants A/B, each bound to a data source (chat/participants.py); set by ConversationService.create_session
    participants: dict | None = None
    status: str = "active"  # active | ended | archived (stored); live states are derived (chat/routes.py)
    ended_at: datetime | None = None
    # Change counter for the event stream: every visible change bumps it and wakes the waiting streams.
    version: int = 0
    round_running: bool = False  # a background recommendation runner is active (ConversationService.background_round)
    # How the phone shows suggestions, chosen with the session (2026-12-14, midterm feedback): cards | keywords | notify
    display: str = "cards"
    # The latest round's stages for the demo screen (ConversationService.progress): memory only, never persisted
    progress: dict | None = None
    _changed: asyncio.Event | None = field(default=None, repr=False)
    _persist: Callable[["Session"], None] | None = field(default=None, repr=False)

    def touch(self) -> None:
        self.version += 1
        if self._persist is not None:
            self._persist(self)  # durable before any client is told (persistence before acknowledgement)
        if self._changed is not None:
            self._changed.set()
        self._changed = asyncio.Event()

    async def wait_change(self, since: int, timeout: float) -> bool:
        """True when version > since (now or within timeout)."""
        if self.version > since:
            return True
        if self._changed is None:
            self._changed = asyncio.Event()
        try:
            await asyncio.wait_for(self._changed.wait(), timeout)
        except asyncio.TimeoutError:
            pass
        return self.version > since


class SessionStore:
    """`max_sessions` / `ttl_s` bound the in-memory cache only: an evicted session is loaded again from the database.
    `db=None` uses a private in-memory SQLite database (tests); the app passes the file database."""

    def __init__(self, max_sessions: int, ttl_s: int, clock: Callable[[], float] = time.monotonic, db: SessionDB | None = None,
                 restore_participants: Callable[[dict], dict] | None = None):
        self._sessions: dict[str, Session] = {}
        self._max_sessions = max(1, max_sessions)
        self._ttl_s = ttl_s
        self._clock = clock
        self.db = db or SessionDB(Path(":memory:"))
        # rebuilds Participant objects (with their data sources) from stored bindings; set by the app
        self.restore_participants = restore_participants or (lambda spec: default_participants())

    def __len__(self) -> int:
        return len(self._sessions)

    # ---- cache ----

    def _evict(self) -> None:
        active = self.active_id()
        cutoff = self._clock() - self._ttl_s
        for sid in [sid for sid, s in self._sessions.items() if s.last_active < cutoff and sid != active and not s.round_running]:
            del self._sessions[sid]
        while len(self._sessions) > self._max_sessions:
            idle = sorted((s for s in self._sessions.values() if s.id != active and not s.round_running), key=lambda s: s.last_active)
            if not idle:
                break
            del self._sessions[idle[0].id]

    def _cache(self, session: Session) -> Session:
        session._persist = self._save
        self._sessions[session.id] = session
        self._evict()
        return session

    # ---- lifecycle ----

    def create(self) -> Session:
        now = utcnow()
        session = Session(id=secrets.token_urlsafe(16), trace_id=secrets.token_hex(6), created_at=now, updated_at=now,
                          last_active=self._clock(), participants=default_participants())
        self._cache(session)
        self._save(session)
        self.db.event(session.id, "created")
        return session

    def get(self, session_id: str) -> Session:
        session = self._sessions.get(session_id)
        if session is None:
            session = self._load(session_id)
            if session is None:
                raise SessionNotFound()
            self._cache(session)
        session.last_active = self._clock()
        return session

    def keep_alive(self, session: Session) -> None:
        session.last_active = self._clock()

    def has(self, session_id: str) -> bool:
        return session_id in self._sessions or self.db.load_session(session_id) is not None

    def contains(self, session: Session) -> bool:
        """The session is still this object and still open (an LLM round may finish after an end or erase)."""
        return self._sessions.get(session.id) is session and session.status == "active"

    def end(self, session_id: str, reason: str = "ended") -> Session:
        session = self.get(session_id)
        if session.status == "active":
            session.status, session.ended_at = "ended", utcnow()
            if self.active_id() == session_id:
                self.set_active(None)
            self.db.event(session_id, "ended", reason)
            session.touch()
        return session

    def archive(self, session_id: str) -> Session:
        session = self.end(session_id, "archived")
        session.status = "archived"
        self.db.event(session_id, "archived")
        session.touch()
        return session

    def erase(self, session_id: str) -> None:
        """Deletes the session and its transcript / recommendations (explicit user action)."""
        session = self._sessions.pop(session_id, None)
        if not self.db.delete_session(session_id) and session is None:
            raise SessionNotFound()
        if session is not None:
            session.status = "erased"
            session._persist = None
            session.touch()  # wakes event streams so they notice the session is gone

    # ---- active session (shared by every device) ----

    def active_id(self) -> str | None:
        return self.db.get_state("active_session")

    def set_active(self, session_id: str | None) -> None:
        self.db.set_state("active_session", session_id)

    # ---- history ----

    def history(self, limit: int = 50, include_archived: bool = False) -> list[dict]:
        return self.db.list_sessions(limit, include_archived)

    def recommendations(self, session_id: str) -> list[dict]:
        return self.db.recommendations(session_id)

    def events(self, session_id: str) -> list[dict]:
        return self.db.events(session_id)

    # ---- persistence ----

    def _save(self, session: Session) -> None:
        ctx = session.context
        rec = session.recommendation
        state = {
            "current_topic": session.current_topic,
            "suggestions": [s.model_dump(mode="json") for s in session.suggestions],
            "recommendation": rec.model_dump(mode="json") if rec else None,
            "interest_memory": session.interest_memory, "suggested_history": session.suggested_history,
            "context": ctx.model_dump(mode="json") if ctx is not None else None,  # type: ignore[attr-defined]
            "last_round_turns": session.last_round_turns,
            "display": session.display,
            "last_link_signature": list(session.last_link_signature) if session.last_link_signature is not None else None,
        }
        now = utcnow().isoformat()
        session.updated_at = utcnow()
        row = {"id": session.id, "trace_id": session.trace_id, "status": session.status, "created_at": session.created_at.isoformat(),
               "updated_at": now, "ended_at": session.ended_at.isoformat() if session.ended_at else None,
               "version": session.version, "condition": session.condition,
               "participants": dumps(binding_spec(session.participants or {})), "state": dumps(state)}
        turns = [{"session_id": session.id, "seq": n, "segment_id": t.utterance_id or f"text-{n}", "speaker": t.speaker,
                  "text": t.text, "doc": t.model_dump_json(), "revision": t.revisions, "created_at": t.timestamp.isoformat(),
                  "updated_at": now} for n, t in enumerate(session.turns)]
        versions = dumps(rec.model_versions if rec and rec.model_versions else {})
        recs = [{"id": s.id, "session_id": session.id, "created_at": (rec.generated_at.isoformat() if rec and rec.generated_at else now),
                 "based_on_turn_count": rec.based_on_turn_count if rec else len(session.turns), "topic": s.topic, "type": s.type,
                 "source": s.source, "doc": s.model_dump_json(), "model_versions": versions} for s in session.suggestions if s.id]
        self.db.save_session(row, turns, recs, [s.id for s in session.suggestions if s.id])

    def _load(self, session_id: str) -> Session | None:
        from ..topics.context import ConversationContext  # local: topics imports chat

        found = self.db.load_session(session_id)
        if found is None:
            return None
        row, turn_rows = found
        state = json.loads(row["state"])
        session = Session(
            id=row["id"], trace_id=row["trace_id"], created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]), last_active=self._clock(),
            turns=[Turn.model_validate_json(t["doc"]) for t in turn_rows],
            current_topic=state.get("current_topic"),
            suggestions=[Suggestion.model_validate(x) for x in state.get("suggestions", [])],
            recommendation=RecommendationInfo.model_validate(state["recommendation"]) if state.get("recommendation") else None,
            interest_memory=state.get("interest_memory", []), suggested_history=state.get("suggested_history", []),
            condition=row["condition"],
            context=ConversationContext.model_validate(state["context"]) if state.get("context") else None,
            last_round_turns=state.get("last_round_turns", 0),
            display=state.get("display", "cards"),
            last_link_signature=tuple(state["last_link_signature"]) if state.get("last_link_signature") is not None else None,
            participants=self.restore_participants(json.loads(row["participants"])),
            status=row["status"], ended_at=datetime.fromisoformat(row["ended_at"]) if row["ended_at"] else None,
            version=row["version"],
        )
        return session
