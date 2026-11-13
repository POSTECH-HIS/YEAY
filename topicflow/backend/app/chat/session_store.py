"""In-memory session storage with a session cap and idle expiry. Nothing is persisted."""

import asyncio
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .schemas import Condition, RecommendationInfo, RecommendationMode, SearchState, Speaker, Suggestion, Turn


class SessionNotFound(Exception):
    pass


class SessionLimitReached(Exception):
    pass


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
    mode: RecommendationMode = "conversation"
    profile_speaker: Speaker = "A"  # which speaker the YouTube profile belongs to
    search: SearchState | None = None
    search_history: list[str] = field(default_factory=list)  # queries already planned/executed
    condition: Condition = "context_only"
    context: object | None = None  # topics.context.ConversationContext of the last round
    last_round_turns: int = 0  # turn count of the last recommendation round (trigger policy)
    last_link_signature: tuple[str, ...] | None = None
    traces: list[dict] = field(default_factory=list)  # last rounds, memory only, bounded
    feedback: list[dict] = field(default_factory=list)  # suggestion feedback, memory only, bounded
    # Scenario replay: a per-session User Model source (synthetic sample or a chosen profile) instead of the app's
    # active profile. None = the app's User Model service (normal chat and Live Voice).
    model_source: object | None = None
    # Shared (multi-device) session: participants A/B each bound to a data source (chat/participants.py). None = the
    # older single-profile behaviour (profile_speaker + the app's active profile).
    participants: dict | None = None
    join_code: str | None = None
    # Change counter for the event stream: every visible change bumps it and wakes the waiting streams.
    version: int = 0
    round_running: bool = False  # a background recommendation runner is active (ConversationService.background_round)
    _changed: asyncio.Event | None = field(default=None, repr=False)

    def touch(self) -> None:
        self.version += 1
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

    def clear_conversation(self) -> None:
        self.turns.clear()
        self.current_topic = None
        self.suggestions = []
        self.recommendation = None
        self.interest_memory.clear()
        self.suggested_history.clear()
        self.search = None
        self.search_history.clear()
        self.context = None
        self.last_round_turns = 0
        self.last_link_signature = None
        self.traces.clear()
        self.feedback.clear()
        self.touch()


class SessionStore:
    def __init__(self, max_sessions: int, ttl_s: int, clock: Callable[[], float] = time.monotonic):
        self._sessions: dict[str, Session] = {}
        self._max_sessions = max_sessions
        self._ttl_s = ttl_s
        self._clock = clock

    def __len__(self) -> int:
        return len(self._sessions)

    def purge_expired(self) -> int:
        cutoff = self._clock() - self._ttl_s
        expired = [sid for sid, s in self._sessions.items() if s.last_active < cutoff]
        for sid in expired:
            del self._sessions[sid]
        return len(expired)

    def create(self) -> Session:
        self.purge_expired()
        if len(self._sessions) >= self._max_sessions:
            raise SessionLimitReached()
        now = utcnow()
        session = Session(
            id=secrets.token_urlsafe(16),
            trace_id=secrets.token_hex(6),
            created_at=now,
            updated_at=now,
            last_active=self._clock(),
        )
        self._sessions[session.id] = session
        return session

    def get(self, session_id: str) -> Session:
        self.purge_expired()
        session = self._sessions.get(session_id)
        if session is None:
            raise SessionNotFound()
        session.last_active = self._clock()
        return session

    def keep_alive(self, session: Session) -> None:
        session.last_active = self._clock()

    def has(self, session_id: str) -> bool:
        """Whether the session still exists (does not count as activity)."""
        self.purge_expired()
        return session_id in self._sessions

    def contains(self, session: Session) -> bool:
        return self._sessions.get(session.id) is session

    def delete(self, session_id: str) -> None:
        session = self._sessions.pop(session_id, None)
        if session is None:
            raise SessionNotFound()
        session.touch()  # wakes event streams so they notice the session is gone

    def join_code(self, session: Session) -> str:
        """6-digit code for a second device to join (valid while the session exists; localhost-only server)."""
        if session.join_code is None:
            used = {s.join_code for s in self._sessions.values()}
            code = f"{secrets.randbelow(1_000_000):06d}"
            while code in used:
                code = f"{secrets.randbelow(1_000_000):06d}"
            session.join_code = code
        return session.join_code

    def by_code(self, code: str) -> Session:
        self.purge_expired()
        for s in self._sessions.values():
            if s.join_code is not None and secrets.compare_digest(s.join_code, code):
                s.last_active = self._clock()
                return s
        raise SessionNotFound()
