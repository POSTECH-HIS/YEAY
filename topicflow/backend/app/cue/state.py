"""Session-level conversation state for the Cue Engine.

Observed evidence (utterances, who said them, which ones are questions, cues already shown) is kept apart from
model interpretations (current/previous topics, interests, concepts). Every interpretation must cite utterance
ids that exist; interests must cite an utterance of the person they are attributed to. Older utterances leave
the prompt window, but their interpretations survive as a compact, bounded memory, so the LLM never receives
the whole history.

`version` increases on every change that can affect a decision (new utterance, speaker revision/correction,
assisted-speaker change, reset). Results computed for an older version are discarded as stale.
"""

import re
import time
from collections import deque
from dataclasses import dataclass, field

from ..recommender import clean_topic, normalize_topic
from .schemas import LLMStateUpdate

_QUESTION = re.compile(r"(\?|？|나요|까요|가요|습니까|ㅂ니까|는지|을까|ㄹ까|어때)\s*[.!~]*$")


@dataclass
class Utt:
    id: str  # short id used in prompts and evidence ("u1", "u2", ...), unique in the session
    source_id: str  # original id (voice utterance_id or simulator id)
    seq: int
    speaker: str  # "A" | "B" | "unknown"
    speaker_status: str | None
    text: str
    language: str | None
    source: str  # "asr" | "text"
    audio_start_ms: int | None
    audio_end_ms: int | None
    received: float = field(default_factory=time.monotonic)  # monotonic, when the engine got it
    is_question: bool = False


@dataclass
class Item:
    """A model interpretation with its evidence."""

    label: str
    evidence: list[str]
    speaker: str | None = None
    first_version: int = 0
    last_version: int = 0


