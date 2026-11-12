"""Utterance handling. Input-source agnostic: typed text today, ASR results later.

Any input path (HTTP text form, future WebSocket/Qwen3-ASR) should call `add_turn`;
topic recommendation is delegated to a separate recommender object.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from .config import Settings
from .schemas import (
    CONDITION_TO_MODE,
    MODE_TO_CONDITION,
    Condition,
    RecommendationInfo,
    RecommendationMode,
    SearchState,
    Speaker,
    Suggestion,
    Turn,
    TurnSource,
    Video,
)
from .session_store import Session, SessionStore, utcnow
from .topics import retrieval, trigger
from .topics.context import ConversationContext
from .usermodel.schemas import Evidence, UserModel
from .youtube_search import MESSAGES as SEARCH_MESSAGES
from .youtube_search import YouTubeSearchService, is_similar

# C0/C1 control characters except tab/newline (which are folded to spaces below)
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f​-‏ -‮⁠-⁯﻿]")
_WHITESPACE = re.compile(r"\s+")


class InvalidTurn(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class TurnLimitReached(Exception):
    pass


class NoPlannedSearch(Exception):
    pass


class SuggestionNotFound(Exception):
    pass


MAX_TRACES = 20
MAX_FEEDBACK = 200


@dataclass(frozen=True)
class RecommendationContext:
    """Snapshot of what the recommender may see. Never contains the session_id."""

    trace_id: str
    turns: list[Turn]
    interest_memory: list[str]
    suggested_history: list[str]
    condition: Condition = "context_only"
    profile_speaker: Speaker = "A"
    # User Model inputs (personalized conditions only): the model, the interests retrieval connected to the
    # conversation (offered to the LLM), every link considered (debug), and the evidence of offered interests
    # (used only to stop titles / channel names from leaking into topics).
    user_model: UserModel | None = None
    links: list = field(default_factory=list)
    considered_links: list = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    personalization: str | None = None  # used | no_profile | no_relevant_interest | insufficient_data | not_applicable
    previous_context: ConversationContext | None = None
    trigger: str | None = None
    search_enabled: bool = False  # ask the model whether a YouTube search would help
    search_history: list[str] = field(default_factory=list)
    search_results: list[Video] = field(default_factory=list)  # real API results to ground topics on

    @property
    def mode(self) -> RecommendationMode:
        return CONDITION_TO_MODE[self.condition]  # type: ignore[return-value]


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
    condition: Condition = "context_only"
    personalization: str | None = None
    used_interests: list[str] = field(default_factory=list)
    search_query: str | None = None  # set when the model decided a search would help
    trigger: str | None = None
    analysis: object | None = None
    context: ConversationContext | None = None
    trace: dict | None = None


class UserModelSource(Protocol):
    """What the conversation service needs from the User Model service (app.usermodel.service)."""

    def model(self, slot: str | None = None) -> UserModel | None: ...
    def evidence_by_ids(self, ids: list[str]) -> list[Evidence]: ...
    def active_name(self) -> str | None: ...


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
        usermodel: UserModelSource | None = None,
        search: YouTubeSearchService | None = None,
    ):
        self.store = store
        self.settings = settings
        self.recommender = recommender
        self.usermodel = usermodel
        self.search = search

    @property
    def search_enabled(self) -> bool:
        return self.search is not None and self.search.enabled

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
        """Older clients: conversation -> context_only, personalized -> context_youtube."""
        return await self.set_condition(session_id, MODE_TO_CONDITION[mode], profile_speaker)  # type: ignore[arg-type]

    async def set_condition(self, session_id: str, condition: Condition, profile_speaker: Speaker) -> Session:
        """Switches the experimental condition and re-runs the recommendation for the current conversation."""
        session = self.store.get(session_id)
        session.condition = condition
        session.mode = CONDITION_TO_MODE[condition]  # type: ignore[assignment]
        session.profile_speaker = profile_speaker
        if session.turns or condition == "youtube_only":
            await self._refresh_recommendations(session, forced=True)
        return session

    async def refresh(self, session_id: str) -> Session:
        """Manual refresh: runs a round now regardless of the trigger policy."""
        session = self.store.get(session_id)
        await self._refresh_recommendations(session, forced=True)
        return session

    async def compare(self, session_id: str) -> dict[str, RecommendationOutcome]:
        """Runs all three conditions on the same conversation without changing the session (same model/options)."""
        session = self.store.get(session_id)
        if self.recommender is None:
            return {}
        out = {}
        for condition in ("context_only", "youtube_only", "context_youtube"):
            ctx = self._context(session, condition, decide_search=False, trigger_reason="compare")  # type: ignore[arg-type]
            # identical inputs for every condition: no suggestion history (it would penalize whichever condition
            # produced the topics shown so far)
            ctx = RecommendationContext(**{**ctx.__dict__, "suggested_history": []})
            out[condition] = await self.recommender.recommend(ctx)
        return out

    def add_feedback(self, session_id: str, suggestion_id: str, action: str) -> Session:
        """Research signal (acceptance): which suggestion was used / rated. Memory only, like the session."""
        session = self.store.get(session_id)
        shown = [s for s in session.suggestions if s.id == suggestion_id]
        known = shown or [s for t in session.traces for s in t.get("final", []) if s.get("id") == suggestion_id]
        if not known:
            raise SuggestionNotFound()
        s = known[0]
        topic, source = (s.topic, s.source) if isinstance(s, Suggestion) else (s["topic"], s["source"])
        session.feedback.append({"suggestion_id": suggestion_id, "topic": topic, "source": source, "action": action,
                                 "condition": session.condition, "turn_count": len(session.turns), "at": utcnow().isoformat()})
        del session.feedback[:-MAX_FEEDBACK]
        return session

    # ---- pipeline ----

    def _user_model(self) -> UserModel | None:
        return self.usermodel.model() if self.usermodel is not None else None

    def _context(
        self,
        session: Session,
        condition: Condition,
        decide_search: bool = True,
        search_results: list[Video] | None = None,
        trigger_reason: str | None = None,
    ) -> RecommendationContext:
        model = self._user_model() if condition != "context_only" else None
        links, considered, evidence = [], [], []
        personalization = "not_applicable"
        if condition == "context_youtube":
            links, considered = retrieval.retrieve(model, session.turns, session.context)  # type: ignore[arg-type]
        elif condition == "youtube_only":
            links = retrieval.youtube_only_interests(model)
            considered = list(links)
        if condition != "context_only":
            usable = model is not None and any(i.status == "active" and i.confidence >= retrieval.MIN_CONFIDENCE_FOR_RECOMMENDATION for i in model.interests)
            personalization = ("no_profile" if model is None else "insufficient_data" if not usable
                               else "used" if links else "no_relevant_interest")
            if links and model is not None and self.usermodel is not None:
                ids = [eid for i in model.interests if i.interest_id in {link.interest_id for link in links} for eid in i.evidence_ids]
                evidence = self.usermodel.evidence_by_ids(ids)
        return RecommendationContext(
            trace_id=session.trace_id,
            turns=list(session.turns),
            interest_memory=list(session.interest_memory),
            suggested_history=list(session.suggested_history),
            condition=condition,
            profile_speaker=session.profile_speaker,
            user_model=model if links else None,
            links=links,
            considered_links=considered,
            evidence=evidence,
            personalization=personalization,
            previous_context=session.context,  # type: ignore[arg-type]
            trigger=trigger_reason,
            search_enabled=decide_search and self.search_enabled and condition != "youtube_only",
            search_history=list(session.search_history),
            search_results=list(search_results or []),
        )

    async def _refresh_recommendations(self, session: Session, forced: bool = False) -> None:
        if self.recommender is None:
            return
        turn_count = len(session.turns)
        condition = session.condition
        ctx = self._context(session, condition)
        signature = tuple(sorted(link.interest_id for link in ctx.links)) if condition == "context_youtube" else None
        if condition == "youtube_only" and forced:
            decision = trigger.TriggerDecision(True, "forced")  # may run before any turn
        else:
            # youtube_only uses the same timing as the other conditions (comparable exposure); the conversation
            # decides only *when* a round runs, never what goes into its prompt.
            decision = trigger.decide(session.turns, session.last_round_turns, signature, session.last_link_signature,
                                      self.settings.recommend_trigger, forced)
        if not decision.run:
            self._hold(session, decision.reason, turn_count)
            return
        ctx = RecommendationContext(**{**ctx.__dict__, "trigger": decision.reason})
        outcome = await self.recommender.recommend(ctx)

        # The session may have been deleted/reset, or received newer turns, while the LLM ran.
        if not self.store.contains(session) or len(session.turns) != turn_count or session.condition != condition:
            return
        session.last_round_turns = turn_count
        session.last_link_signature = signature
        self._apply(session, outcome, turn_count)
        if outcome.search_query:
            self._plan_search(session, outcome.search_query, ctx, turn_count)

    @staticmethod
    def _hold(session: Session, reason: str, turn_count: int) -> None:
        """No new round: previous suggestions stay; the info says why (research: trigger behaviour)."""
        if session.recommendation is None:
            session.recommendation = RecommendationInfo(status="skipped", based_on_turn_count=turn_count, condition=session.condition,
                                                        trigger=f"held:{reason}", held=True,
                                                        message="대화가 조금 더 이어지면 주제를 추천해 드릴게요." if reason == "too_short" else None)
        else:
            session.recommendation = session.recommendation.model_copy(update={"trigger": f"held:{reason}", "held": True})
        session.traces.append({"turn_count": turn_count, "condition": session.condition, "trigger": f"held:{reason}", "held": True})
        del session.traces[:-MAX_TRACES]

    def _plan_search(self, session: Session, query: str, ctx: RecommendationContext, turn_count: int) -> None:
        """Marks a search as planned (not executed!) if it is new, privacy-safe and within limits."""
        if self.search is None or any(is_similar(query, q) for q in session.search_history):
            return
        # Profile data must never leave the server through a search query.
        conversation = " ".join(t.text for t in ctx.turns).lower()
        model = ctx.user_model
        for link in ctx.links:
            interest = next((i for i in (model.interests if model else []) if i.interest_id == link.interest_id), None)
            for term in [link.name, *(interest.related_topics if interest else [])]:
                t = term.strip().lower()
                if len(t) >= 2 and t in query.lower() and t not in conversation:
                    return
        if not self.search.can_search(query):
            return
        session.search_history.append(query)
        del session.search_history[:-20]
        session.search = SearchState(status="planned", query=query, based_on_turn_count=turn_count)

    async def execute_search(self, session_id: str) -> Session:
        """Runs the planned search, then re-generates topics grounded on the real results."""
        session = self.store.get(session_id)
        planned = session.search
        if planned is None or planned.status != "planned" or self.search is None:
            raise NoPlannedSearch()
        result = await self.search.search(planned.query)
        if not self.store.contains(session) or session.search is not planned:
            return session  # deleted, reset or superseded meanwhile
        session.search = SearchState(
            status=result.status,
            query=planned.query,
            videos=result.videos,
            error_type=result.error_type,
            message=SEARCH_MESSAGES.get(result.error_type or "") if result.status == "error" else None,
            cached=result.cached,
            based_on_turn_count=planned.based_on_turn_count,
        )
        turn_count = len(session.turns)
        if result.status != "ok" or self.recommender is None or turn_count != planned.based_on_turn_count:
            return session  # failed/empty search: keep the existing recommendations
        condition = session.condition
        outcome = await self.recommender.recommend(
            self._context(session, condition, decide_search=False, search_results=result.videos, trigger_reason="search_results")
        )
        if (
            outcome.status != "ok"
            or not outcome.suggestions  # nothing usable grounded on the results: keep current topics
            or not self.store.contains(session)
            or len(session.turns) != turn_count
            or session.condition != condition
        ):
            return session
        # Grounded topics first, then fill up to 3 with the previous conversation-based ones.
        grounded = {s.topic for s in outcome.suggestions}
        outcome.suggestions = (outcome.suggestions + [s for s in session.suggestions if s.topic not in grounded])[:3]
        self._apply(session, outcome, turn_count)
        return session

    @staticmethod
    def _apply(session: Session, outcome: RecommendationOutcome, turn_count: int) -> None:
        session.recommendation = outcome_info(outcome, turn_count)
        trace = dict(outcome.trace or {})
        trace.update({"turn_count": turn_count, "status": outcome.status, "latency_ms": outcome.latency_ms,
                      "request_id": outcome.request_id, "model": outcome.model, "error_type": outcome.error_type,
                      "context": outcome.context.model_dump() if outcome.context is not None else None,
                      "final": [s.model_dump() for s in outcome.suggestions]})
        session.traces.append(trace)
        del session.traces[:-MAX_TRACES]
        if outcome.status == "error":
            return  # keep the previous topic/suggestions on failure
        if outcome.context is not None:
            session.context = outcome.context
        if outcome.current_topic:
            session.current_topic = outcome.current_topic
        # Interest memory: most recently mentioned last, deduplicated, bounded
        for interest in outcome.interests:
            if interest in session.interest_memory:
                session.interest_memory.remove(interest)
            session.interest_memory.append(interest)
        del session.interest_memory[:-12]
        ranked = (outcome.trace or {}).get("ranking") or []
        shifted = outcome.context is not None and outcome.context.topic_transition in ("shift", "return")
        if outcome.status == "ok" and not outcome.suggestions and session.suggestions and not shifted \
                and any(c.get("rejected") == "repeat" for c in ranked):
            # Nothing new survived and the model repeated what is shown: keep showing those (still current)
            # instead of blanking the panel, and do not count them as suggested again.
            trace["kept_shown"] = True
            session.recommendation = session.recommendation.model_copy(update={"message": None})
            return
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
        condition=outcome.condition,
        trigger=outcome.trigger,
    )
