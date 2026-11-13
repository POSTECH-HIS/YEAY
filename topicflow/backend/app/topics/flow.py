"""Conversation flow: should suggestions be offered prominently right now? (presentation policy, D33)

Generation (topics/trigger) decides *when a round runs*; this decides *how loudly its result is shown*. A pair that is
already talking freely does not need a card popping up (Scenario F); a lull (short replies, backchannels, a terse answer
to a question) is when a topic helps. Deterministic and explainable from the turns alone, no model call:

  warming_up  fewer than MIN_TURNS turns
  needs_help  the last turn is only a backchannel ("아 그렇구나."), the last two turns are thin (one content word or
              less), or a question got a short answer and no follow-up
  flowing     the last FLOW_WINDOW turns come from both speakers, at least 3 carry >= 3 content words, and one asks
  steady      anything else

The mobile Live screen shows suggestions collapsed while `flowing` (one tap opens them), highlights them on `needs_help`,
and additionally treats a silence gap (live audio only) as a lull. Thresholds are design values, not fitted.
"""

from dataclasses import dataclass
from typing import Literal

from ..chat.schemas import Turn
from .context import is_question
from .trigger import MIN_TURNS, content_words, is_backchannel

FlowState = Literal["warming_up", "needs_help", "flowing", "steady"]
FLOW_WINDOW = 4
RICH_WORDS = 3


@dataclass(frozen=True)
class Flow:
    state: FlowState
    reason: str

    def as_dict(self) -> dict:
        return {"state": self.state, "reason": self.reason}


def _thin(text: str) -> bool:
    return is_backchannel(text) or len(content_words(text)) <= 1


def assess(turns: list[Turn]) -> Flow:
    if len(turns) < MIN_TURNS:
        return Flow("warming_up", "too_short")
    last, prev = turns[-1].text, turns[-2].text
    if is_backchannel(last):
        return Flow("needs_help", "backchannel")
    if _thin(last) and _thin(prev):
        return Flow("needs_help", "short_replies")
    if is_question(prev) and not is_question(last) and len(content_words(last)) <= 2:
        return Flow("needs_help", "terse_answer")
    recent = turns[-FLOW_WINDOW:]
    if (len(recent) == FLOW_WINDOW and {t.speaker for t in recent} == {"A", "B"}
            and sum(len(content_words(t.text)) >= RICH_WORDS for t in recent) >= 3
            and any(is_question(t.text) for t in recent)):
        return Flow("flowing", "both_engaged")
    return Flow("steady", "neutral")
