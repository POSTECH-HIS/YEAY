// Cue representation design space (exploratory taxonomy, cue-taxonomy-v1). Formats differ in WHAT kind of information
// they carry (a concept, an action, a relation, the start of an utterance, a ready-made utterance), how they are used
// (glance, expand) and how they behave over time — not only in length. Every dimension here is a categorical DESIGN
// description written by the researchers, not a measurement: there are no usability, agency or cognitive-load scores.
// Measured properties (characters, elements) come from the generated result itself (`complexity`).

import type { AnyFormatKey } from './types.ts'

export const TAXONOMY_VERSION = 'cue-taxonomy-v1'

export type Family = 'information' | 'linguistic' | 'visual' | 'interaction' | 'temporal'

export interface FormatDesign {
  key: AnyFormatKey | 'adaptive'
  label: string
  family: Family
  original: boolean // part of the original seven-format gallery (explore-v5)
  carries: string // information type communicated
  function: string // intended communicative function
  strategy: string // representation strategy
  preserves: string // by design
  omits: string // by design
  granularity: string
  structure: string // semantic structure
  completeness: string // linguistic completeness
  direction: string // degree of behavioural direction, described (not scored)
  temporal: string
  interaction: string
  question: string // research question this format helps to ask
}

const STATIC = '정적 (한 번 표시)'
const GLANCE = '흘끗 보기'

