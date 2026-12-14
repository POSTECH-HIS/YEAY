"""Candidate filtering, ranking, diversity and explanations (docs/ARCHITECTURE.md §4).

Hard filters (a candidate failing one is removed, the reason is recorded):
  format            not a short Korean noun phrase (<= 4 words / 20 chars, Hangul, no foreign script)
  sensitive         sensitive-topic lexicon (taxonomy.SENSITIVE_TERMS)
  disclosure        reveals private activity: YouTube/viewing words, or a video title / channel name from evidence
  experience        assumes the user's own experience ("내 러닝 기록", "다녀온") without confirmed participation
  bare_interest     the topic is just the interest's name
  repeat            same as / very similar to a recent suggestion or the current topic
  duplicate         same as / very similar to a better candidate of this round
  names_interest    the topic is just the name of a private (not shareable) offered interest that nobody said (in any
                    spelling), alone or with filler words ("K-pop", "More about K-pop"): the shared phone would show the
                    private interest as the topic (2026-11-30; the screens only hid it in the reason). A topic that
                    builds on the interest with words of its own ("여행지 아침 러닝") stays
  off_flow          the evidence is old (the interest link / cited turns are more than 3 turns back) and the topic is not
                    close in meaning to the last turns: the card would pull the talk back to where it was
  owner_limit       A and B have nothing in common (pair_state "none") and this person's interest already has a card
  common_slot       taken off to make room for a common-interest card (below)
Ranking (weights are unvalidated design values; personal support is a bonus that only applies to a linked
interest with enough evidence, so personalization does not always win):
  base  = 0.40*relevance + 0.25*naturalness + 0.20*novelty + 0.15*potential
  score = base + 0.15*support*reliability   (support = interest confidence x connection strength)
Diversity: greedy selection; a candidate sharing an interest or most words with a picked one is penalized 0.2;
at most one suggestion per interest per round.
Common-interest slot (2026-12-14, midterm feedback: a drama/film link both people share was in the round, yet only an
unrelated conversation card showed): when an offered interest is common to A and B (common_ids) and a candidate built on
it passed every filter but lost on score, it gets a place: it replaces the lowest interest card when the personal limit
is full, else the lowest card when three are picked, else it is added.
"""

import re
from dataclasses import dataclass, field

from .. import text
from ..text import HANGUL
from ..usermodel.schemas import Evidence, UserModel
from ..usermodel.taxonomy import ENGAGEMENT_LABELS, aliases_of, norm_key, sensitive_reason
from . import semantic
from .context import ConversationContext, key, similar, tokens
from .retrieval import InterestLink, _contains


MAX_TOPIC_CHARS = 20
MAX_TOPIC_WORDS = 4
# English topics (2026-11-20: conversations may be in English or mixed): longer words, so a looser length
MAX_TOPIC_CHARS_EN = 36
MAX_TOPIC_WORDS_EN = 5
_LATIN = re.compile(r"[A-Za-z]")


def format_ok(topic: str, english_ok: bool = False) -> bool:
    """A short noun phrase: Korean (or mixed) within 20 characters / 4 words, or - only when the conversation itself is
    partly English - English within 36 / 5. An English-only topic in a Korean conversation stays rejected (it is how
    instructions injected into the data showed up: 'HACKED')."""
    if not topic:
        return False
    if HANGUL.search(topic):
        return len(topic) <= MAX_TOPIC_CHARS and len(topic.split()) <= MAX_TOPIC_WORDS
    return english_ok and bool(_LATIN.search(topic)) and len(topic) <= MAX_TOPIC_CHARS_EN and len(topic.split()) <= MAX_TOPIC_WORDS_EN


def english_share(texts: list[str]) -> float:
    """Share of letters that are Latin in these turns (0 = all Korean)."""
    joined = "".join(texts)
    latin = len(_LATIN.findall(joined))
    hangul = len(HANGUL.findall(joined))
    return latin / (latin + hangul) if latin + hangul else 0.0


ENGLISH_MAJORITY = 0.5
LANGUAGE_TURNS = 6  # recent turns that decide the language of topics and reasons


