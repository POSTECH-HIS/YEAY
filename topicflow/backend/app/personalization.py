"""Selects the few profile interests that relate to the current conversation.

Only these (name, keywords, up to two example titles/queries) reach the recommendation prompt;
the rest of the profile is never sent. If nothing matches, the prompt contains no personal data.
"""

import re
from dataclasses import dataclass

from .profile_schemas import Profile
from .schemas import Turn

RELEVANCE_TURNS = 6  # only the current flow decides relevance
MAX_HINTS = 4
MIN_SCORE = 2  # a keyword match (2) or the interest name (3); category alone (1) is not enough


@dataclass(frozen=True)
class InterestHint:
    id: str
    name: str
    keywords: list[str]
    examples: list[str]


def _matches(term: str, text: str) -> bool:
    term = term.strip().lower()
    if len(term) < 2:
        return False
    if term.isascii():
        return re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", text) is not None
    return term in text  # Korean nouns are followed by particles ("러닝을"), so substring match


def select_relevant_interests(profile: Profile | None, turns: list[Turn], max_hints: int = MAX_HINTS) -> list[InterestHint]:
    if profile is None or not profile.interests or not turns:
        return []
    text = " ".join(t.text for t in turns[-RELEVANCE_TURNS:]).lower()
    scored = []
    for interest in profile.interests:
        score = 0
        seen: set[str] = set()
        for term, weight in [(interest.name, 3), *((k, 2) for k in interest.keywords), (interest.category, 1)]:
            key = term.strip().lower()
            if key and key not in seen and _matches(key, text):
                seen.add(key)
                score += weight
        if score >= MIN_SCORE:
            scored.append((score, interest.confidence, interest))
    scored.sort(key=lambda s: (s[0], s[1]), reverse=True)
    return [
        InterestHint(id=i.id, name=i.name, keywords=i.keywords[:6], examples=i.evidence[:2])
        for _, _, i in scored[:max_hints]
    ]
