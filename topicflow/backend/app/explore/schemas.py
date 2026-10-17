"""Social Cue Representation Explorer: data contracts (researcher-driven exploration, not live intervention).

Stage 1 (LLMSuggestions): up to three grounded *social actions* the assisted user could take at the selected turn
(a direction for what to do, not a script to read and not a bare topic keyword).
Stage 2 (LLMRepresentations): ONE fixed, selected social action transformed into every format in a single call,
so the formats cannot drift into different suggestions. Formats that cannot express the action faithfully say
so (`applicable=false` + limitation) instead of changing its meaning.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

PROMPT_VERSION = "explore-v5"

# Provisional categories (not an exhaustive taxonomy); "other" keeps the model from forcing a fit. v5 added
# show_interest and collaboration_opportunity for academic and professional conversations.
SocialCategory = Literal[
    "follow_up_question", "show_interest", "shared_interest", "empathetic_acknowledgment", "self_disclosure",
    "topic_transition", "clarification", "repair", "boundary_respecting", "collaboration_opportunity", "other",
]

# Fixed icon vocabulary: id -> (Korean gloss for the prompt, tags for the deterministic topic check, action class).
# The frontend maps every id to a local lucide-react icon (frontend/src/explore/icons.tsx).
ICONS: dict[str, tuple[str, tuple[str, ...], str | None]] = {
    "question": ("질문하기", ("질문", "물어", "궁금"), "ask"),
    "speech": ("말하기·대화", ("대화", "이야기", "말"), None),
    "listen": ("귀 기울여 듣기", ("듣", "경청"), "empathy"),
    "empathy": ("공감·마음", ("공감", "마음", "이해"), "empathy"),
    "support": ("배려·지지", ("배려", "지지", "응원"), "empathy"),
    "smile": ("웃음·즐거움", ("웃", "즐거", "재미"), None),
    "laugh": ("크게 웃음·농담", ("농담", "웃음"), None),
    "thumbs_up": ("동의·칭찬", ("동의", "칭찬", "좋"), None),
    "share": ("내 이야기 나누기", ("나누", "공유", "내 이야기"), "disclose"),
    "connect": ("공통점·연결", ("공통", "같이", "함께", "겹"), "connect"),
    "people": ("두 사람·우리", ("우리", "같이", "함께"), "connect"),
    "person": ("한 사람", ("혼자", "사람"), None),
    "transition": ("주제 바꾸기", ("전환", "넘어", "다음 주제"), "transition"),
    "next": ("다음으로 이어가기", ("다음", "이어"), "transition"),
    "clarify": ("확인·되묻기", ("확인", "무슨 뜻", "정확"), "clarify"),
    "repair": ("수습·다시 시도", ("수습", "다시", "괜찮"), "repair"),
    "refresh": ("분위기 전환·다시", ("분위기", "다시"), "repair"),
    "boundary": ("존중·선 지키기", ("존중", "부담", "원하지"), "boundary"),
    "pause": ("잠시 멈춤·여유", ("멈", "여유", "천천히"), "boundary"),
    "idea": ("아이디어·제안", ("제안", "아이디어"), None),
    "plan": ("약속·다음 만남", ("약속", "다음에", "계획"), None),
    "sparkle": ("특별함·설렘", ("특별", "설렘"), None),
    "food": ("음식·식사", ("음식", "식사", "먹", "맛집", "식당", "고깃집"), None),
    "pasta": ("파스타·양식", ("파스타", "이탈리안", "양식"), None),
    "spicy": ("매운 음식", ("매운", "맵", "떡볶이"), None),
    "dessert": ("디저트·케이크", ("디저트", "케이크", "단 거"), None),
    "cafe": ("카페·커피", ("카페", "커피"), None),
    "cooking": ("요리", ("요리",), None),
    "running": ("러닝·운동", ("러닝", "달리", "뛰", "운동"), None),
    "travel": ("여행", ("여행", "여행지"), None),
    "place": ("장소·지역", ("부산", "장소", "지역", "근처"), None),
    "sea": ("바다", ("바다", "해변"), None),
    "mountain": ("산·등산", ("산", "등산"), None),
    "sun": ("아침·햇살", ("아침", "햇살", "날씨"), None),
    "night": ("밤·저녁", ("밤", "저녁"), None),
    "work": ("일·회사", ("일", "회사", "마감", "업무"), None),
    "study": ("공부·학교", ("공부", "학교", "전공"), None),
    "book": ("책·독서", ("책", "독서"), None),
    "music": ("음악", ("음악", "노래"), None),
    "movie": ("영화", ("영화",), None),
    "photo": ("사진", ("사진",), None),
    "game": ("게임", ("게임",), None),
    "pet": ("반려동물", ("강아지", "고양이", "반려"), None),
    "shopping": ("쇼핑", ("쇼핑",), None),
    "calendar": ("날짜·일정", ("일정", "주말", "날짜"), None),
    # v5: actions and topics of academic / professional conversations
    "interest": ("관심 보이기", ("관심", "흥미"), "interest"),
    "collaborate": ("협업·함께 일하기", ("협업", "같이 연구", "함께 연구", "공동"), "collaborate"),
    "research": ("연구·실험", ("연구", "실험"), None),
    "paper": ("논문·자료", ("논문", "자료", "문서"), None),
    "presentation": ("발표·포스터", ("발표", "포스터"), None),
    "data": ("데이터·결과·지표", ("데이터", "결과", "지표", "측정"), None),
    "concern": ("우려·위험", ("우려", "위험", "걱정", "한계"), None),
    "robot": ("로봇·AI 모델", ("로봇", "AI", "모델"), None),
    "medical": ("의료·환자", ("의료", "환자", "임상", "의료진"), None),
}
IconId = Literal[tuple(ICONS)]  # type: ignore[valid-type]

# Category -> action class of icons that can carry it, and words that show the action type in text.
ACTION_ICON_CLASS: dict[str, set[str]] = {
    "follow_up_question": {"ask"}, "clarification": {"clarify", "ask"}, "empathetic_acknowledgment": {"empathy"},
    "show_interest": {"interest", "ask"}, "collaboration_opportunity": {"collaborate", "connect"},
    "shared_interest": {"connect"}, "self_disclosure": {"disclose"}, "topic_transition": {"transition"},
    "repair": {"repair"}, "boundary_respecting": {"boundary"}, "other": set(),
}
ACTION_WORDS: dict[str, tuple[str, ...]] = {
    "follow_up_question": ("?", "물어", "질문", "궁금", "여쭤", "묻"),
    "show_interest": ("관심", "흥미", "궁금", "물어", "묻"),
    "collaboration_opportunity": ("협업", "함께", "같이", "공동", "연결", "공유"),
    "clarification": ("확인", "되묻", "무슨 뜻", "정확히", "?"),
    "empathetic_acknowledgment": ("공감", "이해", "마음", "그랬", "알아주", "맞장구"),
    "shared_interest": ("같이", "함께", "공통", "저도", "나도", "겹", "둘 다"),
    "self_disclosure": ("나누", "제 경험", "내 경험", "자신의", "이야기해", "털어"),
    "topic_transition": ("넘어", "바꿔", "다음 주제", "이어가", "전환"),
    "repair": ("괜찮", "수습", "다시", "부드럽게"),
    "boundary_respecting": ("존중", "편하게", "부담", "원하지", "맞춰", "선택"),
    "other": (),
}


# ---------------------------------------------------------------- stage 1


class LLMSuggestion(BaseModel):
    action: str = Field(min_length=6, max_length=160)  # what the user could do, described for the researcher
    category: SocialCategory
    key_terms: list[str] = Field(max_length=3)  # conversation concepts the action is about (for fidelity checks)
    evidence_utterance_ids: list[str] = Field(min_length=1, max_length=5)
    rationale: str = Field(max_length=120)  # one short sentence, not a chain of thought


class LLMSuggestions(BaseModel):
    suggestions: list[LLMSuggestion] = Field(max_length=3)


# ---------------------------------------------------------------- stage 2


class LLMIcon(BaseModel):
    icons: list[IconId] = Field(min_length=1, max_length=3)  # type: ignore[valid-type]
    label: str = Field(max_length=16)  # optional short label for the icon-plus-text variant ("" = none)
    limitation: str = Field(max_length=120)  # what the icons cannot convey ("" = none)


class DiagramNode(BaseModel):
    id: str = Field(min_length=1, max_length=8)
    label: str = Field(min_length=1, max_length=24)
    role: Literal["user", "partner", "concept", "action"]


class DiagramEdge(BaseModel):
    source: str = Field(max_length=8)
    target: str = Field(max_length=8)
    label: str = Field(max_length=12)


class LLMDiagram(BaseModel):
    applicable: bool
    nodes: list[DiagramNode] = Field(max_length=5)
    edges: list[DiagramEdge] = Field(max_length=6)
    limitation: str = Field(max_length=120)


class LLMPictorial(BaseModel):
    applicable: bool
    actor: Literal["user", "partner", "both"]  # who acts in the scene
    bubble: Literal["question", "statement", "empathy", "share", "suggestion", "pause", "none"]
    icons: list[IconId] = Field(max_length=3)  # type: ignore[valid-type]
    mood: Literal["neutral", "warm", "curious", "careful"]
    limitation: str = Field(max_length=120)


class LLMRepresentations(BaseModel):
    keyword: str = Field(min_length=1, max_length=40)
    short_text: str = Field(min_length=1, max_length=80)
    full_sentence: str = Field(min_length=1, max_length=180)
    icon: LLMIcon
    diagram: LLMDiagram
    pictorial: LLMPictorial


SUGGESTIONS_SCHEMA = LLMSuggestions.model_json_schema()
REPRESENTATIONS_SCHEMA = LLMRepresentations.model_json_schema()


# ---------------------------------------------------------------- API bodies


class SuggestionIn(BaseModel):
    """A stage-1 candidate sent back by the client to be represented (re-validated server-side)."""

    model_config = ConfigDict(extra="ignore")

    action: str = Field(min_length=6, max_length=160)
    category: SocialCategory
    key_terms: list[str] = Field(default_factory=list, max_length=3)
    evidence_utterance_ids: list[str] = Field(min_length=1, max_length=5)
    rationale: str = Field(default="", max_length=120)


class SuggestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    script: str = Field(pattern=r"^[0-9a-f]{16}$")  # script id returned by /parse or /scripts/{name}
    turn: int = Field(ge=1, le=2000)  # 1-based index of the last utterance the model may see
    assisted_speaker: Literal["A", "B"] = "A"


class RepresentRequest(SuggestRequest):
    suggestion: SuggestionIn


class ParseRequest(BaseModel):
    """Uploaded file contents or pasted text (the browser reads the file; nothing is stored)."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=64 * 1024)  # byte limit checked by the parser
    name: str = Field(default="pasted", max_length=120)  # display only, sanitized
    format: Literal["auto", "txt", "json", "csv"] = "auto"
    source: Literal["upload", "paste"] = "paste"


class EvolutionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    script: str = Field(pattern=r"^[0-9a-f]{16}$")
    turn: int = Field(ge=0, le=2000)  # state after this turn (0 = before the first utterance)


class ConditionSuggestRequest(SuggestRequest):
    # current_turn: last utterance only / window: the existing request (recent turns) / evolution: window + state
    condition: Literal["current_turn", "window", "evolution"] = "evolution"