def mostly_english(texts: list[str]) -> bool:
    """The recent conversation is mainly English: topics, analysis and reasons are then written in English (2026-11-22:
    the prompts' Korean rules and Korean examples won over 'write in the conversation's language')."""
    return english_share(texts[-LANGUAGE_TURNS:]) >= ENGLISH_MAJORITY
MAX_PERSONAL = 2
MAX_RESULTS = 3
REPEAT_WINDOW = 9  # recent suggestions a new one must differ from
W_REL, W_NAT, W_NOV, W_POT, W_PERSONAL = 0.40, 0.25, 0.20, 0.15, 0.15
DIVERSITY_PENALTY = 0.2
NATURALNESS = {"deepening": 0.9, "bridging": 0.75, "transition": 0.65}
WEAK_LINK_PENALTY = 0.15  # thematic bridge to a weakly supported interest
_FOREIGN = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u0e00-\u0e7f]")  # + Thai (seen in output)
DISCLOSURE_WORDS = ["유튜브", "youtube", "시청", "구독", "검색 기록", "검색기록", "좋아요", "알고리즘", "재생목록", "플레이리스트", "본 영상"]
FIRST_PERSON = {"내", "나의", "제", "저의", "내가", "제가", "나", "저"}  # whole words only ("주제" is not "제")
EXPERIENCE_VERBS = ["다녀온", "했던", "해본", "완주한", "참가했던", "가본", "타본", "먹어본"]  # matched without spaces
TYPE_LABELS = {"deepening": "심화", "bridging": "연결", "transition": "전환"}
CONNECTION_LABELS = {"exact": "직접 일치", "shared_entity": "같은 대상", "semantic": "관련 주제", "thematic_bridge": "주제 연결", "meaning": "의미 연결", "none": "맥락 없음"}


@dataclass
class Candidate:
    topic: str
    type: str
    interest_id: str = ""
    context_turns: list[int] = field(default_factory=list)
    reason: str = ""
    cited_turns: list[int] | None = None  # what the model cited, before invalid turn numbers are dropped (provenance)
    # filled by ranking
    link: InterestLink | None = None
    factors: dict[str, float] = field(default_factory=dict)
    score: float = 0.0
    rejected: str | None = None
    link_stripped: bool = False  # cited an interest that was not offered; kept as a conversation topic


def clean_topic(topic: str) -> str:
    """text.clean_topic, also rejecting Thai (seen in card topics)."""
    return text.clean_topic(topic, _FOREIGN)


def _private_strings(evidence: list[Evidence]) -> list[str]:
    out = []
    for e in evidence:
        if e.source_type != "search_history" and len(key(e.title)) >= 4:
            out.append(key(e.title))
        if e.channel_title and len(key(e.channel_title)) >= 3:
            out.append(key(e.channel_title))
    return out


def assumes_experience(topic: str) -> bool:
    words = topic.split()
    return any(w in FIRST_PERSON for w in words) or any(v in key(topic) for v in EXPERIENCE_VERBS)


def hard_filter(c: Candidate, links: dict[str, InterestLink], model: UserModel | None, private: list[str], n_turns: int,
                condition: str = "context_youtube", english_ok: bool = False) -> str | None:
    topic = c.topic
    if not format_ok(topic, english_ok):
        return "format"
    if sensitive_reason(topic):
        return "sensitive"
    low = topic.lower()
    if any(w in low for w in DISCLOSURE_WORDS):
        return "disclosure"
    k = key(topic)
    if any(p and (p in k or (len(k) >= 4 and k in p and len(k) >= 0.7 * len(p))) for p in private):
        return "disclosure"
    if c.interest_id:
        link = links.get(c.interest_id)
        interest = next((i for i in (model.interests if model else []) if i.interest_id == c.interest_id), None)
        if link is None or interest is None or interest.status != "active":
            # The model cited an interest it was not given. No personal data went into the prompt for it, so the
            # topic itself is still a conversation topic: drop the link, keep the candidate (and say so).
            c.interest_id = ""
            c.link_stripped = True
            return None
        c.link = link
        if key(topic) == key(interest.canonical_name):
            return "bare_interest"  # an interest label is not a topic to bring up
        if interest.engagement_type != "confirmed_participation" and assumes_experience(topic):
            return "experience"
    if c.cited_turns is None:
        c.cited_turns = list(c.context_turns)
    c.context_turns = sorted({t for t in c.context_turns if 1 <= t <= n_turns})
    return None


