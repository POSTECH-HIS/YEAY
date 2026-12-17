"""Candidate interest retrieval: which User Model interests connect to the current conversation (docs/ARCHITECTURE.md §4).

Connection types and fixed strengths (design values, unvalidated):
  exact            the interest name or a synonym is said in the recent turns           1.00
  shared_entity    an entity the conversation mentioned is one of the interest's topics  0.85
  semantic         one of the interest's related topics is said                        0.75
  thematic_bridge  the conversation's domain and the interest are in the bridge table   0.60
  meaning          a recent pair of turns is close in meaning to the interest          0.65
                   (local sentence embeddings, topics/semantic.py; only when no word link exists)
A category alone is never a connection. Disabled interests are skipped; interests below the confidence
threshold are reported (for debugging) but not eligible. The speaker who said the matched words is recorded:
a partner's mention makes the topic shared, it never makes it the user's interest.
"""

import re
from dataclasses import dataclass, field

from ..chat.schemas import Turn
from ..usermodel.confidence import MIN_CONFIDENCE_FOR_RECOMMENDATION
from ..usermodel.schemas import Interest, UserModel
from ..usermodel.taxonomy import BRIDGES, DOMAIN_CUES, aliases_of, canonical, norm_key, sensitive_reason
from . import semantic
from .context import ConversationContext

RELEVANCE_TURNS = 6
MAX_LINKS = 4
STRENGTH = {"exact": 1.0, "shared_entity": 0.85, "semantic": 0.75, "meaning": 0.65, "thematic_bridge": 0.6}
# Words that contain an interest name but mean something else ("머신러닝" is not running).
FALSE_FRIENDS = {"러닝": ["머신러닝", "딥러닝", "이러닝", "러닝커브"], "사진": ["사진관"], "게임": ["게임이론"]}


@dataclass
class InterestLink:
    interest_id: str
    name: str
    connection_type: str
    strength: float
    confidence: float
    eligible: bool
    matched_terms: list[str] = field(default_factory=list)
    matched_turns: list[int] = field(default_factory=list)  # 1-based
    mentioned_by: list[str] = field(default_factory=list)  # speakers who said the matched words
    bridge: str | None = None
    similarity: float | None = None  # meaning links: cosine similarity of the best window
    excluded_reason: str | None = None
    owner: str | None = None  # shared session: whose interest ("A" / "B"); None = the single-profile mode
    data_source: str | None = None  # shared session: live | imported | cached (chat/participants.py)

    @property
    def score(self) -> float:
        return round(self.strength * self.confidence, 3)


def _contains(term: str, text: str) -> bool:
    t = norm_key(term)
    if len(t) < 2:
        return False
    if t.isascii():
        return re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", text) is not None
    if t not in text:
        return False
    for ff in FALSE_FRIENDS.get(term, []):
        text = text.replace(norm_key(ff), "")
    return t in text


def _turn_keys(turns: list[Turn]) -> list[tuple[int, str, str]]:
    start = max(0, len(turns) - RELEVANCE_TURNS)
    out = []
    for n, t in enumerate(turns[start:], start=start + 1):
        # ascii words keep spaces for word-boundary matching; Korean is compared without spaces
        out.append((n, t.speaker, norm_key(t.text) + " " + t.text.lower()))
    return out


def _find(terms: list[str], turn_keys: list[tuple[int, str, str]]) -> tuple[list[str], list[int], list[str]]:
    matched, where, who = [], [], []
    for term in terms:
        for n, speaker, text in turn_keys:
            if _contains(term, text):
                if term not in matched:
                    matched.append(term)
                if n not in where:
                    where.append(n)
                if speaker not in who:
                    who.append(speaker)
    return matched, sorted(where), who


def link_interest(interest: Interest, turn_keys, ctx: ConversationContext | None) -> InterestLink | None:
    name = interest.canonical_name
    base = dict(interest_id=interest.interest_id, name=name, confidence=interest.confidence,
                eligible=interest.status == "active" and interest.confidence >= MIN_CONFIDENCE_FOR_RECOMMENDATION)
    # interest-profiler interests carry their other spellings ('IU' for '아이유'); older models have none
    m, w, who = _find(list(dict.fromkeys([name, *aliases_of(name), *interest.aliases])), turn_keys)
    if m:
        return InterestLink(connection_type="exact", strength=STRENGTH["exact"], matched_terms=m, matched_turns=w, mentioned_by=who, **base)
    entities = [e.text for e in (ctx.mentioned_entities if ctx else [])]
    related = [t for t in interest.related_topics if len(norm_key(t)) >= 2]
    shared = [e for e in entities if any(norm_key(e) == norm_key(r) for r in related)]
    if shared:
        m, w, who = _find(shared, turn_keys)
        if w:
            return InterestLink(connection_type="shared_entity", strength=STRENGTH["shared_entity"], matched_terms=m, matched_turns=w, mentioned_by=who, **base)
    m, w, who = _find(related, turn_keys)
    if m:
        return InterestLink(connection_type="semantic", strength=STRENGTH["semantic"], matched_terms=m, matched_turns=w, mentioned_by=who, **base)
    for domain, cues in DOMAIN_CUES.items():
        bridge = BRIDGES.get((domain, name)) or BRIDGES.get((domain, canonical(name)))  # 'K-pop' -> '케이팝'
        if bridge is None:
            continue
        m, w, who = _find([domain, *cues], turn_keys)
        if m:
            return InterestLink(connection_type="thematic_bridge", strength=STRENGTH["thematic_bridge"], matched_terms=m,
                                matched_turns=w, mentioned_by=who, bridge=bridge, **base)
    return None


