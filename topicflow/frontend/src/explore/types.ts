// Social Cue Representation Explorer: API types (backend/app/explore).

export type Speaker = 'A' | 'B'

export interface ScriptTurn {
  index: number // 1-based
  id: string // "t1"...
  speaker: Speaker
  text: string
}

export type ScriptFormat = 'txt' | 'json' | 'csv'
export type ScriptSource = 'library' | 'server' | 'upload' | 'paste'

export interface LoadedScript {
  id: string // content hash of the parsed turns (same dialogue -> same id, whatever the source or format)
  name: string
  title?: string
  format?: ScriptFormat
  source?: ScriptSource
  scenario_id?: string | null
  speakers?: Speaker[]
  turns: ScriptTurn[]
  errors: string[] // a script with errors is shown in the preview but never loaded
}

const SOURCE_KO: Record<ScriptSource, string> = { library: '내장 시나리오', server: '서버 폴더', upload: '업로드 파일', paste: '붙여넣기' }

export function sourceLabel(s: LoadedScript): string {
  return `${SOURCE_KO[s.source ?? 'paste'] ?? s.source} · ${(s.format ?? 'txt').toUpperCase()}`
}

/** Built-in Scenario Library entry: navigation metadata only (never sent to the model). */
export interface ScenarioMeta {
  id: string
  title: string
  description: string
  category: string
  language: string
  roles: Partial<Record<Speaker, string>>
  file: string
  source: string
  turns: number
  checksum: string
  speakers: Record<Speaker, number>
}

export interface GenerationConfig {
  model: string
  prompt_version: string
  num_ctx: number
  context_window_turns: number
  suggest: { temperature: number; num_predict: number }
  represent: { temperature: number; num_predict: number }
  retries: number
  retry_temperature_step: number
}

export interface Candidate {
  id: string
  action: string
  category: string
  category_ko: string
  key_terms: string[]
  evidence_utterance_ids: string[]
  rationale: string
}

export interface SuggestResult {
  key: string
  turn: number
  assisted_speaker: Speaker
  status: 'ok' | 'none' | 'error'
  error?: string
  candidates: Candidate[]
  dropped?: { action: string; reason: string }[]
  context_ids: string[]
  context_hash?: string
  script_id?: string
  config?: GenerationConfig
  latency_ms?: number
  cached: boolean
  model: string
  prompt_version: string
}

export interface Fidelity {
  topic_kept: boolean | null
  action_kept: boolean | null
  warnings: string[]
}

export interface DiagramNode {
  id: string
  label: string
  role: 'user' | 'partner' | 'concept' | 'action'
}

export interface DiagramEdge {
  source: string
  target: string
  label: string
}

export type FormatStatus = 'ok' | 'invalid' | 'not_applicable' | 'not_provided'

export interface TextFormat extends Fidelity {
  status: FormatStatus
  error: string | null
  text: string
  complexity: { chars: number; words: number }
}

export interface IconFormat extends Fidelity {
  status: FormatStatus
  icons: string[]
  label?: string
  complexity: Record<string, number>
  model_limitation: string
}

export interface DiagramFormat extends Fidelity {
  status: FormatStatus
  error?: string | null
  nodes?: DiagramNode[]
  edges?: DiagramEdge[]
  complexity?: Record<string, number>
  model_limitation: string
}

export interface PictorialFormat extends Fidelity {
  status: FormatStatus
  actor?: 'user' | 'partner' | 'both'
  bubble?: 'question' | 'statement' | 'empathy' | 'share' | 'suggestion' | 'pause' | 'none'
  icons?: string[]
  mood?: 'neutral' | 'warm' | 'curious' | 'careful'
  complexity?: Record<string, number>
  model_limitation: string
}

export interface Representations {
  keyword: TextFormat
  short_text: TextFormat
  full_sentence: TextFormat
  icon_only: IconFormat
  icon_label: IconFormat
  diagram: DiagramFormat
  pictorial: PictorialFormat
}

export type FormatKey = keyof Representations

export interface RepresentResult {
  key: string
  turn: number
  assisted_speaker: Speaker
  suggestion: Omit<Candidate, 'id' | 'category_ko'>
  status: 'ok' | 'error'
  error?: string
  representations: Representations
  context_hash?: string
  script_id?: string
  config?: GenerationConfig
  latency_ms?: number
  cached: boolean
  model: string
  prompt_version: string
  received_at?: number // this browser's clock (performance.now) when the response arrived; for render timing
}

export const FORMATS: { key: FormatKey; label: string; group: string }[] = [
  { key: 'keyword', label: 'A. 최소 키워드', group: 'keyword' },
  { key: 'short_text', label: 'B. 짧은 텍스트', group: 'short_text' },
  { key: 'full_sentence', label: 'C. 완전한 문장', group: 'full_sentence' },
  { key: 'icon_only', label: 'D1. 아이콘만', group: 'icon' },
  { key: 'icon_label', label: 'D2. 아이콘 + 짧은 말', group: 'icon' },
  { key: 'diagram', label: 'E. 관계도', group: 'diagram' },
  { key: 'pictorial', label: 'F. 그림 단서', group: 'pictorial' },
]

// Researcher observations, not participant measurements.
export const ANNOTATION_TAGS = [
  ['faithful', '의미에 충실'],
  ['ambiguous', '너무 모호함'],
  ['verbose', '너무 장황함'],
  ['confusing', '시각적으로 헷갈림'],
  ['disruptive', '대화를 방해할 수 있음'],
  ['promising', '더 탐색할 가치'],
] as const

export type AnnotationTag = (typeof ANNOTATION_TAGS)[number][0]

export interface FormatAnnotation {
  tags: AnnotationTag[]
  note: string
}
