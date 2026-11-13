"""Replay runs: one chat session per lane, the next scripted turn added to every lane per step (real pipeline)."""

import asyncio
import time
import uuid
from dataclasses import dataclass, field

from ..chat.service import ConversationService
from ..topics import flow
from ..topics.rank import assumes_experience
from .samples import samples, summary
from .scenarios import Scenario, scenarios

MAX_RUNS = 6


class ReplayError(Exception):
    def __init__(self, code: str, status: int = 400):
        super().__init__(code)
        self.code, self.status = code, status


@dataclass
class Lane:
    id: str
    label: str
    condition: str
    speaker: str
    model_label: str | None
    session_id: str


@dataclass
class Run:
    id: str
    scenario: Scenario
    model_choice: str  # sample | profile
    lanes: list[Lane]
    next_index: int = 0
    steps: list[dict] = field(default_factory=list)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


def _lane_step(session, lane: Lane, turn_count: int, wall_ms: int, debug: bool) -> dict:
    tr = session.traces[-1] if session.traces and session.traces[-1].get("turn_count") == turn_count else {}
    held = bool(tr.get("held"))
    ctx = session.context
    links = [] if held else [
        {"name": link["name"], "connection_type": link["connection_type"], "matched_terms": link.get("matched_terms", []),
         "matched_turns": link.get("matched_turns", []), "eligible": link["eligible"], "excluded_reason": link["excluded_reason"],
         "confidence": link["confidence"], "bridge": link.get("bridge")}
        for link in tr.get("links", [])]
    out = {
        "lane_id": lane.id, "ran": bool(tr) and not held, "held": held, "trigger": tr.get("trigger"), "status": tr.get("status"),
        "error_type": tr.get("error_type"), "latency_ms": tr.get("latency_ms"), "wall_ms": wall_ms,
        "stages_ms": tr.get("stages_ms"), "kept_shown": bool(tr.get("kept_shown")),
        "current_topic": session.current_topic, "transition": getattr(ctx, "topic_transition", None),
        "personalization": session.recommendation.personalization if session.recommendation else None,
        "flow": flow.assess(session.turns).as_dict(),
        # what the user's screen shows after this turn (a held round keeps the previous suggestions)
        "suggestions": [{"id": s.id, "topic": s.topic, "type": s.type, "source": s.source, "explanation": s.explanation,
                         "interest": s.interest, "connection_type": s.connection_type, "engagement": s.engagement}
                        for s in session.suggestions],
        "links": links,
    }
    if debug and not held:
        out["candidates"] = [{"topic": c["topic"], "type": c.get("type"), "rejected": c.get("rejected"), "score": c.get("score")}
                             for c in tr.get("ranking", [])]
    return out


