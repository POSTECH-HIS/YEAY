"""In-memory session storage with a session cap and idle expiry. Nothing is persisted."""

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

    def contains(self, session: Session) -> bool:
        return self._sessions.get(session.id) is session

    def delete(self, session_id: str) -> None:
        if self._sessions.pop(session_id, None) is None:
            raise SessionNotFound()