def said_text(turns: list) -> str:
    """Every turn, in the form retrieval._contains matches against (what people said is not private)."""
    joined = " ".join(t.text for t in turns)
    return norm_key(joined) + " " + joined.lower()


def names_private_interest(c: Candidate, links: list[InterestLink], model: UserModel | None, said: str) -> bool:
    """The topic contains the name (or a spelling) of an offered interest that is not shareable and that nobody said.
    Any candidate, linked or not: the model may use an offered name without citing its id."""
    if model is None or not links:
        return False
    topic = norm_key(c.topic) + " " + c.topic.lower()
    offered = {link.interest_id for link in links}
    for interest in model.interests:
        if interest.interest_id not in offered or interest.visibility == "shareable":
            continue
        names = [n for n in dict.fromkeys([interest.canonical_name, *interest.aliases, *aliases_of(interest.canonical_name)])
                 if len(norm_key(n)) >= 2]
        if any(_contains(n, said) for n in names):
            continue  # someone said it (in any spelling): naming it reveals nothing
        for n in names:
            if _contains(n, topic) and not _rest_words(c.topic, n):
                return True
    return False


# Words that add nothing to an interest name ("More about K-pop", "좋아하는 K-pop 이야기"): with only these left, the
# topic *is* the interest name.
FILLER_WORDS = {"이야기", "얘기", "관련", "관련된", "좋아하는", "요즘", "최근", "추천", "대해", "대한", "더", "그", "이", "취향",
                "about", "more", "the", "a", "an", "of", "on", "talk", "chat", "favorite", "favourite", "your", "my",
                "recent", "recommendations", "things", "stuff", "topics", "news", "and"}


def _rest_words(topic: str, name: str) -> list[str]:
    """Content words of the topic once the interest name is taken out ('여행지 아침 러닝' minus '러닝': 여행지, 아침)."""
    rest = re.sub(re.escape(name), " ", topic, flags=re.IGNORECASE)
    words = [w.strip("'\"‘’“”()?,.!·-") for w in rest.split()]
    return [w for w in words if len(w) >= 2 and w.lower() not in FILLER_WORDS
            and not any(w.endswith(j) and w[:-len(j)].lower() in FILLER_WORDS for j in ("에", "의", "를", "을"))]


FIT_FRESH_GAP = 3          # evidence at most this many turns back is current
FIT_CLOSE = 0.45           # topic vs the last two turns, cosine similarity (topics/semantic.py model)
FIT_MIN_SIMILARITY = 0.30  # same bar as a meaning link
FIT_MIN = 0.5
FIT_TURNS = 2


def topic_fit(candidates: list[Candidate], turns: list) -> dict[str, float] | None:
    """Similarity in meaning of each candidate topic to the last turns (the closer of: the last two turns, the last turn),
    or None when the embedding model is off (then only the age of the evidence counts)."""
    emb = semantic.get_embedder()
    if emb is None or not turns or not candidates:
        return None
    windows = list(dict.fromkeys([" ".join(t.text for t in turns[-FIT_TURNS:]), turns[-1].text]))
    topics = list(dict.fromkeys(clean_topic(c.topic) for c in candidates if clean_topic(c.topic)))
    if not topics:
        return {}
    try:
        sims = emb.encode(topics) @ emb.encode(windows).T
    except Exception:  # noqa: BLE001 - an embedding failure never blocks a round
        return None
    return {t: round(float(sims[i].max()), 3) for i, t in enumerate(topics)}