export const DESIGNS: FormatDesign[] = [
  // ---- original gallery (kept as is)
  { key: 'keyword', label: 'A. 최소 키워드', family: 'linguistic', original: true, carries: '주제 또는 행동을 1~3어절로', function: '대화의 실마리 상기', strategy: '압축한 명사구',
    preserves: '가장 두드러진 개념', omits: '근거·맥락, 대부분의 행동 정보', granularity: '단어', structure: '단일 개념', completeness: '단어·명사구',
    direction: '낮음 — 무엇을 할지는 사용자가 정함', temporal: STATIC, interaction: GLANCE, question: '최소한의 단어로 무엇이 전달되는가?' },
  { key: 'short_text', label: 'B. 짧은 텍스트', family: 'linguistic', original: true, carries: '주제 + 행동을 짧은 구로', function: '행동 방향 힌트', strategy: '키워드보다 구체적인 구',
    preserves: '개념과 행동의 윤곽', omits: '근거, 완성된 표현', granularity: '구', structure: '개념 + 행동', completeness: '구 (문장 아님)',
    direction: '중간 — 행동을 이름 붙임', temporal: STATIC, interaction: GLANCE, question: '구 하나가 키워드보다 더 쓸모 있는가?' },
  { key: 'full_sentence', label: 'C. 완전한 안내 문장', family: 'linguistic', original: true, carries: '사용자에게 하는 지시·안내', function: '무엇을 하면 좋을지 설명', strategy: '지시형 문장 (말할 대사가 아님)',
    preserves: '제안의 대부분', omits: '근거 발화', granularity: '문장', structure: '행동 + 대상 + 방식', completeness: '완전한 문장 (안내)',
    direction: '높음 — 행동을 구체적으로 지시', temporal: STATIC, interaction: '읽기', question: '안내 문장은 대화 중 읽을 수 있는가?' },
  { key: 'icon_only', label: 'D1. 아이콘만', family: 'visual', original: true, carries: '고정 어휘의 아이콘 1~3개', function: '언어 없이 상기', strategy: '아이콘 조합',
    preserves: '아이콘 어휘에 있는 개념·행동만', omits: '어휘에 없는 개념, 관계, 뉘앙스', granularity: '기호', structure: '나열', completeness: '없음',
    direction: '낮음~불분명 — 해석에 의존', temporal: STATIC, interaction: GLANCE, question: '아이콘의 의미가 실제로 해석되는가?' },
  { key: 'icon_label', label: 'D2. 아이콘 + 짧은 말', family: 'visual', original: true, carries: '아이콘 + 2~8자', function: '아이콘 의미 고정', strategy: '아이콘 + 라벨',
    preserves: '라벨이 붙은 개념', omits: '관계, 근거', granularity: '기호 + 단어', structure: '나열', completeness: '단어',
    direction: '낮음~중간', temporal: STATIC, interaction: GLANCE, question: '라벨이 아이콘의 모호함을 줄이는가?' },
  { key: 'diagram', label: 'E. 관계도 (기존)', family: 'visual', original: true, carries: '노드·연결 (사용자/상대/개념/행동)', function: '개념 관계 보이기', strategy: '일반 노드-링크 그래프',
    preserves: '모델이 고른 노드와 연결', omits: '구조의 종류 (모든 제안이 같은 틀)', granularity: '개념들', structure: '노드-링크', completeness: '라벨',
    direction: '중간', temporal: STATIC, interaction: '살펴보기', question: '일반 그래프가 제안의 의미를 담는가?' },
  { key: 'pictorial', label: 'F. 그림 단서', family: 'visual', original: true, carries: '두 사람 장면 + 말풍선 종류 + 아이콘', function: '누가 어떤 말을 할지 장면으로', strategy: '고정 장면 템플릿',
    preserves: '행위자, 말의 종류, 아이콘 주제', omits: '구체적 내용, 관계', granularity: '장면', structure: '행위자 + 말 종류', completeness: '없음',
    direction: '중간', temporal: STATIC, interaction: GLANCE, question: '장면이 행동 유형을 전달하는가?' },
  // ---- information-type strategies (strategy-v1)
  { key: 'semantic_anchor', label: 'G. 의미 앵커', family: 'information', original: false, carries: '개념만 (대화 속 참조 대상)', function: '무엇에 대해 말할지 상기', strategy: '행동 없는 개념 표지',
    preserves: '핵심 개념·참조 대상', omits: '행동 (무엇을 할지)', granularity: '개념', structure: '단일 참조', completeness: '명사구',
    direction: '가장 낮음 — 행동은 전적으로 사용자 몫', temporal: STATIC, interaction: GLANCE, question: '최소한의 의미 앵커로 적절한 다음 행동을 추론할 수 있는가?' },
  { key: 'social_action', label: 'H. 사회적 행동', family: 'information', original: false, carries: '행동 종류만 (고정 어휘)', function: '어떤 종류의 말을 할지 상기', strategy: '주제 없는 행동 표지',
    preserves: '대화 행동의 종류', omits: '주제·대상', granularity: '행동', structure: '행동 1~2개', completeness: '단어',
    direction: '중간 — 행동 종류를 정하지만 내용은 사용자 몫', temporal: STATIC, interaction: GLANCE, question: '주제 대신 행동을 알려 주는 것이 표현의 자유를 지키면서 더 유용한가?' },
  { key: 'relational', label: 'I. 관계 구조', family: 'visual', original: false, carries: '개념·사람·행동 사이의 관계', function: '연결의 모양 보이기', strategy: '의미에 맞는 구조를 고르고 결정적으로 그림',
    preserves: '두 대상과 그 관계 (구조에 따라)', omits: '구조에 맞지 않는 정보, 말투', granularity: '관계', structure: '구조별 (연결·겹침·질문 방향·관점·선택지·이어가기·참조)', completeness: '라벨',
    direction: '낮음~중간 — 관계를 보여 주되 말은 정하지 않음', temporal: STATIC, interaction: '흘끗 보기 / 살펴보기', question: '관계의 모양이 단어보다 쓸모 있는 연결을 전달하는가?' },
  { key: 'scaffold', label: 'J. 말 꺼내기 틀', family: 'linguistic', original: false, carries: '사용자가 말할 문장의 첫머리', function: '말 시작 돕기', strategy: '미완성 언어 구조',
    preserves: '말의 방향과 시작', omits: '문장의 나머지 (사용자가 완성)', granularity: '부분 문장', structure: '발화의 첫머리', completeness: '미완성 (의도적)',
    direction: '높음 — 사용자의 실제 말을 일부 정함', temporal: STATIC, interaction: GLANCE, question: '첫머리만 주는 것이 사용자의 말 주도권을 얼마나 남기는가?' },
  { key: 'ready_response', label: 'K. 완성 응답 (비교 기준)', family: 'linguistic', original: false, carries: '그대로 말할 완성된 대사', function: '비교 기준선 (권장 기본값 아님)', strategy: '말할 대사 제공',
    preserves: '제안 전체 + 말투', omits: '사용자의 자기 표현', granularity: '발화', structure: '완성 발화', completeness: '완전한 문장 (대사)',
    direction: '가장 높음 — 말할 내용을 정함 (사용자 경험을 지어낼 위험)', temporal: STATIC, interaction: '읽기', question: '완성 응답과 비교해 다른 형식이 무엇을 남기는가?' },
  { key: 'progressive', label: 'L. 단계적 펼침', family: 'interaction', original: false, carries: '같은 제안을 단계별로 (개념 → 맥락 → 행동)', function: '필요할 때만 더 보기', strategy: '상호작용 전략 (새 표현 아님)',
    preserves: '펼친 만큼', omits: '처음에는 맥락과 행동', granularity: '단계별', structure: '층', completeness: '단계별로 다름',
    direction: '사용자가 펼친 만큼', temporal: '사용자가 펼침', interaction: '탭해서 펼치기', question: '펼치기 비용이 정보 과다를 줄이는가?' },
  { key: 'adaptive', label: 'M. 적응형 단서', family: 'temporal', original: false, carries: '턴에 따라 바뀌는 하나의 단서', function: '대화 흐름에 맞춰 나타나고 사라짐', strategy: '시간적 상호작용 전략',
    preserves: '지금 유효한 제안', omits: '지나간 제안', granularity: '단계별 (짧게 → 구체적으로)', structure: '생애 주기 (나타남·유지·구체화·방향 전환·교체·만료)', completeness: '단계별로 다름',
    direction: '단계별로 다름', temporal: '여러 턴에 걸쳐 변함', interaction: '흘끗 보기 + 닫기', question: '단서가 대화를 따라 바뀌면 주의를 덜 빼앗는가?' },
]