class ReplayService:
    def __init__(self, conversations: ConversationService, profile_source=None, debug: bool = False):
        self.conv = conversations
        self.profile_source = profile_source  # the user's active User Model (only when the profile feature is enabled)
        self.debug = debug
        self.runs: dict[str, Run] = {}

    # ---- library ----
    def library(self) -> list[dict]:
        return [s.meta() for s in scenarios().values()]

    def scenario(self, scenario_id: str) -> dict:
        s = self._scenario(scenario_id)
        pool = samples()
        return {**s.meta(), "goal": s.goal, "roles": s.roles, "turns": [{"speaker": a, "text": t} for a, t in s.turns],
                "expected": s.expected, "checks": s.checks, "lanes": s.lanes,
                "owner_model": summary(pool[s.owner_model]),
                "partner_model": summary(pool[s.partner_model]) if s.partner_model else None,
                "profile_available": self.profile_source is not None}

    def _scenario(self, scenario_id: str) -> Scenario:
        s = scenarios().get(scenario_id)
        if s is None:
            raise ReplayError("unknown_scenario", 404)
        return s

    # ---- runs ----
    def create_run(self, scenario_id: str, model: str = "sample") -> dict:
        s = self._scenario(scenario_id)
        if model == "profile" and self.profile_source is None:
            raise ReplayError("profile_unavailable", 409)
        while len(self.runs) >= MAX_RUNS:
            self.delete_run(next(iter(self.runs)))
        pool = samples()
        owner = self.profile_source if model == "profile" else pool[s.owner_model]
        lanes = []
        for spec in s.lanes:
            session = self.conv.create_session()
            session.condition = spec["condition"]
            session.profile_speaker = spec["speaker"]
            source = {"owner": owner, "partner": pool.get(s.partner_model or "")}.get(spec["model"] or "")
            session.model_source = source
            lanes.append(Lane(spec["id"], spec["label"], spec["condition"], spec["speaker"],
                              source.active_name() if source is not None else None, session.id))
        run = Run(uuid.uuid4().hex[:12], s, model, lanes)
        self.runs[run.id] = run
        return self.run_state(run.id)

    def _run(self, run_id: str) -> Run:
        run = self.runs.get(run_id)
        if run is None:
            raise ReplayError("unknown_run", 404)
        return run

    def run_state(self, run_id: str) -> dict:
        run = self._run(run_id)
        done = run.next_index >= len(run.scenario.turns)
        return {"run_id": run.id, "scenario_id": run.scenario.id, "model": run.model_choice, "next_index": run.next_index,
                "total": len(run.scenario.turns), "finished": done,
                "lanes": [{"id": lane.id, "label": lane.label, "condition": lane.condition, "speaker": lane.speaker,
                           "model_label": lane.model_label} for lane in run.lanes],
                "steps": run.steps, "checks": evaluate_checks(run.scenario, run.steps) if done else None}

    async def step(self, run_id: str) -> dict:
        run = self._run(run_id)
        if run.lock.locked():
            raise ReplayError("step_in_progress", 409)
        async with run.lock:
            if run.next_index >= len(run.scenario.turns):
                raise ReplayError("finished", 409)
            speaker, text = run.scenario.turns[run.next_index]
            lanes = []
            for lane in run.lanes:
                t0 = time.perf_counter()
                await self.conv.add_turn(lane.session_id, speaker, text, "text")  # type: ignore[arg-type]
                wall = round((time.perf_counter() - t0) * 1000)
                session = self.conv.get_session(lane.session_id)
                lanes.append(_lane_step(session, lane, len(session.turns), wall, self.debug))
            run.steps.append({"index": run.next_index, "speaker": speaker, "text": text, "lanes": lanes})
            run.next_index += 1
        return self.run_state(run_id)

    def delete_run(self, run_id: str) -> None:
        run = self.runs.pop(run_id, None)
        for lane in run.lanes if run else []:
            try:
                self.conv.delete_session(lane.session_id)
            except Exception:  # already expired
                pass


def _lane(steps: list[dict], lane_id: str) -> list[dict]:
    return [x for st in steps for x in st["lanes"] if x["lane_id"] == lane_id]


def evaluate_checks(s: Scenario, steps: list[dict]) -> list[dict]:
    """Mechanical checks of the scripted expectations (docs/YEAY_DESIGN.md §4). Usefulness still needs a person."""
    out = []
    for check in s.checks:
        spec, _, lane_id = check.partition("@")
        lane_id = lane_id or "personal"
        parts = spec.split(":")
        rows = _lane(steps, lane_id)
        ran = [r for r in rows if r["ran"]]
        sugg = [x for r in ran for x in r["suggestions"]]
        ok: bool
        if parts[0] == "link":
            ok = any(link["name"] == parts[1] and link["eligible"] and (len(parts) < 3 or link["connection_type"] == parts[2])
                     for r in ran for link in r["links"])
        elif parts[0] == "personalization":  # at least one round
            ok = any(r["personalization"] == parts[1] for r in ran)
        elif parts[0] == "personalization_all":  # every round
            ok = bool(ran) and all(r["personalization"] == parts[1] for r in ran)
        elif parts[0] == "no_youtube_source":
            ok = all(x["source"] == "context" for x in sugg)
        elif parts[0] == "no_experience_assumption":
            ok = not any(x["source"] == "youtube" and assumes_experience(x["topic"]) for x in sugg)
        elif parts[0] == "transition":
            ok = any(r["transition"] == parts[1] for r in ran)
        elif parts[0] == "last_no_youtube":
            ok = bool(rows) and all(x["source"] == "context" for x in rows[-1]["suggestions"])
        elif parts[0] == "flow_last":
            ok = bool(rows) and rows[-1]["flow"]["state"] == parts[1]
        elif parts[0] == "flow_share":
            later = rows[3:] or rows
            ok = bool(later) and sum(r["flow"]["state"] == parts[1] for r in later) / len(later) >= float(parts[2])
        elif parts[0] == "lanes_differ":
            a = {x["topic"] for r in _lane(steps, parts[1]) for x in r["suggestions"]}
            b = {x["topic"] for r in _lane(steps, parts[2]) for x in r["suggestions"]}
            ok = bool(a) and bool(b) and a != b
        else:
            ok = False
        out.append({"check": check, "passed": ok})
    errors = [r for st in steps for r in st["lanes"] if r["status"] == "error"]
    out.append({"check": "no_model_errors", "passed": not errors})
    return out
