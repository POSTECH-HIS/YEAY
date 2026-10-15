"""Cue Engine data model: configuration, LLM output contracts (validated), decisions and cue records.

Two LLM stages, each with its own JSON schema (Ollama structured output):
  stage 1 (WHEN)  LLMDecision: compact state update (topics / interests / concepts, each with evidence
                  utterance ids) + one of four decisions + a one-sentence reason + candidate category.
  stage 2 (WHAT)  LLMCue: only after SUPPORT_NOW. One underlying suggestion expressed as a keyword, a brief
                  text and the conversation concepts it connects (from which the visual graph is built
                  deterministically, so all three representations carry the same meaning).

`reason` is a short model-written justification for researchers, not a chain of thought; prompts never ask
for step-by-step reasoning.
"""

from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field

Decision = Literal["NO_SUPPORT_NEEDED", "HOLD_FOR_NEXT_TURN", "SUPPORT_NOW", "SUPPRESS_AS_REDUNDANT"]
# Provisional research categories (configurable via CUE_CATEGORIES); not validated psychological constructs.
Category = Literal["concept_connection", "analogy", "interest_alignment", "question_direction", "topic_transition"]
CATEGORIES: tuple[str, ...] = get_args(Category)
CueState = Literal["candidate", "displayed", "expired", "suppressed", "replaced", "dismissed"]
Representation = Literal["keyword", "brief", "visual"]
Trigger = Literal["utterance", "manual", "force"]
Speaker = Literal["A", "B"]


class CueConfig(BaseModel):
    """Per-session settings, changeable from the dashboard / simulator at any time."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    assisted_speaker: Speaker = "A"  # the person the cues are for; the other one is the partner
    mode: Literal["auto", "manual"] = "auto"  # auto: evaluate after each final utterance
    representation: Representation = "keyword"  # what the dashboard shows (recorded with each cue)


class CueConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    assisted_speaker: Speaker | None = None
    mode: Literal["auto", "manual"] | None = None
    representation: Representation | None = None


# ---------------------------------------------------------------- LLM stage 1: state update + decision


class LLMLabelled(BaseModel):
    label: str = Field(min_length=1, max_length=40)
    evidence: list[str] = Field(max_length=4)  # utterance ids, e.g. "u3"


class LLMInterest(LLMLabelled):
    speaker: Speaker  # whose interest; must match the speaker of a cited utterance


class LLMStateUpdate(BaseModel):
    current_topic: str = Field(max_length=40)
    # kept small on purpose: every output token costs ~10 ms on this server
    topics: list[LLMLabelled] = Field(max_length=2)
    interests: list[LLMInterest] = Field(max_length=4)
    concepts: list[LLMLabelled] = Field(max_length=4)


class LLMDecision(BaseModel):
    # Field order matters: the model writes the state (grounding) before deciding.
    state: LLMStateUpdate
    decision: Decision
    reason: str = Field(max_length=160)
    category: Category | Literal["none"]
    evidence_utterance_ids: list[str] = Field(max_length=6)


# ---------------------------------------------------------------- LLM stage 2: cue content


class LLMSource(BaseModel):
    label: str = Field(min_length=1, max_length=30)  # a concept from the conversation
    speaker: Literal["A", "B", "both"]
    relation: str = Field(max_length=16)  # short edge label, e.g. "연결", "공통 관심", "비유"


class LLMCue(BaseModel):
    keyword: str = Field(min_length=1, max_length=40)
    brief_text: str = Field(min_length=1, max_length=120)
    sources: list[LLMSource] = Field(min_length=1, max_length=3)
    evidence_utterance_ids: list[str] = Field(min_length=1, max_length=6)


DECISION_SCHEMA = LLMDecision.model_json_schema()
CUE_SCHEMA = LLMCue.model_json_schema()


# ---------------------------------------------------------------- engine records (sent to clients)


class VisualNode(BaseModel):
    id: str
    label: str
    role: Literal["source", "cue"]
    speaker: Literal["A", "B", "both"] | None = None


class VisualEdge(BaseModel):
    source: str
    target: str
    label: str = ""


class Visual(BaseModel):
    nodes: list[VisualNode]
    edges: list[VisualEdge]


class CueRecord(BaseModel):
    id: str
    state: CueState
    category: Category
    keyword: str
    brief_text: str
    visual: Visual
    evidence_utterance_ids: list[str]
    decision_id: str
    context_version: int
    forced: bool = False
    created_at: str  # wall clock (ISO, UTC)
    displayed_at: str | None = None
    ended_at: str | None = None
    display_s: float | None = None  # how long it was visible
    end_reason: str | None = None
    representation: Representation | None = None  # what the dashboard showed when it was displayed
    assisted_speaker: Speaker


class DecisionRecord(BaseModel):
    """One evaluation of the conversation (gate-only or LLM). Everything here was measured, nothing estimated."""

    id: str
    trigger: Trigger
    trigger_utterance_id: str | None
    context_version: int
    stage: Literal["gate", "llm", "error"]
    decision: Decision
    reason: str  # gate reason code, model reason, or error code
    category: str | None = None
    evidence_utterance_ids: list[str] = []
    cue_id: str | None = None
    outcome: Literal["no_cue", "displayed", "suppressed", "stale", "error"]
    suppression: str | None = None  # why a generated cue was not shown
    at: str
    # latency (monotonic clock, ms)
    event_to_decision_ms: int | None = None  # utterance committed -> decision known
    decision_ms: int | None = None  # stage 1 LLM call
    generation_ms: int | None = None  # stage 2 LLM call
    event_to_display_ms: int | None = None  # utterance committed -> cue sent to the client
    queue_ms: int | None = None  # waited for the LLM (another evaluation running)
    # model counters as reported by Ollama
    context_utterances: int | None = None
    prompt_tokens: int | None = None
    output_tokens: int | None = None
    cue_prompt_tokens: int | None = None
    cue_output_tokens: int | None = None
    model: str | None = None
