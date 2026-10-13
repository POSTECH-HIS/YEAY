"""Utterance handling. Input-source agnostic: typed text today, ASR results later.

Any input path (HTTP text form, future WebSocket/Qwen3-ASR) should call `add_turn`;
topic recommendation is delegated to a separate recommender object.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from .config import Settings
from .personalization import InterestHint, select_relevant_interests
from .profile_schemas import Profile
from .schemas import RecommendationInfo, RecommendationMode, Speaker, Suggestion, Turn, TurnSource
from .session_store import Session, SessionStore, utcnow

# C0/C1 control characters except tab/newline (which are folded to spaces below)
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f​-‏ -‮⁠-⁯﻿]")
_WHITESPACE = re.compile(r"\s+")


class InvalidTurn(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class TurnLimitReached(Exception):
    pass


@dataclass(frozen=True)
class RecommendationContext:
    """Snapshot of what the recommender may see. Never contains the session_id."""

    trace_id: str
    turns: list[Turn]
    interest_memory: list[str]
    suggested_history: list[str]
    mode: RecommendationMode = "conversation"
    profile_speaker: Speaker = "A"
    # Personalized mode only: the few profile interests related to the current conversation
    interest_hints: list[InterestHint] = field(default_factory=list)
    personalization: str | None = None  # "used" | "no_profile" | "no_relevant_interest"


@dataclass
class RecommendationOutcome:
    status: str  # "ok" | "skipped" | "error"
    current_topic: str | None = None
    interests: list[str] = field(default_factory=list)
    suggestions: list[Suggestion] = field(default_factory=list)
    error_type: str | None = None
    message: str | None = None
    request_id: str | None = None
    model: str | None = None
    latency_ms: int | None = None
    context_turn_count: int | None = None
    mode: RecommendationMode = "conversation"
    personalization: str | None = None
    used_interests: list[str] = field(default_factory=list)


ProfileProvider = Callable[[], Profile | None]


class Recommender(Protocol):
    async def recommend(self, ctx: RecommendationContext) -> RecommendationOutcome: ...


def normalize_text(text: str) -> str:
    text = _CONTROL_CHARS.sub("", text)
    return _WHITESPACE.sub(" ", text).strip()


class ConversationService:
    def __init__(
        self,
        store: SessionStore,
        settings: Settings,
        recommender: Recommender | None = None,
        profile_provider: ProfileProvider | None = None,
    ):
        self.store = store
        self.settings = settings
        self.recommender = recommender
        self.profile_provider = profile_provider

    def create_session(self) -> Session:
        return self.store.create()

    def get_session(self, session_id: str) -> Session:
        return self.store.get(session_id)

    def delete_session(self, session_id: str) -> None:
        self.store.delete(session_id)

    def reset_session(self, session_id: str) -> Session:
        session = self.store.get(session_id)
        session.clear_conversation()
        session.updated_at = utcnow()
        return session

    async def add_turn(self, session_id: str, speaker: Speaker, text: str, source: TurnSource = "text") -> Session:
        session = self.store.get(session_id)
        clean = normalize_text(text)
        if not clean:
            raise InvalidTurn("empty_text")
        if len(clean) > self.settings.max_turn_chars:
            raise InvalidTurn("text_too_long")
        if len(session.turns) >= self.settings.max_turns_per_session:
            raise TurnLimitReached()

        session.turns.append(Turn(speaker=speaker, text=clean, timestamp=utcnow(), source=source))
        session.updated_at = utcnow()
        await self._refresh_recommendations(session)
        return session

    async def set_mode(self, session_id: str, mode: RecommendationMode, profile_speaker: Speaker) -> Session:
        """Switches the recommendation mode and re-runs it for the current conversation."""
        session = self.store.get(session_id)
        session.mode = mode
        session.profile_speaker = profile_speaker
        if session.turns:
            await self._refresh_recommendations(session)
        return session

    async def compare(self, session_id: str) -> dict[str, RecommendationOutcome]:
        """Runs both modes on the same conversation without changing the session."""
        session = self.store.get(session_id)
        if self.recommender is None:
            return {}
        return {
            mode: await self.recommender.recommend(self._context(session, mode))
            for mode in ("conversation", "personalized")
        }

    def _context(self, session: Session, mode: RecommendationMode) -> RecommendationContext:
        hints: list[InterestHint] = []
        personalization = None
        if mode == "personalized":
            profile = self.profile_provider() if self.profile_provider else None
            hints = select_relevant_interests(profile, session.turns)
            personalization = "no_profile" if profile is None else "used" if hints else "no_relevant_interest"
        return RecommendationContext(
            trace_id=session.trace_id,
            turns=list(session.turns),
            interest_memory=list(session.interest_memory),
            suggested_history=list(session.suggested_history),
            mode=mode,
            profile_speaker=session.profile_speaker,
            interest_hints=hints,
            personalization=personalization,
        )

    async def _refresh_recommendations(self, session: Session) -> None:
        if self.recommender is None:
            return
        turn_count = len(session.turns)
        mode = session.mode
        outcome = await self.recommender.recommend(self._context(session, mode))

        # The session may have been deleted/reset, or received newer turns, while the LLM ran.
        if not self.store.contains(session) or len(session.turns) != turn_count or session.mode != mode:
            return
        self._apply(session, outcome, turn_count)

    @staticmethod
    def _apply(session: Session, outcome: RecommendationOutcome, turn_count: int) -> None:
        session.recommendation = outcome_info(outcome, turn_count)
        if outcome.status == "error":
            return  # keep the previous topic/suggestions on failure
        if outcome.current_topic:
            session.current_topic = outcome.current_topic
        # Interest memory: most recently mentioned last, deduplicated, bounded
        for interest in outcome.interests:
            if interest in session.interest_memory:
                session.interest_memory.remove(interest)
            session.interest_memory.append(interest)
        del session.interest_memory[:-12]
        session.suggestions = outcome.suggestions
        session.suggested_history.extend(s.topic for s in outcome.suggestions)
        del session.suggested_history[:-30]


def outcome_info(outcome: RecommendationOutcome, turn_count: int) -> RecommendationInfo:
    return RecommendationInfo(
        status=outcome.status,
        based_on_turn_count=turn_count,
        error_type=outcome.error_type,
        message=outcome.message,
        request_id=outcome.request_id,
        model=outcome.model,
        latency_ms=outcome.latency_ms,
        context_turn_count=outcome.context_turn_count,
        mode=outcome.mode,
        personalization=outcome.personalization,
        used_interests=outcome.used_interests,
    )
