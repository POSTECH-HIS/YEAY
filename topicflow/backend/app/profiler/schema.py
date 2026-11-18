"""Schemas for stage 3.

LLM output (`LLMInterest`) references evidence only by short IDs we assign
(c12, v40, a3). We then map IDs back to the real titles/channels in code, so
evidence shown to the participant can never be hallucinated text.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Category = Literal[
    "음악",
    "게임",
    "예능/엔터테인먼트",
    "드라마/영화/애니메이션",
    "음식/요리",
    "여행/장소",
    "스포츠/운동",
    "뷰티/패션",
    "학습/교육",
    "기술/IT",
    "과학/지식",
    "시사/사회",
    "경제/재테크",
    "일상/라이프스타일",
    "동물/반려동물",
    "예술/창작/취미",
    "건강/웰빙",
    "인물/크리에이터",
    "기타",
]
CATEGORIES: tuple[str, ...] = Category.__args__  # type: ignore[attr-defined]
# ^ fine-grained labels: what the LLM classifies into. They are shown as the
#   interest's sub_category; the top-level category below is derived in code.

# Top-level taxonomy agreed for YEAY (the conversation-topic module groups by it).
TopCategory = Literal[
    "Hobbies & Activities",   # things the person does / follows as a hobby
    "Entertainment & Media",  # media they consume: specific YouTubers, shows, artists
    "Learning Interests",     # topics they study by choice
    "Cultural Affinities",    # culture / genre leanings: K-pop, 애니, 미드
    "Lifestyle",              # travel, fashion, food, wellbeing, home
]
TOP_CATEGORIES: tuple[str, ...] = TopCategory.__args__  # type: ignore[attr-defined]
TOP_CATEGORY_KO = {
    "Hobbies & Activities": "취미·활동",
    "Entertainment & Media": "즐겨 보는 콘텐츠",
    "Learning Interests": "배우고 싶은 주제",
    "Cultural Affinities": "문화·장르 취향",
    "Lifestyle": "라이프스타일",
}
# Fine label -> top category. Cultural Affinities is never assigned per item:
# it is built by rolling up items that share a culture (see inference/culture.py),
# or from music genre/era tastes.
TOP_OF: dict[str, str] = {
    "음악": "Entertainment & Media",
    "예능/엔터테인먼트": "Entertainment & Media",
    "드라마/영화/애니메이션": "Entertainment & Media",
    "인물/크리에이터": "Entertainment & Media",
    "기타": "Entertainment & Media",
    "게임": "Hobbies & Activities",
    "스포츠/운동": "Hobbies & Activities",
    "예술/창작/취미": "Hobbies & Activities",
    "동물/반려동물": "Hobbies & Activities",
    "학습/교육": "Learning Interests",
    "기술/IT": "Learning Interests",
    "과학/지식": "Learning Interests",
    "경제/재테크": "Learning Interests",
    "시사/사회": "Learning Interests",
    "여행/장소": "Lifestyle",
    "음식/요리": "Lifestyle",
    "뷰티/패션": "Lifestyle",
    "일상/라이프스타일": "Lifestyle",
    "건강/웰빙": "Lifestyle",
}
assert set(TOP_OF) == set(CATEGORIES)

# Culture / genre sphere of a media interest. "해당 없음" first: under constrained
# decoding the 8B model drifts to an enum's first option, so drift lands harmlessly.
# Labels are deliberately dissimilar: with "J-pop·일본 대중문화" next to "미드·할리우드"
# the model tagged 스파이더맨 as J-pop right after writing "마블 영화" in its reason.
Culture = Literal[
    "해당 없음", "K-pop", "한국 드라마·예능", "애니메이션·만화", "일본 대중문화(J-pop·일드)",
    "할리우드·미국 드라마", "팝송(영미권 음악)", "중화권 대중문화",
]
CULTURES: tuple[str, ...] = Culture.__args__  # type: ignore[attr-defined]

Confidence = Literal["low", "medium", "high"]
Source = Literal["youtube", "youtube_music", "mixed"]  # mixed: Cultural Affinities roll-up over both


# ---------- what the LLM returns ----------

class LLMInterest(BaseModel):
    name: str = Field(description="짧은 한국어 관심사 이름 (2~15자). 예: '홈쿠킹', '리그 오브 레전드', '2000년대 K-pop'")
    category: Category
    description: str = Field(description="이 사용자가 이 주제에 어떤 식으로 관심을 보이는지 한 문장")
    rationale: str = Field(description="근거 항목들이 왜 이 관심사를 뒷받침하는지 1~2문장")
    evidence_ids: list[str] = Field(description="입력 목록의 ID (예: c3, v17, a5). 3~8개, 가장 강한 근거부터")
    confidence: Confidence


class LLMInterestList(BaseModel):
    interests: list[LLMInterest]


class LLMCandidate(BaseModel):
    """Lightweight output for the per-chunk step of chunked inference (small/local models):
    no prose fields, so generation stays short."""

    name: str
    category: Category
    evidence_ids: list[str]


class LLMCandidateList(BaseModel):
    interests: list[LLMCandidate]


class LLMDescription(BaseModel):
    """Per-interest prose, written in a short separate call (chunked mode)."""

    description: str = Field(description="이 사람이 이 주제의 어떤 면을 즐겨 보는지 2문장")
    rationale: str = Field(description="근거 항목들이 왜 이 관심사를 뒷받침하는지 2~3문장")


class LLMCategory(BaseModel):
    """Per-interest category, decided in its own call (chunked mode) with a
    category guide, instead of trusting the candidate step's quick guess."""

    reason: str = Field(description="이 관심사가 무엇에 관한 것인지 한 문장 (카테고리를 고르기 전에 쓴다)")
    category: Category


