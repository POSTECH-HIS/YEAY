"""Utterance handling. Input-source agnostic: typed text today, ASR results later.

Any input path (HTTP text form, future WebSocket/Qwen3-ASR) should call `add_turn`;
topic recommendation is delegated to a separate recommender object.
"""

from dataclasses import dataclass, field
from typing import Protocol

from ..config import Settings
from ..text import normalize_text
from ..topics import retrieval, trigger
from .participants import PairSource, prefixed
from ..topics.context import ConversationContext
from ..usermodel.schemas import Evidence, UserModel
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
from .youtube_search import MESSAGES as SEARCH_MESSAGES
from .youtube_search import YouTubeSearchService, is_similar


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
    pair_connections: list[dict] = field(default_factory=list)  # shared session: A<->B connections (provenance)
    pair_mode: bool = False  # shared session: interests of both participants, tagged with their owner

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

    def append_turn(self, session_id: str, speaker: Speaker | str, text: str, source: TurnSource = "text",
                    meta: dict | None = None) -> Session:
        """Adds a turn without running a recommendation round (live voice: rounds run in the background,
        one at a time per session, so transcription never waits for the LLM)."""
        session = self.store.get(session_id)
        clean = normalize_text(text)
        if not clean:
            raise InvalidTurn("empty_text")
        if len(clean) > self.settings.max_turn_chars:
            clean = clean[: self.settings.max_turn_chars]  # a long spoken utterance is kept (truncated), not dropped
        if len(session.turns) >= self.settings.max_turns_per_session:
            raise TurnLimitReached()
        session.turns.append(Turn(speaker=speaker, text=clean, timestamp=utcnow(), source=source, **(meta or {})))  # type: ignore[arg-type]
        session.updated_at = utcnow()
        session.touch()
        return session

    async def background_round(self, session_id: str) -> None:
        """Runs recommendation rounds for a session until it has caught up with its turns. At most one runner per
        session; turns that arrive meanwhile are covered by the next round (the trigger policy decides if it runs)."""
        session = self.store.get(session_id)
        if session.round_running:
            return
        session.round_running = True
        try:
            while self.store.contains(session):
                seen = len(session.turns)
                await self._refresh_recommendations(session, keep_if_newer_turns=True)
                if len(session.turns) == seen:
                    break
        finally:
            session.round_running = False

    async def add_turn(self, session_id: str, speaker: Speaker | str, text: str, source: TurnSource = "text",
                       meta: dict | None = None) -> Session:
        session = self.store.get(session_id)
        clean = normalize_text(text)
        if not clean:
            raise InvalidTurn("empty_text")
        if len(clean) > self.settings.max_turn_chars:
            raise InvalidTurn("text_too_long")
        if len(session.turns) >= self.settings.max_turns_per_session:
            raise TurnLimitReached()

        session.turns.append(Turn(speaker=speaker, text=clean, timestamp=utcnow(), source=source, **(meta or {})))  # type: ignore[arg-type]
        session.updated_at = utcnow()
        session.touch()  # other devices see the turn before the (slow) recommendation round
        await self._refresh_recommendations(session)
        return session

    def revise_turn(self, session_id: str, utterance_id: str, speaker: str, meta: dict) -> bool:
        """A later, better speaker attribution for a committed voice turn (same utterance id). The turn is updated in
        place; recommendations already shown are not recomputed (the next round uses the new label)."""
        session = self.store.get(session_id)
        for t in session.turns:
            if t.utterance_id == utterance_id:
                if t.speaker == speaker and all(getattr(t, k) == v for k, v in meta.items()):
                    return False
                t.speaker = speaker  # type: ignore[assignment]
                for k, v in meta.items():
                    setattr(t, k, v)
                t.revisions += 1
                session.touch()
                return True
        return False

    async def set_mode(self, session_id: str, mode: RecommendationMode, profile_speaker: Speaker) -> Session:
        """Older clients: conversation -> context_only, personalized -> context_youtube."""
        return await self.set_condition(session_id, MODE_TO_CONDITION[mode], profile_speaker)  # type: ignore[arg-type]

    async def set_condition(self, session_id: str, condition: Condition, profile_speaker: Speaker) -> Session:
        """Switches the experimental condition and re-runs the recommendation for the current conversation."""
        session = self.store.get(session_id)
        session.condition = condition
        session.mode = CONDITION_TO_MODE[condition]  # type: ignore[assignment]
        session.profile_speaker = profile_speaker
        session.touch()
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
        session.touch()
        return session

    # ---- pipeline ----

    def _source(self, session: Session) -> UserModelSource | None:
        if session.participants is not None:
            return PairSource(session.participants)  # shared session: A and B, each from its own binding (no fallback)
        return session.model_source or self.usermodel  # type: ignore[return-value]

    @staticmethod
    def _pair_links(source: PairSource, condition: Condition, session: Session) -> tuple[list, list]:
        """Retrieval per participant (each person keeps up to MAX_LINKS), ids prefixed with the owner."""
        links, considered = [], []
        for owner, model in source.models.items():
            if condition == "context_youtube":
                ls, cs = retrieval.retrieve(model, session.turns, session.context)  # type: ignore[arg-type]
            else:
                ls = retrieval.youtube_only_interests(model, limit=2)
                cs = list(ls)
            for link in {id(x): x for x in [*ls, *cs]}.values():
                link.interest_id = prefixed(owner, link.interest_id)
                link.owner = owner
                link.data_source = source.owner_kind(owner)
            links += ls
            considered += cs
        links.sort(key=lambda link: link.score, reverse=True)
        considered.sort(key=lambda link: link.score, reverse=True)
        cap = retrieval.MAX_LINKS + 2
        for link in links[cap:]:
            link.excluded_reason = "not_in_top_links"
        return links[:cap], considered

    def _context(
        self,
        session: Session,
        condition: Condition,
        decide_search: bool = True,
        search_results: list[Video] | None = None,
        trigger_reason: str | None = None,
    ) -> RecommendationContext:
        source = self._source(session)
        model = source.model() if source is not None and condition != "context_only" else None
        links, considered, evidence = [], [], []
        personalization = "not_applicable"
        if isinstance(source, PairSource) and condition != "context_only":
            links, considered = self._pair_links(source, condition, session)
        elif condition == "context_youtube":
            links, considered = retrieval.retrieve(model, session.turns, session.context)  # type: ignore[arg-type]
        elif condition == "youtube_only":
            links = retrieval.youtube_only_interests(model)
            considered = list(links)
        if condition != "context_only":
            usable = model is not None and any(i.status == "active" and i.confidence >= retrieval.MIN_CONFIDENCE_FOR_RECOMMENDATION for i in model.interests)
            personalization = ("no_profile" if model is None else "insufficient_data" if not usable
                               else "used" if links else "no_relevant_interest")
            if links and model is not None and source is not None:
                ids = [eid for i in model.interests if i.interest_id in {link.interest_id for link in links} for eid in i.evidence_ids]
                evidence = source.evidence_by_ids(ids)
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
            pair_connections=source.connections() if isinstance(source, PairSource) else [],
            pair_mode=isinstance(source, PairSource),
        )

    async def _refresh_recommendations(self, session: Session, forced: bool = False, keep_if_newer_turns: bool = False) -> None:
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

        # The session may have been deleted/reset, or received newer turns, while the LLM ran. Live voice
        # (keep_if_newer_turns): turns keep arriving during a ~20-30 s round, so dropping the result would mean no
        # suggestion is ever shown; it is applied (it says which turn it is based on) and the runner starts the next round.
        newer = len(session.turns) != turn_count
        if (not self.store.contains(session) or session.condition != condition or len(session.turns) < turn_count
                or (newer and not keep_if_newer_turns)):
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
        session.touch()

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
        session.touch()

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
        try:
            ConversationService._apply_inner(session, outcome, turn_count)
        finally:
            session.touch()

    @staticmethod
    def _apply_inner(session: Session, outcome: RecommendationOutcome, turn_count: int) -> None:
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
        generated_at=utcnow() if outcome.status != "skipped" else None,
    )