def meaning_links(candidates: list[Interest], everyone: list[Interest], turns: list[Turn]) -> dict[str, InterestLink]:
    """Meaning links for interests no word matched. The median over all of the person's active interests is the
    baseline a link must clearly beat (topics/semantic.py)."""
    emb = semantic.get_embedder()
    if emb is None or not candidates or not turns:
        return {}
    start = max(0, len(turns) - RELEVANCE_TURNS)
    recent = [(n, t.text) for n, t in enumerate(turns[start:], start=start + 1)]
    wins = semantic.windows(recent)
    texts = [semantic.interest_text(i.canonical_name, i.related_topics, i.sub_category) for i in everyone]
    try:
        wv = emb.encode([w for _, w in wins])
        iv = emb.encode(texts)
        cv = emb.encode(list(semantic.SMALL_TALK))
    except Exception:  # noqa: BLE001 - an embedding failure never blocks a round
        return {}
    matches = semantic.best_matches(wv, iv, [n for n, _ in wins], cv)
    speaker = {n: t.speaker for n, t in enumerate(turns, start=1)}
    out = {}
    wanted = {i.interest_id for i in candidates}
    for interest, m in zip(everyone, matches):
        if m is None or interest.interest_id not in wanted:
            continue
        out[interest.interest_id] = InterestLink(
            interest_id=interest.interest_id, name=interest.canonical_name, confidence=interest.confidence,
            eligible=interest.confidence >= MIN_CONFIDENCE_FOR_RECOMMENDATION, connection_type="meaning",
            strength=STRENGTH["meaning"], matched_terms=[], matched_turns=m.turns,
            mentioned_by=list(dict.fromkeys(speaker[n] for n in m.turns)), similarity=m.similarity)
    return out


def retrieve(model: UserModel | None, turns: list[Turn], ctx: ConversationContext | None) -> tuple[list[InterestLink], list[InterestLink]]:
    """Returns (eligible links, best first, at most MAX_LINKS; all considered links incl. excluded ones)."""
    if model is None or not turns:
        return [], []
    keys = _turn_keys(turns)
    shift_at = last_shift(turns)
    considered: list[InterestLink] = []
    active = [i for i in model.interests if i.status == "active" and not sensitive_reason(i.canonical_name)]
    word = {i.interest_id: link_interest(i, keys, ctx) for i in active}  # a sensitive interest is never offered
    meaning = meaning_links([i for i in active if word[i.interest_id] is None], active, turns)
    for interest in active:
        link = word[interest.interest_id] or meaning.get(interest.interest_id)
        if link is None:
            continue
        if not link.eligible:
            link.excluded_reason = "low_confidence"
        elif shift_at and max(link.matched_turns, default=0) < shift_at:
            # matched only before the latest topic change: the link would pull the suggestions back to the topic
            # the pair has left. On the shift turn itself: "topic_shifted"; on later turns: "previous_topic".
            # Only the deterministic marker rule counts, not the model's topic names (they drift: "마라톤" ->
            # "마라톤 경험이나 준비" is the same topic; the first real replay excluded valid links that way).
            link.eligible = False
            link.excluded_reason = "topic_shifted" if shift_at == len(turns) else "previous_topic"
        considered.append(link)
    considered.sort(key=lambda link: link.score, reverse=True)
    eligible = [link for link in considered if link.eligible]
    for link in eligible[MAX_LINKS:]:
        link.excluded_reason = "not_in_top_links"
    return eligible[:MAX_LINKS], considered


SHIFT_MARKER_SPAN = 8  # characters from the start of the turn
SHIFT_MARKERS = ("근데", "그런데", "그나저나", "아 맞다", "참 그리고", "그건 그렇고", "다른 얘긴데", "다른 이야기")


def last_shift(turns: list[Turn]) -> int:
    """1-based number of the latest turn (within the relevance window) that opened a new topic, or 0."""
    for k in range(len(turns), max(2, len(turns) - RELEVANCE_TURNS), -1):
        if topic_shifted(turns[:k]):
            return k
    return 0


def topic_shifted(turns: list[Turn]) -> bool:
    """Conservative: the newest turn opens with a topic-change marker ("아 근데 …") AND shares no content
    word with the three turns before it. Word overlap alone is not enough in Korean: continuations often reuse no
    exact word ("마라톤" -> "하프 뛰었어요"); the first evaluation run lost real links that way."""
    from .trigger import content_words, is_backchannel  # local: trigger imports context only

    if len(turns) < 3 or is_backchannel(turns[-1].text):
        return False
    text = turns[-1].text
    # the marker must open the turn ("아 근데 …"); a mid-turn "…이요. 근데 …" is usually a contrast within the same
    # topic (real replay, Scenario A: "4박 5일이요. 근데 일정이 빡빡해서" dropped the travel link)
    if not any(m in text.lstrip()[:SHIFT_MARKER_SPAN] for m in SHIFT_MARKERS):
        return False
    last = content_words(text)
    before: set[str] = set()
    for t in turns[-4:-1]:
        before |= content_words(t.text)
    return len(last) >= 2 and not (last & before)
