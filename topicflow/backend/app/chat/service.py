"""Session and recommendation pipeline for the shared A/B conversation.

Input paths: phone voice turns (chat/voice_bridge.py -> `append_turn` + `background_round`) and typed turns
(`add_turn`: tests and evaluation tools). Every round: participants' interests connected to the conversation (topics/retrieval.py) ->
one LLM call (topics/recommender.py) -> ranking, provenance -> the session's suggestions.
"""

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Protocol

from ..config import Settings
from ..text import normalize_text
from ..topics import fallback, flow, retrieval, trigger
from .participants import PairSource, default_participants, prefixed
from ..topics.context import ConversationContext
from ..usermodel.schemas import Evidence, UserModel
from .schemas import Condition, RecommendationInfo, Speaker, Suggestion, Turn, TurnSource
from .session_store import Session, SessionEnded, SessionStore, utcnow

metrics_log = logging.getLogger("topicflow.metrics")


class InvalidTurn(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class TurnLimitReached(Exception):
    pass


MAX_TRACES = 20


@dataclass(frozen=True)
class RecommendationContext:
    """Snapshot of what the recommender may see. Never contains the session_id."""

    trace_id: str
    turns: list[Turn]
    interest_memory: list[str]
    suggested_history: list[str]
    condition: Condition = "context_only"
    # User Model inputs (personalization on only): the merged A/B model, the interests retrieval connected to the
    # conversation (offered to the LLM), every link considered (debug), and the evidence of offered interests
    # (used only to stop titles / channel names from leaking into topics).
    user_model: UserModel | None = None
    links: list = field(default_factory=list)
    considered_links: list = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    personalization: str | None = None  # used | no_profile | no_relevant_interest | insufficient_data | not_applicable
    previous_context: ConversationContext | None = None
    trigger: str | None = None
    pair_connections: list[dict] = field(default_factory=list)  # A<->B interest connections (prompt, provenance)
    pair_state: str | None = None  # shared | none | one_profile | no_profiles (participants.pair_state)
    model_versions: dict = field(default_factory=dict)  # which data (slot / persona + revision) each participant gave


class SuggestionNotShown(Exception):
    """Feedback for a card that is not (or no longer) on screen."""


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
    condition: Condition = "context_only"
    personalization: str | None = None
    pair_state: str | None = None
    used_interests: list[str] = field(default_factory=list)
    model_versions: dict | None = None
    trigger: str | None = None
    analysis: object | None = None
    context: ConversationContext | None = None
    trace: dict | None = None


class Recommender(Protocol):
    async def recommend(self, ctx: RecommendationContext) -> RecommendationOutcome: ...

    # optional second step (topics/rationale.py): suggestion id -> stored rationale
    # async def explain(self, ctx: RecommendationContext, suggestions: list[Suggestion]) -> dict[str, dict]: ...


class ConversationService:
    def __init__(self, store: SessionStore, settings: Settings, recommender: Recommender | None = None):
        self.store = store
        self.settings = settings
        self.recommender = recommender

    def create_session(self) -> Session:
        """A shared A/B session: no participant data bound yet, personalization on. Not made active (see new_session)."""
        return self.store.create()

    def new_session(self) -> Session:
        """The explicit "새 세션": the active session (if any) is ended and kept; the new one becomes active."""
        previous = self.store.active_id()
        if previous is not None:
            try:
                self.store.end(previous, "new_session")
            except Exception:  # a stale pointer (erased session) must not block a new session
                self.store.set_active(None)
        session = self.store.create()
        self.store.set_active(session.id)
        return session

    def open(self, session_id: str) -> Session:
        """The session for a change; an ended session is history (read-only)."""
        session = self.store.get(session_id)
        if session.status != "active":
            raise SessionEnded()
        return session

    def append_turn(self, session_id: str, speaker: Speaker | str, text: str, source: TurnSource = "text",
                    meta: dict | None = None) -> Session:
        """Adds a turn without running a recommendation round (live voice: rounds run in the background,
        one at a time per session, so transcription never waits for the LLM)."""
        return self._push_turn(session_id, speaker, text, source, meta, truncate=True)

    def _push_turn(self, session_id: str, speaker: Speaker | str, text: str, source: TurnSource, meta: dict | None,
                   truncate: bool) -> Session:
        """Validates and appends one turn; every device sees it at once. Too long: truncated (`truncate`, a long
        spoken utterance is kept, not dropped) or refused."""
        session = self.open(session_id)
        clean = normalize_text(text)
        if not clean:
            raise InvalidTurn("empty_text")
        if len(clean) > self.settings.max_turn_chars:
            if not truncate:
                raise InvalidTurn("text_too_long")
            clean = clean[: self.settings.max_turn_chars]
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
        session.touch()  # every screen can show "추천을 고르는 중"
        try:
            while self.store.contains(session):
                seen = len(session.turns)
                await self._refresh_recommendations(session, keep_if_newer_turns=True)
                if len(session.turns) == seen:
                    break
        finally:
            session.round_running = False
            if self.store.contains(session):
                session.touch()

    async def add_turn(self, session_id: str, speaker: Speaker | str, text: str, source: TurnSource = "text",
                       meta: dict | None = None) -> Session:
        session = self._push_turn(session_id, speaker, text, source, meta, truncate=False)
        # other devices have seen the turn before the (slow) recommendation round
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

    async def set_condition(self, session_id: str, condition: Condition) -> Session:
        """Personalization off (context_only) / on (context_youtube); re-runs the round for the current conversation."""
        session = self.open(session_id)
        session.condition = condition
        session.touch()
        if session.turns:
            await self._refresh_recommendations(session, forced=True)
        return session

    def set_feedback(self, session_id: str, suggestion_id: str, value: str | None) -> Session:
        """Two-person study: whether the pair talked about a shown card. Only cards still on screen (404 otherwise)."""
        session = self.open(session_id)
        card = next((s for s in session.suggestions if s.id == suggestion_id), None)
        if card is None:
            raise SuggestionNotShown()
        card.feedback = value  # type: ignore[assignment]
        session.touch()
        return session

    async def refresh(self, session_id: str) -> Session:
        """Manual refresh: runs a round now regardless of the trigger policy."""
        session = self.open(session_id)
        await self._refresh_recommendations(session, forced=True)
        return session

    # ---- pipeline ----

    @staticmethod
    def _pair_links(source: PairSource, session: Session) -> tuple[list, list]:
        """Retrieval per participant (each person keeps up to MAX_LINKS), ids prefixed with the owner."""
        links, considered = [], []
        for owner, model in source.models.items():
            ls, cs = retrieval.retrieve(model, session.turns, session.context)  # type: ignore[arg-type]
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

    def _context(self, session: Session, condition: Condition, trigger_reason: str | None = None) -> RecommendationContext:
        # A and B, each from its own binding; a participant without data contributes nothing (no fallback)
        source = PairSource(session.participants or default_participants())
        model = source.model() if condition != "context_only" else None
        links, considered, evidence = [], [], []
        personalization = "not_applicable"
        if condition != "context_only":
            links, considered = self._pair_links(source, session)
            usable = model is not None and any(i.status == "active" and i.confidence >= retrieval.MIN_CONFIDENCE_FOR_RECOMMENDATION for i in model.interests)
            personalization = ("no_profile" if model is None else "insufficient_data" if not usable
                               else "used" if links else "no_relevant_interest")
            if links and model is not None:
                ids = [eid for i in model.interests if i.interest_id in {link.interest_id for link in links} for eid in i.evidence_ids]
                evidence = source.evidence_by_ids(ids)
        return RecommendationContext(
            trace_id=session.trace_id,
            turns=list(session.turns),
            interest_memory=list(session.interest_memory),
            suggested_history=list(session.suggested_history),
            condition=condition,
            user_model=model if links else None,
            links=links,
            considered_links=considered,
            evidence=evidence,
            personalization=personalization,
            previous_context=session.context,  # type: ignore[arg-type]
            trigger=trigger_reason,
            pair_connections=(pairs := source.connections()),
            pair_state=source.state(pairs),
            model_versions=source.versions(),
        )

    async def _refresh_recommendations(self, session: Session, forced: bool = False, keep_if_newer_turns: bool = False) -> None:
        if self.recommender is None:
            return
        turn_count = len(session.turns)
        condition = session.condition
        if session.participants:  # meaning pairs of the two profiles: embedded off the event loop, once per profile version
            await asyncio.to_thread(PairSource(session.participants).prepare)
        ctx = self._context(session, condition)
        signature = tuple(sorted(link.interest_id for link in ctx.links)) if condition == "context_youtube" else None
        decision = trigger.decide(session.turns, session.last_round_turns, signature, session.last_link_signature, forced)
        if not decision.run:
            fell_back = self._lull_fallback(session, condition)
            session.progress = {"stage": "held", "reason": decision.reason, "turn_count": turn_count, "at": utcnow().isoformat(),
                                "fallback": fell_back, "cards": len(session.suggestions)}
            self._hold(session, decision.reason, turn_count)
            return
        ctx = RecommendationContext(**{**ctx.__dict__, "trigger": decision.reason})
        last = session.turns[-1] if session.turns else None
        session.progress = {"stage": "generating", "turn_count": turn_count, "trigger": decision.reason,
                            "started_at": utcnow().isoformat(), "turn_at": last.timestamp.isoformat() if last else None,
                            "turn_source": last.source if last else None}
        session.touch()
        outcome = await self.recommender.recommend(ctx)

        # The session may have been deleted/reset, or received newer turns, while the LLM ran. Live voice
        # (keep_if_newer_turns): turns keep arriving during a ~20-30 s round, so dropping the result would mean no
        # suggestion is ever shown; it is applied (it says which turn it is based on) and the runner starts the next round.
        newer = len(session.turns) != turn_count
        if (not self.store.contains(session) or session.condition != condition or len(session.turns) < turn_count
                or (newer and not keep_if_newer_turns)):
            if self.store.contains(session) and (session.progress or {}).get("turn_count") == turn_count:
                session.progress = {**session.progress, "stage": "done", "status": "dropped", "generation_ms": outcome.latency_ms}
                session.touch()  # the result no longer fits (newer turns / switched condition): not shown
            return
        session.last_round_turns = turn_count
        session.last_link_signature = signature
        outcome.model_versions = ctx.model_versions
        previous = {s.topic: s.rationale for s in session.suggestions if s.rationale and s.rationale.get("status") == "ready"}
        explaining = outcome.status != "error" and bool(outcome.suggestions)
        session.progress = {**(session.progress or {}), "stage": "explaining" if explaining else "done",
                            "status": outcome.status, "error_type": outcome.error_type, "generation_ms": outcome.latency_ms,
                            "shown_at": utcnow().isoformat()}
        self._apply(session, outcome, turn_count)
        session.progress["cards"] = len(session.suggestions)
        session.progress["fallback"] = any(s.source == "fallback" for s in session.suggestions)
        if session.suggestions is outcome.suggestions and outcome.suggestions:
            t0 = time.perf_counter()
            await self._explain(session, ctx, outcome.suggestions, previous, (outcome.trace or {}).get("notes"))
            if session.progress is not None and session.progress.get("turn_count") == turn_count:
                session.progress.update(stage="done", explain_ms=round((time.perf_counter() - t0) * 1000))
                session.touch()
        elif session.progress.get("stage") == "explaining":
            session.progress["stage"] = "done"
            session.touch()

    async def _explain(self, session: Session, ctx: RecommendationContext, suggestions: list, previous: dict,
                       notes: dict | None = None) -> None:
        """Second step: a detailed reason per new card, written after the cards are shown (they never wait for it).
        A card that was already shown with a reason (same topic) keeps it. Applied only while those cards are still
        the ones shown."""
        explain = getattr(self.recommender, "explain", None)
        if explain is None:
            return
        todo = []
        for s in suggestions:
            if s.topic in previous:
                s.rationale = previous[s.topic]
            else:
                s.rationale = {"status": "pending"}
                todo.append(s)
        if not todo:
            session.touch()
            return
        session.touch()
        try:
            written = await explain(ctx, todo, notes)
        except Exception as exc:  # the cards stay; only their reasons are missing
            metrics_log.warning(json.dumps({"event": "rationale_failed", "trace_id": ctx.trace_id, "error": type(exc).__name__}))
            written = {}
        if not self.store.contains(session) or session.suggestions is not suggestions:
            return  # a newer round replaced these cards meanwhile
        for s in todo:
            s.rationale = written.get(s.id) or {"status": "failed"}
        session.touch()

    @staticmethod
    def _hold(session: Session, reason: str, turn_count: int) -> None:
        """No new round: previous suggestions stay; the info says why (trigger behaviour is visible on every device)."""
        if session.recommendation is None:
            session.recommendation = RecommendationInfo(status="skipped", based_on_turn_count=turn_count, condition=session.condition,
                                                        trigger=f"held:{reason}", held=True,
                                                        message="대화가 조금 더 이어지면 주제를 추천해 드릴게요." if reason == "too_short" else None)
        else:
            session.recommendation = session.recommendation.model_copy(update={"trigger": f"held:{reason}", "held": True})
        session.traces.append({"turn_count": turn_count, "condition": session.condition, "trigger": f"held:{reason}", "held": True})
        del session.traces[:-MAX_TRACES]
        session.touch()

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
        for s in outcome.suggestions:
            s.condition = outcome.condition
        session.suggestions = outcome.suggestions
        session.suggested_history.extend(s.topic for s in session.suggestions)
        del session.suggested_history[:-30]
        if not outcome.suggestions and ConversationService._lull_fallback(session, outcome.condition):
            trace["fallback"] = {"basis": session.suggestions[0].basis}

    @staticmethod
    def _lull_fallback(session: Session, condition: str) -> bool:
        """A lull (topics/flow needs_help) and nothing on screen: one broad topic, no model call (topics/fallback.py)."""
        if session.suggestions or flow.assess(session.turns).state != "needs_help":
            return False
        source = PairSource(session.participants or default_participants())
        card = fallback.pick(source.models, source.connections(), session.suggested_history, session.turns,
                             personalized=condition == "context_youtube", data_source=source.owner_kind)
        if card is None:
            return False
        card.condition = condition  # type: ignore[assignment]
        session.suggestions = [card]
        session.suggested_history.append(card.topic)
        del session.suggested_history[:-30]
        if session.recommendation is not None:
            session.recommendation = session.recommendation.model_copy(update={"message": None})
        return True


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
        personalization=outcome.personalization,
        pair_state=outcome.pair_state,
        model_versions=outcome.model_versions,
        used_interests=outcome.used_interests,
        condition=outcome.condition,
        trigger=outcome.trigger,
        generated_at=utcnow() if outcome.status != "skipped" else None,
    )