class ConversationState:
    def __init__(self, window: int = 10, keep: int = 60, max_items: int = 12):
        self.window = window  # utterances sent to the LLM
        self.keep = keep  # utterances kept for evidence lookup / UI
        self.max_items = max_items
        self.utterances: deque[Utt] = deque(maxlen=keep)
        self.version = 0
        self.seq = 0
        self.current_topic: Item | None = None
        self.previous_topics: list[Item] = []
        self.interests: list[Item] = []
        self.concepts: list[Item] = []
        self.shown_keywords: list[tuple[str, float]] = []  # (normalized keyword, monotonic time shown)
        self.shown_tokens: list[set[str]] = []  # word sets of shown keywords (near-duplicate check)
        self.last_cue_at: float | None = None  # monotonic, last time a cue was displayed

    # ---- observed evidence ----

    def add(self, *, source_id: str, speaker: str | None, speaker_status: str | None, text: str, language: str | None,
            source: str, audio_start_ms: int | None = None, audio_end_ms: int | None = None) -> Utt:
        self.seq += 1
        spk = speaker if speaker in ("A", "B") else "unknown"
        utt = Utt(f"u{self.seq}", source_id, self.seq, spk, speaker_status, text, language, source, audio_start_ms, audio_end_ms,
                  is_question=bool(_QUESTION.search(text.strip())))
        self.utterances.append(utt)
        self.version += 1
        return utt

    def find(self, source_id: str) -> Utt | None:
        return next((u for u in self.utterances if u.source_id == source_id), None)

    def revise_speaker(self, source_id: str, speaker: str | None, status: str | None) -> Utt | None:
        utt = self.find(source_id)
        if utt is None:
            return None
        new = speaker if speaker in ("A", "B") else "unknown"
        if new == utt.speaker and status == utt.speaker_status:
            return None
        utt.speaker, utt.speaker_status = new, status
        self.version += 1
        return utt

    def recent(self) -> list[Utt]:
        return list(self.utterances)[-self.window :]

    def ids(self) -> set[str]:
        return {u.id for u in self.recent()}

    def by_id(self, uid: str) -> Utt | None:
        return next((u for u in self.utterances if u.id == uid), None)

    def meaningful(self, min_chars: int = 4) -> int:
        """Utterances with some content (not just "네", "음")."""
        return sum(1 for u in self.utterances if len(normalize_topic(u.text)) >= min_chars)

    def questions(self) -> list[Utt]:
        return [u for u in self.utterances if u.is_question]

    # ---- model interpretations (validated against evidence) ----

    def apply_update(self, update: LLMStateUpdate) -> dict[str, int]:
        """Merge a stage-1 state update. Items without valid evidence are dropped. Returns drop counts."""
        valid = self.ids()
        dropped = {"no_evidence": 0, "speaker_mismatch": 0}

        def evidence(ids: list[str]) -> list[str]:
            return [i for i in dict.fromkeys(ids) if i in valid]

        def merge(items: list[Item], label: str, ev: list[str], speaker: str | None = None) -> None:
            key = normalize_topic(label)
            for it in items:
                if normalize_topic(it.label) == key and it.speaker == speaker:
                    it.evidence = list(dict.fromkeys(it.evidence + ev))[-6:]
                    it.last_version = self.version
                    items.remove(it)
                    items.append(it)  # most recent last
                    return
            items.append(Item(label, ev, speaker, self.version, self.version))
            del items[: -self.max_items]

        for t in update.topics:
            label, ev = clean_topic(t.label), evidence(t.evidence)
            if label and ev:
                merge(self.previous_topics, label, ev)
            else:
                dropped["no_evidence"] += 1
        for c in update.concepts:
            label, ev = clean_topic(c.label), evidence(c.evidence)
            if label and ev:
                merge(self.concepts, label, ev)
            else:
                dropped["no_evidence"] += 1
        for i in update.interests:
            label, ev = clean_topic(i.label), evidence(i.evidence)
            if not (label and ev):
                dropped["no_evidence"] += 1
                continue
            # attributed to a person only if that person actually said one of the cited utterances
            if not any(self.by_id(e).speaker == i.speaker for e in ev):
                dropped["speaker_mismatch"] += 1
                continue
            merge(self.interests, label, ev, i.speaker)
        topic = clean_topic(update.current_topic)
        if topic:
            if self.current_topic is None or normalize_topic(self.current_topic.label) != normalize_topic(topic):
                if self.current_topic is not None:
                    merge(self.previous_topics, self.current_topic.label, self.current_topic.evidence)
                ev = list(dict.fromkeys(i for t in update.topics for i in t.evidence if i in valid))
                self.current_topic = Item(topic, ev, None, self.version, self.version)  # evidence only if the model cited it
        return dropped

    # ---- redundancy ----

    def is_redundant(self, keyword: str, window_s: float, now: float | None = None) -> str | None:
        """Deterministic duplicate check. Returns a reason code or None."""
        now = time.monotonic() if now is None else now
        key = normalize_topic(keyword)
        words = frozenset(keyword.split())
        tokens = {normalize_topic(w) for w in keyword.split()} - {""}
        for (shown, at), shown_tokens in zip(self.shown_keywords, self.shown_tokens):
            if now - at > window_s:
                continue
            if shown == key:
                return "duplicate_cue"
            # near-duplicate: one keyword's words are all contained in the other's ("indoor navigation" vs
            # "indoor navigation challenges"); a keyword that only shares some words ("모집 채널") is a new angle
            shared = tokens & shown_tokens
            if shared and shared in (tokens, shown_tokens):
                return "near_duplicate_cue"
        if self.current_topic and normalize_topic(self.current_topic.label) == key:
            return "is_current_topic"
        for t in self.previous_topics:
            if normalize_topic(t.label) == key or (len(words) > 1 and frozenset(t.label.split()) == words):
                return "already_discussed"
        return None

    def remember_shown(self, keyword: str, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        self.shown_keywords.append((normalize_topic(keyword), now))
        self.shown_tokens.append({normalize_topic(w) for w in keyword.split()} - {""})
        del self.shown_keywords[:-50]
        del self.shown_tokens[:-50]
        self.last_cue_at = now

    def reset(self) -> None:
        self.__init__(self.window, self.keep, self.max_items)  # type: ignore[misc]

    # ---- views ----

    def summary(self) -> dict:
        """Compact memory for the prompt and the dashboard (labels + evidence ids, no utterance text)."""
        return {
            "current_topic": None if self.current_topic is None else {"label": self.current_topic.label, "evidence": self.current_topic.evidence},
            "previous_topics": [{"label": t.label, "evidence": t.evidence} for t in self.previous_topics[-8:]],
            "interests": [{"speaker": i.speaker, "label": i.label, "evidence": i.evidence} for i in self.interests[-10:]],
            "concepts": [{"label": c.label, "evidence": c.evidence} for c in self.concepts[-10:]],
            "questions": [{"id": u.id, "speaker": u.speaker} for u in self.questions()[-6:]],
            "shown_cues": len(self.shown_keywords),
        }

    def utterance_view(self) -> list[dict]:
        return [
            {"id": u.id, "source_id": u.source_id, "speaker": u.speaker, "speaker_status": u.speaker_status, "text": u.text,
             "source": u.source, "is_question": u.is_question}
            for u in self.utterances
        ]
