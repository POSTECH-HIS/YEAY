"""Structured conversation context (docs/ARCHITECTURE.md §4).

Updated once per recommendation round from (a) the model's analysis of the recent turns and (b) deterministic
signals (questions, topic transitions, history). It records only what recommendation needs: topics, entities,
interests people said they have (with the speaker who said it), questions and open directions. No emotions,
personality or intentions are inferred, and nothing here is ever written into a User Model.
"""

import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

from ..chat.schemas import Turn

Transition = Literal["start", "continue", "shift", "return", "unknown"]
MAX_HISTORY = 12
# "?" or a typical Korean question ending (ASR text often has no "?"). A heuristic; statements ending in
# these forms are rare in conversation but possible.
_QUESTION_END = re.compile(r"(\?|？|까요?|나요|니|냐|어때요?|인가요|던가요|을까|ㄹ까)\s*[.!~]*$")
_KEY = re.compile(r"[\s\W_]+")


def key(text: str) -> str:
    return _KEY.sub("", text).lower()


def tokens(text: str) -> set[str]:
    return {t for t in re.split(r"[\s,·/]+", text.lower()) if len(t) >= 2}


def similar(a: str, b: str, threshold: float = 0.5) -> bool:
    """Same normalized text, near-equal containment, or token Jaccard >= threshold."""
    ka, kb = key(a), key(b)
    if not ka or not kb:
        return False
    short, long_ = sorted((ka, kb), key=len)
    if ka == kb or (len(short) >= 2 and short in long_ and len(short) >= 0.7 * len(long_)):
        return True  # "여행지 러닝!" ~ "여행지 러닝", but "러닝" is not a repeat of "여행지 러닝"
    ta, tb = tokens(a), tokens(b)
    return bool(ta and tb) and len(ta & tb) / len(ta | tb) >= threshold


def is_question(text: str) -> bool:
    return bool(_QUESTION_END.search(text.strip()))


class Entity(BaseModel):
    text: str = Field(max_length=30)
    kind: str = Field(default="other", max_length=20)  # place | activity | work | person_role | food | other


class ExpressedInterest(BaseModel):
    name: str = Field(max_length=30)
    speaker: Literal["A", "B", "unknown"]  # who said it; never stored in a User Model


class Question(BaseModel):
    turn: int  # 1-based turn number
    speaker: str


class TopicSpan(BaseModel):
    topic: str
    from_turn: int
    to_turn: int


class ConversationContext(BaseModel):
    current_topic: str | None = None
    recent_topics: list[str] = Field(default_factory=list)
    topic_history: list[TopicSpan] = Field(default_factory=list)
    topic_transition: Transition = "unknown"
    mentioned_entities: list[Entity] = Field(default_factory=list)
    expressed_interests: list[ExpressedInterest] = Field(default_factory=list)
    recent_questions: list[Question] = Field(default_factory=list)
    conversation_direction: str | None = None
    opportunities: list[str] = Field(default_factory=list)  # unresolved directions the model saw (e.g. "여행 중 할 활동")
    based_on_turn_count: int = 0


@dataclass
class Analysis:
    """What the model returned about the conversation (already cleaned)."""

    current_topic: str | None = None
    recent_topics: list[str] = field(default_factory=list)
    entities: list[Entity] = field(default_factory=list)
    expressed: list[ExpressedInterest] = field(default_factory=list)
    direction: str | None = None
    opportunities: list[str] = field(default_factory=list)


def questions(turns: list[Turn], window: int = 6) -> list[Question]:
    start = max(0, len(turns) - window)
    return [Question(turn=n + 1, speaker=t.speaker) for n, t in enumerate(turns[start:], start=start) if is_question(t.text)]


def update(previous: ConversationContext | None, analysis: Analysis, turns: list[Turn]) -> ConversationContext:
    prev = previous or ConversationContext()
    n = len(turns)
    history = [s.model_copy() for s in prev.topic_history]
    topic = analysis.current_topic
    transition: Transition = "unknown"
    if topic:
        if not history:
            transition = "start"
            history.append(TopicSpan(topic=topic, from_turn=1, to_turn=n))
        elif similar(topic, history[-1].topic):
            transition = "continue"
            history[-1].to_turn = n
        else:
            transition = "return" if any(similar(topic, s.topic) for s in history[:-1]) else "shift"
            history.append(TopicSpan(topic=topic, from_turn=prev.based_on_turn_count + 1 if prev.based_on_turn_count < n else n, to_turn=n))
    recent: list[str] = []
    for t in [*(s.topic for s in reversed(history)), *analysis.recent_topics]:
        if t and not any(similar(t, r) for r in recent):
            recent.append(t)
    # entities / expressed interests accumulate (latest first), bounded
    entities = list(analysis.entities)
    for e in prev.mentioned_entities:
        if not any(key(e.text) == key(x.text) for x in entities):
            entities.append(e)
    expressed = list(analysis.expressed)
    for e in prev.expressed_interests:
        if not any(key(e.name) == key(x.name) and e.speaker == x.speaker for x in expressed):
            expressed.append(e)
    return ConversationContext(
        current_topic=topic or prev.current_topic, recent_topics=recent[:5], topic_history=history[-MAX_HISTORY:],
        topic_transition=transition, mentioned_entities=entities[:12], expressed_interests=expressed[:12],
        recent_questions=questions(turns), conversation_direction=analysis.direction or None,
        opportunities=analysis.opportunities[:3], based_on_turn_count=n,
    )