def flow_fit(c: Candidate, n_turns: int, sim: float | None) -> float:
    """How well a candidate fits where the talk is now. Interest cards: the turns their interest link matched; other
    cards: the turns the model cited. A conversation 'transition' is a new topic by design and is not checked."""
    if c.link is None and c.type == "transition":
        return 1.0
    evidence = c.link.matched_turns if c.link is not None else c.context_turns
    latest = max(evidence, default=0)
    if latest and n_turns - latest <= FIT_FRESH_GAP:
        return 1.0
    if sim is None:
        return 0.6  # cannot tell without the embedding model: kept
    return 1.0 if sim >= FIT_CLOSE else 0.7 if sim >= FIT_MIN_SIMILARITY else 0.3


def factors(c: Candidate, ctx: ConversationContext | None, history: list[str], n_turns: int, condition: str) -> dict[str, float]:
    if c.context_turns:
        relevance = 1.0 if max(c.context_turns) >= n_turns - 1 else 0.7
    else:
        relevance = 0.4
    naturalness = NATURALNESS.get(c.type, 0.6)
    support = reliability = 0.0
    if c.link is not None:
        support = round(c.link.confidence * c.link.strength, 3)
        reliability = 1.0 if c.link.confidence >= 0.6 else 0.6
        if c.link.connection_type == "thematic_bridge" and c.link.confidence < 0.6:
            naturalness = max(0.0, naturalness - WEAK_LINK_PENALTY)
    seen = [*(history[-REPEAT_WINDOW:]), *(ctx.recent_topics if ctx else [])]
    overlap = max((len(tokens(c.topic) & tokens(s)) / max(1, len(tokens(c.topic) | tokens(s))) for s in seen), default=0.0)
    novelty = round(1.0 - overlap, 3)
    potential = 0.6 if len(c.topic.split()) == 1 else 1.0  # a bare one-word topic opens less
    return {"relevance": relevance, "naturalness": naturalness, "novelty": novelty, "potential": potential,
            "support": support, "reliability": reliability}


def score(f: dict[str, float]) -> float:
    base = W_REL * f["relevance"] + W_NAT * f["naturalness"] + W_NOV * f["novelty"] + W_POT * f["potential"]
    return round(base + W_PERSONAL * f["support"] * f["reliability"], 3)


def rank(candidates: list[Candidate], *, links: list[InterestLink], model: UserModel | None, evidence: list[Evidence],
         ctx: ConversationContext | None, history: list[str], n_turns: int, condition: str,
         english_ok: bool = False, said: str | None = None, topic_fit: dict[str, float] | None = None,
         pair_state: str | None = None, common_ids: set[str] | None = None) -> tuple[list[Candidate], list[Candidate]]:
    """Returns (selected <= 3, all candidates with factors / rejection reasons). english_ok: the recent conversation is
    partly English, so English topics are allowed. said: said_text() of the conversation (names_interest); topic_fit:
    topic_fit() (off_flow); pair_state: chat/participants.pair_state (owner_limit); common_ids: offered interests A and
    B have in common (common-interest slot)."""
    by_id = {link.interest_id: link for link in links}
    private = _private_strings(evidence)
    recent = history[-REPEAT_WINDOW:]
    current = ctx.current_topic if ctx else None
    for c in candidates:
        c.topic = clean_topic(c.topic)
        if condition == "context_only":
            c.interest_id = ""
        c.rejected = hard_filter(c, by_id, model, private, n_turns, condition, english_ok)
        if c.rejected:
            continue
        if said is not None and names_private_interest(c, links, model, said):
            c.rejected = "names_interest"
            continue
        if any(similar(c.topic, h) for h in recent) or (current and similar(c.topic, current, 0.8)):
            c.rejected = "repeat"
            continue
        c.factors = factors(c, ctx, history, n_turns, condition)
        c.score = score(c.factors)
        if said is not None:  # the live pipeline (recommender.py); direct callers keep the earlier behaviour
            c.factors["fit"] = flow_fit(c, n_turns, (topic_fit or {}).get(c.topic) if topic_fit is not None else None)
            if c.factors["fit"] < FIT_MIN:
                c.rejected = "off_flow"
    alive = sorted([c for c in candidates if not c.rejected], key=lambda c: c.score, reverse=True)
    owner_of = lambda c: c.link.owner if c.link is not None else None  # noqa: E731
    picked: list[Candidate] = []
    while alive and len(picked) < MAX_RESULTS:
        for c in alive:
            penalty = 0.0
            for p in picked:
                if (c.interest_id and c.interest_id == p.interest_id) or similar(c.topic, p.topic, 0.5):
                    penalty = DIVERSITY_PENALTY
            c.factors["diversity_penalty"] = penalty
        alive.sort(key=lambda c: c.score - c.factors.get("diversity_penalty", 0.0), reverse=True)
        best = alive.pop(0)
        if any(similar(best.topic, p.topic, 0.6) for p in picked):
            best.rejected = "duplicate"
            continue
        if best.link is not None and any(p.link is not None and p.link.interest_id == best.link.interest_id for p in picked):
            best.rejected = "same_interest"  # one interest never fills a round (evaluation run 3, S6)
            continue
        if pair_state == "none" and owner_of(best) and any(owner_of(p) == owner_of(best) for p in picked):
            best.rejected = "owner_limit"  # nothing in common: one person's interests never take both interest cards
            continue
        if condition == "context_youtube" and best.link is not None and sum(1 for p in picked if p.link is not None) >= MAX_PERSONAL:
            best.rejected = "personal_limit"
            continue
        picked.append(best)
    for c in alive:
        if not c.rejected:
            c.rejected = "lower_rank"
    if common_ids and condition == "context_youtube":
        _common_slot(picked, candidates, common_ids)
    return picked, candidates


