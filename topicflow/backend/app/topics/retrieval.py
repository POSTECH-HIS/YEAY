"""Candidate interest retrieval: which User Model interests connect to the current conversation (USER_MODEL.md §7.1).

Connection types and fixed strengths (design values, unvalidated):
  exact            the interest name or a synonym is said in the recent turns           1.00
  shared_entity    an entity the conversation mentioned is one of the interest's topics  0.85
  semantic         one of the interest's related topics is said                        0.75
  thematic_bridge  the conversation's domain and the interest are in the bridge table   0.60
A category alone is never a connection. Disabled interests are skipped; interests below the confidence
threshold are reported (for debugging) but not eligible. The speaker who said the matched words is recorded:
a partner's mention makes the topic shared, it never makes it the user's interest.
"""

import re
from dataclasses import dataclass, field

from ..chat.schemas import Turn
from ..usermodel.confidence import MIN_CONFIDENCE_FOR_RECOMMENDATION
from ..usermodel.schemas import Interest, UserModel
from ..usermodel.taxonomy import BRIDGES, DOMAIN_CUES, aliases_of, norm_key, sensitive_reason
from .context import ConversationContext

RELEVANCE_TURNS = 6
MAX_LINKS = 4
STRENGTH = {"exact": 1.0, "shared_entity": 0.85, "semantic": 0.75, "thematic_bridge": 0.6}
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
    excluded_reason: str | None = None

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
    m, w, who = _find([name, *aliases_of(name)], turn_keys)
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
        bridge = BRIDGES.get((domain, name))
        if bridge is None:
            continue
        m, w, who = _find([domain, *cues], turn_keys)
        if m:
            return InterestLink(connection_type="thematic_bridge", strength=STRENGTH["thematic_bridge"], matched_terms=m,
                                matched_turns=w, mentioned_by=who, bridge=bridge, **base)
    return None


def retrieve(model: UserModel | None, turns: list[Turn], ctx: ConversationContext | None) -> tuple[list[InterestLink], list[InterestLink]]:
    """Returns (eligible links, best first, at most MAX_LINKS; all considered links incl. excluded ones)."""
    if model is None or not turns:
        return [], []
    keys = _turn_keys(turns)
    shifted = topic_shifted(turns)
    considered: list[InterestLink] = []
    for interest in model.interests:
        if interest.status != "active" or sensitive_reason(interest.canonical_name):
            continue  # a sensitive interest (e.g. added before the filter existed) is never offered
        link = link_interest(interest, keys, ctx)
        if link is None:
            continue
        if not link.eligible:
            link.excluded_reason = "low_confidence"
        elif shifted and len(turns) not in link.matched_turns:
            # the newest turn moved to a new topic: links found only in the older turns would pull the
            # suggestions back to the previous topic
            link.eligible = False
            link.excluded_reason = "topic_shifted"
        considered.append(link)
    considered.sort(key=lambda link: link.score, reverse=True)
    eligible = [link for link in considered if link.eligible]
    for link in eligible[MAX_LINKS:]:
        link.excluded_reason = "not_in_top_links"
    return eligible[:MAX_LINKS], considered


SHIFT_MARKERS = ("근데", "그런데", "그나저나", "아 맞다", "참 그리고", "그건 그렇고", "다른 얘긴데", "다른 이야기")


def topic_shifted(turns: list[Turn]) -> bool:
    """Conservative: the newest turn opens with/contains a topic-change marker ("아 근데 …") AND shares no content
    word with the three turns before it. Word overlap alone is not enough in Korean: continuations often reuse no
    exact word ("마라톤" -> "하프 뛰었어요"); the first evaluation run lost real links that way."""
    from .trigger import content_words, is_backchannel  # local: trigger imports context only

    if len(turns) < 3 or is_backchannel(turns[-1].text):
        return False
    text = turns[-1].text
    if not any(m in text for m in SHIFT_MARKERS):
        return False
    last = content_words(text)
    before: set[str] = set()
    for t in turns[-4:-1]:
        before |= content_words(t.text)
    return len(last) >= 2 and not (last & before)


def youtube_only_interests(model: UserModel | None, limit: int = MAX_LINKS) -> list[InterestLink]:
    """Condition 2: no conversation input. Highest-confidence active interests, one per primary category first."""
    if model is None:
        return []
    pool = sorted([i for i in model.interests if i.status == "active" and i.confidence >= MIN_CONFIDENCE_FOR_RECOMMENDATION
                   and not sensitive_reason(i.canonical_name)],
                  key=lambda i: i.confidence, reverse=True)
    picked: list[Interest] = []
    seen_cat: set[str] = set()
    for i in pool:
        if i.categories[0] not in seen_cat:
            picked.append(i)
            seen_cat.add(i.categories[0])
    picked += [i for i in pool if i not in picked]
    return [InterestLink(interest_id=i.interest_id, name=i.canonical_name, connection_type="none", strength=1.0,
                         confidence=i.confidence, eligible=True) for i in picked[:limit]]