# '인물/크리에이터' is the 8B model's catch-all for anything about a person: it wrote
# "제니는 블랙핑크의 멤버" and still filed her there. So when it picks that category, a
# second narrow question decides. Asking this inside the category call instead made
# things worse (the extra field skewed the category itself). There is deliberately no
# "other" option: the model escaped to it even for idol members it had just named.
PersonKind = Literal["유튜버/스트리머/방송인", "가수 또는 아이돌(그룹 멤버 포함)",
                     "배우 또는 영화·드라마 캐릭터", "게임 또는 게임 캐릭터"]
PERSON_CATCH_ALL = "유튜버/스트리머/방송인"
PERSON_KIND_CATEGORY: dict[str, str] = {
    "유튜버/스트리머/방송인": "인물/크리에이터",
    "가수 또는 아이돌(그룹 멤버 포함)": "음악",
    "배우 또는 영화·드라마 캐릭터": "드라마/영화/애니메이션",
    "게임 또는 게임 캐릭터": "게임",
}


class LLMPersonKind(BaseModel):
    reason: str = Field(description="이 대상이 누구(무엇)인지 한 문장")
    kind: PersonKind


class LLMCulture(BaseModel):
    reason: str = Field(description="이 대상이 어느 나라·문화권의 어떤 장르인지 한 문장")
    culture: Culture


class LLMAliases(BaseModel):
    names: list[str] = Field(description="같은 대상을 가리키는 다른 표기 (한글·영문·원어 표기, 널리 쓰는 약칭). 없으면 빈 목록")


class LLMTopicSupport(BaseModel):
    """App addition (2026-11-18): does the evidence show a *topic* interest whose name its titles do not contain?"""

    reason: str = Field(description="근거 항목들이 무엇에 관한 것인지 한 문장")
    # harmless option first: small models drift toward the first enum value
    verdict: Literal["근거 부족", "근거 있음"]


class LLMSameEntity(BaseModel):
    reason: str = Field(description="두 이름이 각각 누구·무엇을 가리키는지 한 문장")
    # harmless option first: small models drift toward the first enum value
    verdict: Literal["다른 대상", "같은 대상"]


# ---------- what the app works with after validation ----------

class Evidence(BaseModel):
    ref_id: str  # c3 / v17 / a5 (l4 / s2: account-connection records, see inputs.add_explicit)
    kind: Literal["channel", "video", "artist", "liked", "saved", "subscription"]
    label: str  # channel name, video title, or artist name
    detail: str | None = None  # e.g. channel of a video, sample titles of a channel
    url: str | None = None
    plays: int
    active_days: int
    source_key: str | None = None  # stored record id of an account-connection item


class Interest(BaseModel):
    id: str
    name: str
    category: TopCategory
    sub_category: str  # fine label (CATEGORIES), or the genre for Cultural Affinities
    culture: str | None = None  # culture sphere of a media interest (CULTURES), None if none
    member_ids: list[str] = Field(default_factory=list)  # Cultural Affinities roll-up: the interests it groups
    aliases: list[str] = Field(default_factory=list)  # other spellings merged into this one ('IU' for '아이유')
    source: Source
    description: str
    rationale: str
    confidence: Confidence
    evidence: list[Evidence]
    support_days: int  # sum of evidence active_days: deterministic strength signal
    dropped_evidence_ids: list[str] = Field(default_factory=list)  # IDs the LLM cited that don't exist
    quality: dict = Field(default_factory=dict)  # assess.py: what the label rests on (sources, days, flags)
