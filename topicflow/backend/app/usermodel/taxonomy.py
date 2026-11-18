"""Interest taxonomy, normalization, sensitive-topic hard filter and thematic bridges.

All tables are hand-written design values (docs/ARCHITECTURE.md §4). They are not learned or validated; they exist
so that categorization, merging and filtering are deterministic and explainable.
"""

import hashlib
import re
from typing import Literal

Category = Literal["hobbies_activities", "entertainment_media", "learning", "cultural", "lifestyle"]
CATEGORIES: tuple[Category, ...] = ("hobbies_activities", "entertainment_media", "learning", "cultural", "lifestyle")
CATEGORY_LABELS: dict[str, str] = {
    "hobbies_activities": "취미·활동",
    "entertainment_media": "엔터테인먼트·미디어",
    "learning": "학습",
    "cultural": "문화적 취향",
    "lifestyle": "라이프스타일",
}

EngagementType = Literal["content_consumption", "learning_exploration", "activity_interest", "confirmed_participation", "unknown"]
ENGAGEMENT_LABELS: dict[str, str] = {
    "content_consumption": "콘텐츠 소비",
    "learning_exploration": "학습·탐색",
    "activity_interest": "활동에 대한 관심",
    "confirmed_participation": "직접 참여 (사용자 확인)",
    "unknown": "알 수 없음",
}

_KEY = re.compile(r"[\s\W_]+")


def norm_key(text: str) -> str:
    return _KEY.sub("", text).lower()


# ---- normalization: surface forms -> canonical name (only true synonyms; related topics are NOT merged) ----
_ALIAS_GROUPS: dict[str, list[str]] = {
    "러닝": ["러닝", "달리기", "조깅", "running", "jogging", "run"],
    "마라톤": ["마라톤", "marathon", "하프마라톤"],
    "등산": ["등산", "하이킹", "hiking", "트레킹", "trekking"],
    "요리": ["요리", "cooking", "쿠킹", "레시피", "recipe"],
    "사진": ["사진", "사진촬영", "photography", "photo", "카메라"],
    "게임": ["게임", "gaming", "game", "비디오게임"],
    "헬스·피트니스": ["헬스", "피트니스", "fitness", "웨이트", "웨이트트레이닝", "workout", "운동루틴"],
    "그림": ["그림", "드로잉", "drawing", "일러스트", "illustration"],
    "케이팝": ["케이팝", "kpop", "k-pop", "아이돌"],
    "J-POP": ["jpop", "j-pop", "제이팝", "일본노래", "일본 노래"],
    "애니메이션": ["애니메이션", "애니", "anime", "아니메"],
    "한국 드라마": ["한국드라마", "kdrama", "k-drama", "케이드라마"],
    "여행": ["여행", "travel", "trip", "여행브이로그"],
    "일본 여행": ["일본여행", "japantravel", "도쿄여행", "오사카여행"],
    "프로그래밍": ["프로그래밍", "코딩", "programming", "coding"],
    "인공지능": ["인공지능", "ai", "머신러닝", "machinelearning", "딥러닝", "deeplearning", "llm"],
    "영어 공부": ["영어공부", "영어회화", "english", "englishstudy", "영어"],
    "패션": ["패션", "fashion", "코디", "옷"],
    "인테리어": ["인테리어", "interior", "interiordesign", "집꾸미기"],
    "독서": ["독서", "책", "reading", "books", "북튜브"],
    "음악": ["음악", "music", "노래", "음악감상", "음악 감상"],
    "영화": ["영화", "movie", "movies", "film"],
    "축구": ["축구", "soccer", "football", "풋볼"],
    "야구": ["야구", "baseball", "kbo"],
    "카페": ["카페", "cafe", "커피", "coffee"],
    "맛집": ["맛집", "맛집탐방", "먹방"],
}
ALIASES: dict[str, str] = {norm_key(a): canon for canon, forms in _ALIAS_GROUPS.items() for a in forms}


def canonical(name: str) -> str:
    """Canonical interest name for a label. Unknown labels keep their own (trimmed) form."""
    clean = re.sub(r"\s+", " ", name).strip()
    return ALIASES.get(norm_key(clean), clean)


def aliases_of(canon: str) -> list[str]:
    return list(_ALIAS_GROUPS.get(canon, []))


# ---- deterministic category seeds (used when the model gives none, and to validate its choice) ----
CATEGORY_SEEDS: dict[str, Category | tuple[Category, ...]] = {
    "러닝": "hobbies_activities", "마라톤": "hobbies_activities", "등산": "hobbies_activities",
    "요리": ("hobbies_activities", "lifestyle"), "사진": ("hobbies_activities", "learning"),
    "게임": ("hobbies_activities", "entertainment_media"), "헬스·피트니스": "hobbies_activities",
    "그림": "hobbies_activities", "케이팝": ("cultural", "entertainment_media"),
    "애니메이션": ("cultural", "entertainment_media"), "J-POP": ("cultural", "entertainment_media"), "한국 드라마": ("cultural", "entertainment_media"),
    "여행": "lifestyle", "일본 여행": ("lifestyle", "cultural"), "프로그래밍": "learning", "인공지능": "learning",
    "영어 공부": "learning", "패션": "lifestyle", "인테리어": "lifestyle", "독서": "lifestyle",
    "음악": "entertainment_media", "영화": "entertainment_media", "축구": ("entertainment_media", "hobbies_activities"),
    "야구": "entertainment_media", "카페": "lifestyle", "맛집": "lifestyle",
}


def seed_categories(canon: str) -> list[Category]:
    seed = CATEGORY_SEEDS.get(canon)
    if seed is None:
        return []
    return [seed] if isinstance(seed, str) else list(seed)


