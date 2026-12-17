"""Top-level taxonomy and Cultural Affinities.

Every interest gets a top category from its fine label (schema.TOP_OF), except
Cultural Affinities, which describes a leaning rather than one item: it is built
here by rolling up media interests that share a culture sphere ('에스파', '제니',
'리센느' -> 'K-pop'). The individual items stay in Entertainment & Media, so the
participant can keep the broad affinity and hide a specific idol, or vice versa.
Music genre/era tastes from the music track ('2010년대 K-pop 걸그룹') are already
leanings, so they go to Cultural Affinities directly.
"""
from __future__ import annotations

import re
from typing import Callable

from .quality import norm_name
from .schema import TOP_OF, Evidence, Interest

MIN_MEMBERS = 2  # one idol is a media interest; two or more make a leaning
EVIDENCE_PER_MEMBER = 2
MAX_EVIDENCE = 8
NO_CULTURE = "해당 없음"
# culture label -> name of the rolled-up interest
ROLLUP_NAME = {
    "K-pop": "K-pop",
    "한국 드라마·예능": "한국 드라마·예능",
    "애니메이션·만화": "애니메이션·만화",
    "일본 대중문화(J-pop·일드)": "일본 대중문화",
    "할리우드·미국 드라마": "할리우드 영화·미드",
    "팝송(영미권 음악)": "팝송",
    "중화권 대중문화": "중화권 대중문화",
}


# a music interest (a singer, a group) belongs to the music side of its culture sphere
MUSIC_CULTURE = {"한국 드라마·예능": "K-pop", "할리우드·미국 드라마": "팝송(영미권 음악)"}


# A Japanese / Chinese-sphere tag needs some sign of that sphere in the evidence. 8B tags
# Korean reality-show cast as J-pop (a 연애 리얼리티 cast member -> 일본 대중문화) from the name alone.
FOREIGN_MARKERS = {
    "일본 대중문화(J-pop·일드)": re.compile(r"[\u3040-\u30ff]|일본|일드|j-?pop|제이팝|도쿄|오사카", re.I),
    "중화권 대중문화": re.compile(r"[\u4e00-\u9fff]|중국|대만|홍콩|중드|c-?pop", re.I),
}


def check_culture(i: Interest, culture: str) -> str:
    """Correct culture tags that contradict the interest itself (rules, not another LLM call)."""
    if i.sub_category == "음악":
        culture = MUSIC_CULTURE.get(culture, culture)  # a singer is K-pop, not 한국 예능
    marker = FOREIGN_MARKERS.get(culture)
    if marker and not any(marker.search(f"{i.name} {e.label} {e.detail or ''}") for e in i.evidence):
        culture = "K-pop" if i.sub_category == "음악" else "한국 드라마·예능"  # Korean-only evidence
    return culture


def is_artist_interest(i: Interest) -> bool:
    """Music track: an artist interest is named after (one of) its evidence artists;
    a taste interest ('2010년대 K-pop 걸그룹') is not."""
    key = norm_name(i.name)
    return any(e.kind == "artist" and norm_name(e.label) == key for e in i.evidence)


def assign_top(i: Interest, fine: str) -> Interest:
    if i.source == "youtube_music":
        if is_artist_interest(i):
            return i.model_copy(update={"category": "Entertainment & Media", "sub_category": "음악"})
        return i.model_copy(update={"category": "Cultural Affinities", "sub_category": "음악 장르·시대"})
    return i.model_copy(update={"category": TOP_OF.get(fine, "Entertainment & Media"), "sub_category": fine})


def needs_culture(i: Interest) -> bool:
    return i.category == "Entertainment & Media"


def roll_up(
    interests: list[Interest],
    describe: Callable[[str, str, list[str]], tuple[str, str]],
    id_prefix: str = "c",
) -> list[Interest]:
    """Cultural Affinities interests from media interests sharing a culture tag.
    describe(name, sub_category, evidence_lines) -> (description, rationale)."""
    groups: dict[str, list[Interest]] = {}
    for i in interests:
        if i.culture and i.culture != NO_CULTURE and needs_culture(i):
            groups.setdefault(i.culture, []).append(i)

    out = []
    ranked = sorted(groups.items(), key=lambda kv: -sum(m.support_days for m in kv[1]))
    for n, (culture, members) in enumerate(ranked, 1):
        if len(members) < MIN_MEMBERS:
            continue
        members = sorted(members, key=lambda m: -m.support_days)
        evidence: list[Evidence] = []
        seen = set()
        for m in members:
            for e in m.evidence[:EVIDENCE_PER_MEMBER]:
                if (e.kind, e.label) not in seen:
                    seen.add((e.kind, e.label))
                    evidence.append(e)
        evidence = evidence[:MAX_EVIDENCE]
        lines = [f"- 관심사 '{m.name}' ({m.support_days}일): " + ", ".join(e.label[:30] for e in m.evidence[:3])
                 for m in members]
        name = ROLLUP_NAME.get(culture, culture)
        desc, rationale = describe(name, culture, lines)
        sources = {m.source for m in members}
        out.append(Interest(
            id=f"{id_prefix}{n}",
            name=name,
            category="Cultural Affinities",
            sub_category=culture,
            culture=culture,
            member_ids=[m.id for m in members],
            source=sources.pop() if len(sources) == 1 else "mixed",
            description=desc,
            rationale=rationale,
            confidence="high" if len(members) >= 4 else "medium",
            evidence=evidence,
            support_days=sum(m.support_days for m in members),
        ))
    return out


def nest_tastes(interests: list[Interest], rollups: list[Interest]) -> list[Interest]:
    """A music taste ('2010년대 K-pop 걸그룹': artists of one era/genre, already a Cultural Affinity) whose artists
    mostly belong to a culture roll-up ('K-pop') is a narrower leaning inside it: it becomes one of the roll-up's
    members, so the hierarchy is explicit (includes, map edge) instead of reading as a duplicate. Both stay, in the
    same category; nothing is merged and no evidence moves (app addition 2026-11-19, real sample 2).
    Rule: >= 2 shared artists and at least half of the taste's artists; the roll-up sharing the most wins."""
    out = []
    for r in rollups:
        out.append(r)
    for t in interests:
        if t.category != "Cultural Affinities" or t.sub_category != "음악 장르·시대" or not t.member_ids:
            continue
        mine = set(t.member_ids)
        best, shared = None, 0
        for n, r in enumerate(out):
            k = len(mine & set(r.member_ids))
            if k > shared:
                best, shared = n, k
        if best is not None and shared >= 2 and 2 * shared >= len(mine) and t.id not in out[best].member_ids:
            out[best] = out[best].model_copy(update={"member_ids": [*out[best].member_ids, t.id]})
    return out
