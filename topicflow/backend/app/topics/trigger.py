"""When to run a new recommendation round (docs/USER_MODEL.md §8).

Not every turn (or every STT final) calls the LLM. A round runs when one of these holds, checked in order:
  forced            condition/mode change, manual refresh
  first             first eligible point (MIN_TURNS turns)
  question          the newest turn is a question (an opening to answer or follow up)
  new_interest_link the set of interests the conversation connects to changed (personalized conditions)
  new_content       the turns since the last round add >= NEW_TOKENS content words not seen before
  max_gap           MAX_GAP turns since the last round (fallback so long sessions do not go silent)
Otherwise the round is held ("held": the previous suggestions stay). Backchannels ("응", "그렇구나") never count
as new content. `every_turn` mode keeps the previous behaviour (one round per turn) for comparisons.
"""

import re
from dataclasses import dataclass

from ..chat.schemas import Turn
from .context import is_question

MIN_TURNS = 2
NEW_TOKENS = 2
MAX_GAP = 4
BACKCHANNELS = {"응", "어", "네", "예", "아", "오", "음", "그래", "그렇구나", "맞아", "맞아요", "그렇죠", "그쵸", "진짜", "대박",
                "헐", "와", "아하", "오호", "좋아", "좋아요", "그래요", "아니", "네네", "응응", "ㅋㅋ", "ㅎㅎ", "그러게", "그러네요"}
STOP = {"그리고", "근데", "그래서", "진짜", "정말", "너무", "약간", "그냥", "요즘", "이번", "저번", "나도", "저도", "우리", "그거", "이거", "저거"}
_WORD = re.compile(r"[가-힣A-Za-z0-9]+")
# common Korean particles/endings stripped from the end of a word before comparing
_SUFFIX = re.compile(r"(으로|에서|에게|까지|부터|이랑|하고|이에요|예요|이야|이다|은|는|이|가|을|를|에|도|만|랑|와|과|로|야|요)$")


@dataclass
class TriggerDecision:
    run: bool
    reason: str


def content_words(text: str) -> set[str]:
    words = set()
    for w in _WORD.findall(text.lower()):
        w = _SUFFIX.sub("", w) if len(w) > 2 else w
        if len(w) >= 2 and w not in STOP and w not in BACKCHANNELS:
            words.add(w)
    return words


def is_backchannel(text: str) -> bool:
    t = re.sub(r"[\s.!?~,…ㅋㅎ]+", " ", text).strip()
    return not t or t in BACKCHANNELS or all(w in BACKCHANNELS for w in t.split())


def decide(turns: list[Turn], last_round_turns: int, link_signature: tuple[str, ...] | None,
           last_link_signature: tuple[str, ...] | None, policy: str = "policy", forced: bool = False) -> TriggerDecision:
    n = len(turns)
    if n < MIN_TURNS:
        return TriggerDecision(False, "too_short")
    if forced:
        return TriggerDecision(True, "forced")
    if policy == "every_turn":
        return TriggerDecision(True, "every_turn")
    if last_round_turns == 0:
        return TriggerDecision(True, "first")
    new = turns[last_round_turns:]
    if not new:
        return TriggerDecision(False, "no_new_turns")
    last = new[-1].text
    if not is_backchannel(last) and is_question(last):
        return TriggerDecision(True, "question")
    if link_signature is not None and link_signature != last_link_signature and link_signature:
        return TriggerDecision(True, "new_interest_link")
    seen: set[str] = set()
    for t in turns[:last_round_turns]:
        seen |= content_words(t.text)
    fresh = set()
    for t in new:
        if not is_backchannel(t.text):
            fresh |= content_words(t.text) - seen
    if len(fresh) >= NEW_TOKENS:
        return TriggerDecision(True, "new_content")
    if n - last_round_turns >= MAX_GAP:
        return TriggerDecision(True, "max_gap")
    return TriggerDecision(False, "no_new_content")