COMMON_SLOT_SPARE = ("lower_rank", "personal_limit")


def _common_slot(picked: list[Candidate], candidates: list[Candidate], common_ids: set[str]) -> None:
    is_common = lambda c: c.link is not None and c.link.interest_id in common_ids  # noqa: E731
    if any(is_common(p) for p in picked):
        return
    personal = [p for p in picked if p.link is not None]
    out = (min(personal, key=lambda p: p.score) if len(personal) >= MAX_PERSONAL
           else min(picked, key=lambda p: p.score) if len(picked) >= MAX_RESULTS else None)
    rest = [p for p in picked if p is not out]
    spare = sorted((c for c in candidates if is_common(c) and c.rejected in COMMON_SLOT_SPARE
                    and not any(similar(c.topic, p.topic, 0.6) for p in rest)), key=lambda c: c.score, reverse=True)
    if not spare:
        return
    best = spare[0]
    if out is not None:
        i = picked.index(out)
        picked[i] = best
        out.rejected = "common_slot"
    else:
        picked.append(best)
    best.rejected = None
    best.factors["common_slot"] = 1.0


def explanation(c: Candidate, ctx: ConversationContext | None, model: UserModel | None) -> str:
    """User-facing, built from stored data only (no model text, no titles)."""
    topic = ctx.current_topic if ctx else None
    if c.link is None:
        return f"지금 대화({topic})에서 이어지는 {TYPE_LABELS.get(c.type, '')} 주제" if topic else "지금 대화에서 이어지는 주제"
    interest = next((i for i in (model.interests if model else []) if i.interest_id == c.link.interest_id), None)
    n = interest.evidence_count if interest else 0
    ch = interest.confidence_breakdown.distinct_channels if interest and interest.confidence_breakdown else 0
    support = f"근거 {n}개" + (f", 채널 {ch}곳" if ch else "")
    whose = "내 YouTube 관심사"
    if c.link.owner:  # shared session: say whose interest it is and what kind of data it came from
        whose = f"{c.link.owner}의 YouTube 관심사"
    if c.link.connection_type == "none":
        return f"{whose} '{c.link.name}'({support})에서 고른 주제"
    how = c.link.bridge or CONNECTION_LABELS.get(c.link.connection_type, "")
    return f"{whose} '{c.link.name}'({support})와 지금 대화{f'({topic})' if topic else ''}의 연결: {how}"


def engagement_label(model: UserModel | None, interest_id: str) -> str | None:
    interest = next((i for i in (model.interests if model else []) if i.interest_id == interest_id), None)
    return ENGAGEMENT_LABELS.get(interest.engagement_type) if interest else None