export const DESIGN_BY_KEY: ReadonlyMap<string, FormatDesign> = new Map(DESIGNS.map((d) => [d.key, d]))

export const FAMILY_KO: Record<Family, string> = {
  information: '정보 유형', linguistic: '언어 구조', visual: '시각 구조', interaction: '상호작용 전략', temporal: '시간 전략',
}

/** Comparison dimensions shown as table rows (design descriptions, not scores). */
export const DIMENSIONS: { key: keyof FormatDesign; label: string }[] = [
  { key: 'carries', label: '전달하는 정보' },
  { key: 'granularity', label: '정보 단위' },
  { key: 'structure', label: '의미 구조' },
  { key: 'completeness', label: '언어적 완결성' },
  { key: 'direction', label: '행동 지시 정도 (설계 서술)' },
  { key: 'temporal', label: '시간적 행동' },
  { key: 'interaction', label: '필요한 상호작용' },
  { key: 'preserves', label: '설계상 유지' },
  { key: 'omits', label: '설계상 생략' },
]

/** Plain-language complexity of a generated result (measured counts, not a cognitive-load score). */
export function complexityText(c: Record<string, number> | undefined): string {
  if (!c) return '—'
  const names: Record<string, string> = {
    chars: '글자', words: '어절', icons: '아이콘', nodes: '노드', edges: '연결', elements: '요소', acts: '행동', levels: '단계', chars_compact: '처음 글자',
  }
  return Object.entries(c).map(([k, v]) => `${names[k] ?? k} ${v}`).join(' · ')
}
