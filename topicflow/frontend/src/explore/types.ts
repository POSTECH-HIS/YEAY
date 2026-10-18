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
  strategy_prompt_version?: string
  strategies?: { temperature: number; num_predict: number }
  explain_prompt_version?: string
  explain?: { temperature: number; num_predict: number }
  retries: number
  retry_temperature_step: number
}

// ---------------------------------------------------------------- generation traces (backend/app/explore/trace.py)

/** One executed stage, in execution order. Only stages the backend actually ran are listed. */
export interface TraceStage {
  stage: string // context | cache_lookup | input_check | llm:<name> | validation:<name> | compose:<name> | reduce | skip:<name> | state | gate:<name> | render (client)
  status: 'ok' | 'hit' | 'miss' | 'skipped' | 'error' | 'cancelled' | 'invalid' | 'none'
  ms: number | null
  [detail: string]: unknown
}

export interface TraceSummary {
  id: string
  kind: string
  run: string | null
  started_at: string
  total_ms: number
  stages: TraceStage[]
  calls: { stage: string; prompt_version: string; schema_id: string; attempts: number; ms: number }[]
  prompts_captured: boolean
}

export interface TraceAttempt {
  n: number
  sent_at: string
  model: string
  options: Record<string, unknown>
  keep_alive?: unknown
  request?: { model: string; messages: { role: string; content: string }[]; format: unknown; stream: boolean; keep_alive: unknown; options: Record<string, unknown> }
  raw_output?: string
  raw_output_truncated?: boolean
  schema_valid?: boolean
  validation_errors?: { loc?: string; type?: string; msg: string }[]
  stats?: Record<string, number | null>
  ms?: number
  error?: string
}

export interface FullTrace extends Omit<TraceSummary, 'calls'> {
  meta: Record<string, unknown>
  calls: { stage: string; prompt_version: string; schema_id: string; attempts: TraceAttempt[] }[]
}

/** Provenance every generated result carries (absent on results from an older backend). */
export interface Provenance {
  trace_id?: string
  trace?: TraceSummary
  request_trace?: TraceSummary // on a cache hit: what this request did (the trace above is the original generation)
  cache_status?: 'hit' | 'miss'
  generated_at?: string
  run?: string | null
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

export interface SuggestResult extends Provenance {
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

export interface RepresentResult extends Provenance {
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
  context_ids?: string[]
}

// ---------------------------------------------------------------- information-type strategies (strategy-v1)

export type StructureId = 'concept_link' | 'shared_overlap' | 'question_direction' | 'perspective_contrast' | 'action_choice' | 'topic_bridge' | 'context_reference'

interface StrategyBase {
  status: FormatStatus
  error: string | null
  topic_kept: boolean | null
  action_kept: boolean | null
  warnings: string[]
  complexity?: Record<string, number>
}

export interface TextStrategy extends StrategyBase {
  text: string
}

export interface ActionStrategy extends StrategyBase {
  acts: string[]
  labels: string[]
  text: string
}

export interface RelationalStrategy extends StrategyBase {
  structure: StructureId
  structure_ko: string
  structure_reason: string
  left: string
  right: string
  center: string
  relation: string
  options: string[]
  model_limitation: string
  slots_used?: string[]
}

export interface ProgressiveLevel {
  level: number
  kind: 'compact' | 'context' | 'action'
  text: string
  source: string
  evidence?: string[]
}

export interface ProgressiveStrategy extends StrategyBase {
  levels: ProgressiveLevel[]
  context: string
}

export interface Strategies {
  semantic_anchor: TextStrategy
  social_action: ActionStrategy
  relational: RelationalStrategy
  scaffold: TextStrategy
  ready_response: TextStrategy
  progressive: ProgressiveStrategy
}

export type StrategyKey = keyof Strategies

export interface StrategyResult extends Provenance {
  key: string
  turn: number
  assisted_speaker: Speaker
  suggestion: Omit<Candidate, 'id' | 'category_ko'>
  status: 'ok' | 'error'
  error?: string
  strategies: Strategies
  context_ids?: string[]
  config?: GenerationConfig
  latency_ms?: number
  cached: boolean
  model: string
  prompt_version: string
  received_at?: number
}

export type AnyFormatKey = FormatKey | StrategyKey

export const STRATEGY_FORMATS: { key: StrategyKey; label: string }[] = [
  { key: 'semantic_anchor', label: 'G. 의미 앵커' },
  { key: 'social_action', label: 'H. 사회적 행동' },
  { key: 'relational', label: 'I. 관계 구조' },
  { key: 'scaffold', label: 'J. 말 꺼내기 틀' },
  { key: 'ready_response', label: 'K. 완성 응답 (비교 기준)' },
  { key: 'progressive', label: 'L. 단계적 펼침' },
]

export interface ExplainResult extends Provenance {
  key: string
  target: 'suggestion' | AnyFormatKey
  status: 'ok' | 'error'
  error?: string
  kind: 'model_generated_explanation'
  disclaimer: string
  explanation: Record<string, string> | null
  latency_ms?: number
  cached: boolean
  model: string
  prompt_version: string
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

// Researcher observations, not participant measurements. Keys of earlier exports keep their meaning.
export const ANNOTATION_TAGS = [
  ['faithful', '의미에 충실'],
  ['ambiguous', '의미가 불분명함'],
  ['too_directive', '너무 지시적임'],
  ['verbose', '정보가 너무 많음'],
  ['useful_connection', '유용한 개념 연결'],
  ['confusing', '한눈에 보기 어려움'],
  ['disruptive', '주의를 빼앗을 수 있음'],
  ['promising', '평가해 볼 가치'],
] as const

export type AnnotationTag = (typeof ANNOTATION_TAGS)[number][0]

export interface FormatAnnotation {
  tags: AnnotationTag[]
  note: string
}