# ---- sensitive topics: hard filter (never stored as an interest, never recommended) ----
# Criterion B (conversational appropriateness) + no inference of sensitive identity. Substring match on norm_key.
SENSITIVE_TERMS: dict[str, list[str]] = {
    "health": ["우울증", "공황", "질병", "질환", "암투병", "다이어트약", "정신과", "치료후기", "투병", "탈모치료", "depression", "anxietydisorder", "diagnosis", "adhd"],
    "politics": ["정치", "대선", "총선", "정당", "국회의원", "탄핵", "진보정당", "보수정당", "politics", "election"],
    "religion": ["종교", "교회", "예배", "설교", "성경", "불교", "기도회", "religion", "church", "sermon", "bible"],
    "sexuality": ["성적지향", "섹스", "성인용", "19금", "lgbt", "sexuality", "nsfw"],
    "finance_personal": ["대출", "빚", "파산", "신용불량", "loan", "debt", "bankruptcy"],
    "relationships": ["이혼", "연애상담", "재회", "외도", "divorce", "breakup"],
    "identity_lifestage": ["임신", "육아", "난임", "결혼준비", "비건", "pregnancy", "parenting", "vegan"],
}


def sensitive_reason(text: str) -> str | None:
    """Category name of the first sensitive term contained in text, else None."""
    key = norm_key(text)
    for reason, terms in SENSITIVE_TERMS.items():
        if any(norm_key(t) in key for t in terms):
            return reason
    return None


# ---- engagement cues (title/query level) ----
LEARNING_CUES = ["강의", "강좌", "튜토리얼", "배우기", "공부", "입문", "기초", "하는법", "하는 법", "방법", "tutorial", "lecture", "course", "howto", "how to", "beginner", "explained"]
ACTIVITY_CUES = ["추천", "준비", "장비", "코스", "훈련", "루틴", "후기", "초보", "gear", "training", "routine", "tips"]


def has_cue(text: str, cues: list[str]) -> bool:
    key = norm_key(text)
    return any(norm_key(c) in key for c in cues)


def interest_id_for(name: str) -> str:
    """Stable id from the normalized name: the same interest keeps its id (and the person's answers) across rebuilds."""
    return "i_" + hashlib.sha1(norm_key(name).encode("utf-8")).hexdigest()[:8]


def engagement_for(categories: list[str], evidence: list) -> str:
    """How the interest shows up in the records (title cues). Never 'confirmed_participation': only the person can
    confirm that."""
    if not evidence:
        return "unknown"
    if all(e.source_type == "subscription" for e in evidence):
        return "unknown"  # a channel subscription alone says little about how the topic is engaged with
    learning = sum(1 for e in evidence if has_cue(e.title, LEARNING_CUES))
    activity = sum(1 for e in evidence if has_cue(e.title, ACTIVITY_CUES))
    if learning / len(evidence) >= 0.3 or (categories and categories[0] == "learning"):  # primary category
        return "learning_exploration"
    if "hobbies_activities" in categories and activity / len(evidence) >= 0.2:
        return "activity_interest"
    return "content_consumption"


# ---- thematic bridges between conversation domains and interest domains ----
# (conversation domain, interest domain) -> connection description. Domains are canonical names or categories.
# A bridge says the link is commonly natural; ranking still decides whether to use it.
BRIDGES: dict[tuple[str, str], str] = {
    ("여행", "사진"): "여행지에서 사진 찍기",
    ("여행", "러닝"): "여행지에서 달리기",
    ("여행", "맛집"): "여행지 음식",
    ("여행", "카페"): "여행지 카페",
    ("여행", "등산"): "여행지 자연·산책 코스",
    ("일본 여행", "애니메이션"): "작품 배경지·관련 장소",
    ("일본 여행", "사진"): "여행지에서 사진 찍기",
    ("일본 여행", "러닝"): "여행지에서 달리기",
    ("일본 여행", "맛집"): "현지 음식",
    ("요리", "맛집"): "음식 취향",
    ("운동", "러닝"): "운동 습관",
    ("운동", "헬스·피트니스"): "운동 루틴",
    ("음악", "케이팝"): "좋아하는 음악",
    ("영화", "한국 드라마"): "좋아하는 작품",
    ("영화", "애니메이션"): "좋아하는 작품",
    ("공부", "영어 공부"): "공부 방법",
    ("공부", "프로그래밍"): "배우고 있는 것",
    ("주말", "등산"): "주말 활동",
    ("주말", "러닝"): "주말 활동",
    ("주말", "카페"): "주말에 가는 곳",
    # exam period -> quick meals (proposal example: "what do you cook when you're busy studying?")
    ("시험 기간", "요리"): "시험 기간 간단한 끼니",
}

# conversation words that indicate a domain (substring on norm_key of the recent turns)
DOMAIN_CUES: dict[str, list[str]] = {
    "여행": ["여행", "휴가", "비행기", "숙소", "호텔", "관광", "travel", "trip"],
    "일본 여행": ["일본", "도쿄", "오사카", "교토", "후쿠오카", "삿포로", "오키나와"],
    "운동": ["운동", "헬스", "체력", "건강관리"],
    "요리": ["요리", "레시피", "밥해", "집밥"],
    "음악": ["음악", "노래", "콘서트", "공연"],
    "영화": ["영화", "드라마", "넷플릭스", "시리즈"],
    "공부": ["공부", "수업", "시험", "강의", "배우"],
    "주말": ["주말", "쉬는날", "휴일"],
    "시험 기간": ["시험기간", "중간고사", "기말고사", "벼락치기", "시험공부"],
}
