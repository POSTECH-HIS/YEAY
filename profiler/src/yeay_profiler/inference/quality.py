"""Deterministic checks on interest names, used both to filter LLM output and
to score prompt variants during tuning.

A name is *generic* when every word in it is a category word or a filler word
("게임 콘텐츠", "예능/오락 프로그램", "영화 감상"): such names are useless as
conversation topics. Names with any specific word ("리그 오브 레전드",
"먹방 유튜버", "마블 영화") pass.
"""
from __future__ import annotations

import re

from yeay_profiler.inference.schema import CATEGORIES

FILLER = {
    "콘텐츠", "컨텐츠", "시청", "프로그램", "분석", "영상", "유튜버", "유튜브", "크리에이터", "리뷰", "팬덤", "활동",
    "관련", "및", "쇼", "오락", "감상", "정보", "취미", "채널", "방송", "다양한", "관심", "문화", "엔터", "토크",
    "이야기", "소식", "뉴스", "스타일", "실용", "팁", "추천", "모음", "클립", "하이라이트", "시리즈", "장르",
    "인물", "인터뷰", "연예인", "아티스트", "스타", "유머", "재미", "웃긴", "일반", "기타", "잡담", "온라인", "블로그",
    "애완동물", "의학", "경기", "역사", "예술", "창작", "레시피", "아이돌", "k-pop", "kpop", "케이팝", "드라마",
    "영화", "애니", "애니메이션", "예능", "게임", "음악", "요리", "먹방",
    "k", "pop", "루틴", "라이브", "비디오", "플레이리스트", "해설", "가수", "무대", "제작", "명장면", "비하인드",
    "스토리", "재미있는", "라이프", "인플루언서", "댄스", "감상회", "루트", "캐치", "유닛", "도구", "사용",
    "레전드", "배우", "기법", "트렌드", "브이로그", "동물", "모먼트", "근황", "명곡", "커버", "ost", "팬메이드", "유쾌한", "랭킹", "팬",
}
CATEGORY_WORDS = {w for c in CATEGORIES for w in re.split(r"[/\s]+", c.lower()) if w}
GENERIC_WORDS = FILLER | CATEGORY_WORDS

_SPLIT = re.compile(r"[\s/·,&()\[\]+-]+|및")


def name_words(name: str) -> list[str]:
    return [w for w in _SPLIT.split(name.lower()) if w]


def is_generic(name: str) -> bool:
    words = name_words(name)
    return not words or all(w in GENERIC_WORDS for w in words)


def norm_name(name: str) -> str:
    """Key for treating 'OO', 'OO 팬', 'OO 팬덤 활동' as the same interest."""
    words = [w for w in name_words(name) if w not in {"팬", "팬덤", "활동", "콘텐츠", "시청", "관련", "영상"}]
    return "".join(words) or re.sub(r"\s+", "", name.lower())


def grounding(name: str, evidence_texts: list[str]) -> float | None:
    """Share of evidence items whose text mentions a specific word of the name.
    A cheap lexical proxy for 'is this evidence actually about this interest'.
    None for generic names (nothing specific to look for)."""
    keys = [w for w in name_words(name) if w not in GENERIC_WORDS and len(w) >= 2]
    if not keys or not evidence_texts:
        return None
    hits = sum(any(k in t.lower().replace(" ", "") for k in keys) for t in evidence_texts)
    return hits / len(evidence_texts)
