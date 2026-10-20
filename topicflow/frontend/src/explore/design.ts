// Representation Design Lab (frontend side): types of the server's structured stages and the pure functions the view
// uses — layouts for structured visuals (one per relation type, never a generic node-link graph), delivery schedules
// for temporal previews (reduced motion respected), progressive levels, researcher corrections of the preservation
// checks, and the local export. Everything here is deterministic and testable without a browser.
// Numbers produced here are design parameters or counts, not perception measurements.

import { box, wrap, REL_W, type Shape } from './relationalLayout.ts'
import type { DensityResult } from './density.ts'
import type { Candidate, Provenance, Speaker } from './types.ts'

export type FamilyId =
  | 'semantic_anchor' | 'action_cue' | 'symbolic' | 'relational' | 'question_direction' | 'scaffold' | 'full_response'
  | 'structured_visual' | 'pictorial'

export const FAMILY_ORDER: FamilyId[] = [
  'semantic_anchor', 'action_cue', 'symbolic', 'relational', 'question_direction', 'scaffold', 'full_response', 'structured_visual', 'pictorial',
]

export type Epistemic = 'observed' | 'inferred' | 'hypothetical'
export type PreservationStatus = 'preserved' | 'partial' | 'omitted' | 'contradicted' | 'cannot_determine'
export type Component = 'action' | 'referent' | 'relation' | 'constraints' | 'uncertainty'
export type PlanStatus = 'candidate' | 'caution' | 'unsupported'
export type DeviceId = 'phone_overlay' | 'near_eye' | 'minimal'

export interface Relation {
  type: string
  ko: string
  direction: 'mutual' | 'directed' | null
  layout: string | null
  glyph: string
  meaning: string
  source: string
  target: string
  valid: boolean
  source_grounding?: string[]
  target_grounding?: string[]
}

export interface Decomposition {
  action: string
  action_ko: string
  secondary_action: string | null
  secondary_action_ko: string | null
  referent: string
  referent_grounding: string[]
  target: string
  target_ko: string
  relation: Relation
  question_focus: string
  is_question: boolean
  sequence: string[]
  essential_meaning: string[]
  optional_context: string[]
  constraint_flags: string[]
  constraint_flags_ko: string[]
  constraint_sources?: Record<string, 'policy' | 'model'>
  constraints: string[]
  uncertainty: string[]
  uncertainty_essential: boolean
  does_not_prescribe: string[]
  claims: { text: string; status: Epistemic; model_status: Epistemic; utterance_ids: string[] }[]
  claim_counts: Record<Epistemic, number>
}

export interface ValidationEvent {
  code: string
  level: 'warning' | 'error'
  [k: string]: unknown
}

export interface DecomposeResult extends Provenance {
  decomposition_id: string
  status: 'ok' | 'invalid' | 'error'
  error?: string | null
  turn: number
  assisted_speaker: Speaker
  suggestion: Omit<Candidate, 'id' | 'category_ko'>
  suggestion_category_ko: string
  decomposition: Decomposition | null
  events: ValidationEvent[]
  evidence?: { id: string; speaker: Speaker; role: 'user' | 'partner'; text: string }[]
  latency_ms?: number
  cached: boolean
  prompt_version: string
  model: string
  locked: boolean
  context_ids: string[]
  received_at?: number
}

export interface Verdict {
  status: PreservationStatus
  basis: string
  note: string
  flags?: Record<string, Verdict>
}

export interface Preservation {
  components: Partial<Record<Component, Verdict>>
  essential: Component[]
  essential_lost: Component[]
  constraints_violated: string[]
  kind: 'deterministic_check'
}

export interface PlanFamily {
  family: FamilyId
  ko: string
  status: PlanStatus
  rules: string[]
  reasons: string[]
  expected_loss: string[]
  requirements: string[]
  variant: string | null
  generator: string
  familiarity?: string
  baseline?: boolean
}

export interface RepresentationItem {
  family: FamilyId
  ko: string
  status: 'ok' | 'invalid' | 'unsupported'
  error: string | null
  spec: Record<string, any> | null // eslint-disable-line @typescript-eslint/no-explicit-any
  issues: string[]
  model_fit_note: string
  plan: PlanFamily
  properties?: { words: number; chars: number; visual_elements: number; relationships: number; spatial: string; interaction: string; dictated_words: number }
  preservation?: Preservation
}

export interface DesignResult extends Provenance {
  status: 'ok' | 'error'
  error?: string
  decomposition_id: string
  turn: number
  suggestion: DecomposeResult['suggestion']
  plan: {
    version: string
    device: DeviceId
    device_profile: { ko: string; width: number; height: number; max_words: number; max_elements: number }
    features: Record<string, unknown>
    rules: Record<string, { text: string; refs: string[]; enabled: boolean; kind: string }>
    families: Record<FamilyId, PlanFamily>
    eligible: FamilyId[]
  }
  encoding?: Record<string, unknown>
  representations: Partial<Record<FamilyId, RepresentationItem>>
  unsupported?: FamilyId[]
  latency_ms?: number
  validation_ms?: number
  cached?: boolean
  prompt_version: string
  model: string
  received_at?: number
  requested_at?: number
}

export interface VerifyResult extends Provenance {
  status: 'ok' | 'error'
  error?: string
  family: FamilyId
  kind: 'model_judgement'
  disclaimer: string
  described_as?: string
  verdicts: { component: Component; status: PreservationStatus; note: string }[]
  latency_ms?: number
}

export const ERROR_KO: Record<string, string> = {
  keyword_not_1_to_3_word_phrase: '1~3어절 명사구가 아님', question_topic_is_a_sentence: '질문 대상이 완성된 문장임',
  question_topic_missing: '질문 대상이 생성되지 않음', scaffold_too_long: '첫머리로는 너무 김', scaffold_is_complete_sentence: '완성된 문장임',
  full_response_too_short: '응답이 너무 짧음', full_response_is_an_instruction: '대사가 아니라 안내문임', empty_or_foreign_text: '비어 있거나 외국 문자 섞임',
  endpoint_label_truncated: '라벨이 길이 제한에서 잘림', sequence_needs_2_steps: '순서 단계가 2개 미만', template_placeholder: '형식 틀을 그대로 씀',
}
export const errorKo = (e: string | null | undefined) => (e ? ERROR_KO[e] ?? e : null)

export const STATUS_KO: Record<PreservationStatus, string> = {
  preserved: '유지', partial: '일부 유지', omitted: '빠짐', contradicted: '어긋남', cannot_determine: '판단 불가',
}
export const COMPONENT_KO: Record<Component, string> = {
  action: '행동', referent: '대상', relation: '관계', constraints: '제약', uncertainty: '불확실성',
}
export const PLAN_KO: Record<PlanStatus, string> = { candidate: '후보', caution: '주의', unsupported: '지원 안 함' }
export const EPISTEMIC_KO: Record<Epistemic, string> = { observed: '관찰됨', inferred: '추정', hypothetical: '가설' }
export const BASIS_KO: Record<string, string> = {
  deterministic_copy: '분해 값을 그대로 씀', allowlist_mapping: '허용 아이콘 대응 (해석 미검증)', relation_type_implies: '관계 유형이 암시',
  by_design: '형식의 설계상', keyword_heuristic: '키워드 휴리스틱', lexical_overlap: '글자 겹침', typed_relation: '유형 관계 비교',
  marker_convention: "'?' 표지 관례 (미검증)", not_checkable: '자동 검사 불가', no_generated_text: '생성된 문장 없음', per_flag: '제약별 종합',
}

// ---------------------------------------------------------------- structured visual layouts

const LAYOUT_KO: Record<string, string> = {
  overlap: '공통 관심 겹침', experience_link: '경험 연결', contrast: '관점 비교', mapping: '분야 간 대응', sequence: '순서',
  transition: '주제 이동', question_target: '질문 대상', context_return: '앞 맥락 되짚기', response_link: '지적에 대한 응답',
}
export const layoutKo = (l: string | null | undefined) => (l ? LAYOUT_KO[l] ?? l : '—')

export interface SVSpec {
  layout: string
  source: string
  target: string
  center: string
  relation: string
  steps: string[]
  hedge?: boolean
}

/** Shapes for a structured visual. Each layout draws only what its relation type means; arrows only where the
 *  relation is directed (the server's type table decides), double arrows only for mutual relations. */
export function structuredLayout(s: SVSpec, labels = { me: '나', partner: '상대' }): Shape[] {
  const out: Shape[] = []
  const L = s.layout
  if (L === 'overlap') {
    out.push({ kind: 'circle', cx: 130, cy: 104, r: 72, tone: 'partner' }, { kind: 'circle', cx: 210, cy: 104, r: 72, tone: 'me' })
    out.push({ kind: 'text', x: 92, y: 30, lines: [labels.partner], tone: 'caption' }, { kind: 'text', x: 248, y: 30, lines: [labels.me], tone: 'caption' })
    out.push({ kind: 'text', x: 94, y: 108, lines: wrap(s.source, 5), tone: 'label' }, { kind: 'text', x: 246, y: 108, lines: wrap(s.target, 5), tone: 'label' })
    out.push({ kind: 'text', x: 170, y: 108, lines: wrap(s.center, 4), tone: 'strong' })
  } else if (L === 'experience_link') {
    const a = box(85, 112, s.source, 'partner', 96)
    const b = box(255, 112, s.target, 'me', 96)
    out.push({ kind: 'text', x: 85, y: a.y - 10, lines: [`${labels.partner}의 경험`], tone: 'caption' }, { kind: 'text', x: 255, y: b.y - 10, lines: [`${labels.me}의 경험`], tone: 'caption' })
    out.push(a, b, { kind: 'arrow', x1: a.x + a.w + 4, y1: 112, x2: b.x - 4, y2: 112, both: true })
    out.push({ kind: 'text', x: (a.x + a.w + b.x) / 2, y: 98, lines: ['≈'], tone: 'strong' })
    if (s.relation) out.push({ kind: 'text', x: 170, y: 170, lines: [s.relation], tone: 'caption' })
  } else if (L === 'contrast') {
    if (s.center) out.push({ kind: 'text', x: 170, y: 24, lines: [s.center], tone: 'strong' })
    out.push({ kind: 'text', x: 85, y: 52, lines: [`${labels.partner}의 관점`], tone: 'caption' }, { kind: 'text', x: 255, y: 52, lines: [`${labels.me}의 관점`], tone: 'caption' })
    out.push(box(85, 112, s.source, 'partner', 110), box(255, 112, s.target, 'me', 110))
    out.push({ kind: 'text', x: 170, y: 117, lines: ['≠'], tone: 'strong' })
  } else if (L === 'mapping') {
    const a = box(80, 110, s.source, 'concept', 100)
    const b = box(260, 110, s.target, 'concept', 100)
    out.push({ kind: 'text', x: 80, y: a.y - 12, lines: ['한 분야'], tone: 'caption' }, { kind: 'text', x: 260, y: b.y - 12, lines: ['다른 분야'], tone: 'caption' })
    out.push(a, b, { kind: 'arrow', x1: a.x + a.w + 4, y1: 110, x2: b.x - 4, y2: 110, dashed: true })
    out.push({ kind: 'text', x: 170, y: 98, lines: ['대응'], tone: 'label' })
    if (s.center) out.push({ kind: 'text', x: 170, y: 176, lines: wrap(s.center, 12), tone: 'caption' })
  } else if (L === 'sequence') {
    const steps = s.steps.slice(0, 3)
    const n = Math.max(steps.length, 1)
    const xs = steps.map((_, i) => (REL_W / (n + 1)) * (i + 1))
    const boxes = steps.map((st, i) => box(xs[i], 100, `${i + 1}. ${st}`, 'topic', 70, true))
    boxes.forEach((b, i) => {
      out.push(b)
      if (i > 0) out.push({ kind: 'arrow', x1: boxes[i - 1].x + boxes[i - 1].w + 3, y1: 100, x2: b.x - 3, y2: 100 })
    })
  } else if (L === 'transition') {
    const a = box(70, 122, s.source, 'topic')
    const b = box(270, 122, s.target, 'topic')
    out.push({ kind: 'text', x: a.x + a.w / 2, y: a.y - 10, lines: ['지금'], tone: 'caption' }, { kind: 'text', x: b.x + b.w / 2, y: b.y - 10, lines: ['다음'], tone: 'caption' })
    out.push(a, b, { kind: 'arrow', x1: a.x + a.w / 2 + 10, y1: a.y - 2, x2: b.x + b.w / 2 - 10, y2: b.y - 2, curve: -70 })
  } else if (L === 'question_target') {
    const me = box(46, 146, labels.me, 'me', 52)
    const partner = box(294, 146, labels.partner, 'partner', 52)
    const topic = box(170, 58, `${s.target || s.center} ?`, 'topic', 80, true)
    out.push(me, partner, topic, { kind: 'arrow', x1: me.x + me.w + 4, y1: 146, x2: partner.x - 4, y2: 146 })
    out.push({ kind: 'arrow', x1: 170, y1: topic.y + topic.h + 2, x2: 170, y2: 138, dashed: true })
    if (s.source) out.push({ kind: 'text', x: 170, y: 172, lines: wrap(`(${s.source})`, 14), tone: 'caption' })
  } else if (L === 'context_return') {
    const earlier = box(85, 120, s.target, 'concept')
    const now = box(255, 120, s.source, 'topic')
    out.push({ kind: 'arrow', x1: 20, y1: 168, x2: 320, y2: 168, dashed: true })
    out.push({ kind: 'text', x: 85, y: 186, lines: ['앞에서'], tone: 'caption' }, { kind: 'text', x: 255, y: 186, lines: ['지금'], tone: 'caption' })
    out.push(earlier, now, { kind: 'arrow', x1: now.x + now.w / 2 - 10, y1: now.y - 2, x2: earlier.x + earlier.w / 2 + 10, y2: earlier.y - 2, curve: -60 })
  } else if (L === 'response_link') {
    const a = box(85, 110, s.source, 'partner', 100)
    const b = box(255, 110, s.target, 'me', 100)
    out.push({ kind: 'text', x: 85, y: a.y - 12, lines: [`${labels.partner}의 지적·질문`], tone: 'caption' }, { kind: 'text', x: 255, y: b.y - 12, lines: [`${labels.me}의 응답`], tone: 'caption' })
    out.push(a, b, { kind: 'arrow', x1: a.x + a.w + 4, y1: 110, x2: b.x - 4, y2: 110 })
  }
  if (s.hedge) out.push({ kind: 'text', x: 326, y: 18, lines: ['?'], tone: 'strong' }) // uncertainty marker (convention, untested)
  return out
}

export function countShapes(shapes: Shape[]): { elements: number; arrows: number; bidirectional: number } {
  return {
    elements: shapes.filter((s) => s.kind !== 'arrow').length,
    arrows: shapes.filter((s) => s.kind === 'arrow').length,
    bidirectional: shapes.filter((s) => s.kind === 'arrow' && s.both).length,
  }
}

// ---------------------------------------------------------------- temporal presentation

export type Delivery = 'static' | 'gradual' | 'progressive' | 'contextual' | 'expiring'

export const DELIVERY_KO: Record<Delivery, string> = {
  static: '정적 표시', gradual: '서서히 나타남', progressive: '단계적 펼침', contextual: '맥락 갱신 (교체)', expiring: '시간 만료',
}

export interface DeliveryOpts {
  reducedMotion: boolean
  fadeMs?: number // design parameter, not a validated value
  displayS?: number
  replaceAfterMs?: number
}

export interface DeliveryStep {
  at_ms: number
  show: 'current' | 'previous' | 'none'
  opacity: number
  transition_ms: number
  note?: string
}

/** Timeline of a delivery behaviour. With reduced motion every transition is instant (0 ms): the same states, no
 *  movement. Progressive disclosure is driven by the user (tap), so its schedule is just the first state. */
export function deliverySchedule(d: Delivery, o: DeliveryOpts): DeliveryStep[] {
  const fade = o.reducedMotion ? 0 : o.fadeMs ?? 600
  const display = (o.displayS ?? 8) * 1000
  switch (d) {
    case 'static':
    case 'progressive':
      return [{ at_ms: 0, show: 'current', opacity: 1, transition_ms: 0 }]
    case 'gradual':
      return [{ at_ms: 0, show: 'current', opacity: 0, transition_ms: 0 }, { at_ms: 16, show: 'current', opacity: 1, transition_ms: fade,
               note: o.reducedMotion ? '동작 줄이기: 즉시 표시' : undefined }]
    case 'contextual': {
      const at = o.replaceAfterMs ?? 1500
      return [{ at_ms: 0, show: 'previous', opacity: 1, transition_ms: 0 }, { at_ms: at, show: 'current', opacity: 1, transition_ms: fade }]
    }
    case 'expiring':
      return [{ at_ms: 0, show: 'current', opacity: 0, transition_ms: 0 }, { at_ms: 16, show: 'current', opacity: 1, transition_ms: fade },
              { at_ms: 16 + display, show: 'current', opacity: 0, transition_ms: fade }, { at_ms: 16 + display + fade, show: 'none', opacity: 0, transition_ms: 0 }]
  }
}

/** Animation and display time of a schedule (design parameters, reported next to the preview). */
export function deliveryTimes(steps: DeliveryStep[]): { animation_ms: number; display_ms: number | null } {
  const animation = steps.reduce((a, s) => a + s.transition_ms, 0)
  const hide = steps.find((s) => s.show === 'none' || (s.opacity === 0 && s.at_ms > 16))
  return { animation_ms: animation, display_ms: hide ? hide.at_ms : null }
}

/** Levels for progressive disclosure, composed from what the design produced (no new content). */
export function progressiveLevels(r: DesignResult, d: Decomposition): { level: number; source: string; text: string }[] {
  const ok = (f: FamilyId) => r.representations[f]?.status === 'ok' ? r.representations[f]!.spec : null
  const levels: { level: number; source: string; text: string }[] = []
  const anchor = ok('semantic_anchor')
  const action = ok('action_cue')
  if (anchor) levels.push({ level: 1, source: 'semantic_anchor', text: String(anchor.text) })
  if (action) levels.push({ level: levels.length + 1, source: 'action_cue', text: String(action.text) })
  if (d.essential_meaning[0]) levels.push({ level: levels.length + 1, source: 'decomposition.essential_meaning', text: d.essential_meaning[0] })
  return levels
}

// ---------------------------------------------------------------- researcher corrections

export type Corrections = Partial<Record<FamilyId, Partial<Record<Component, PreservationStatus>>>>

/** Merge researcher verdicts over the deterministic ones (the original stays visible as `automatic`). */
export function corrected(p: Preservation, c: Partial<Record<Component, PreservationStatus>> | undefined): {
  component: Component; automatic: PreservationStatus; status: PreservationStatus; corrected: boolean; basis: string; note: string
}[] {
  return (Object.entries(p.components) as [Component, Verdict][]).map(([component, v]) => {
    const r = c?.[component]
    return { component, automatic: v.status, status: r ?? v.status, corrected: r !== undefined && r !== v.status, basis: v.basis, note: v.note }
  })
}

export function essentialLost(p: Preservation, c: Partial<Record<Component, PreservationStatus>> | undefined): Component[] {
  const rows = corrected(p, c)
  return p.essential.filter((e) => ['omitted', 'contradicted'].includes(rows.find((r) => r.component === e)?.status ?? ''))
}

// ---------------------------------------------------------------- staleness + export

/** A design response may be shown only if it belongs to the currently locked decomposition and the newest request. */
export function acceptDesign(r: { decomposition_id: string }, lockedId: string | null, token: number, current: number): boolean {
  return lockedId !== null && r.decomposition_id === lockedId && token === current
}

export interface DesignExport {
  schema: 'topicflow.explore.design/1'
  note: string
  exported_at: string
  script_id: string
  turn: number
  assisted_speaker: Speaker
  decomposition: DecomposeResult
  designs: DesignResult[]
  verifications: VerifyResult[]
  corrections: Corrections
  notes: Partial<Record<FamilyId | 'general', string>>
  rendering: { family: FamilyId; device: DeviceId; area_px: number | null; area_pct: number | null }[]
  density?: DensityResult // optional, additive (2026-10-20): the encoding-density matrix of the same decomposition
}

export function buildDesignExport(a: Omit<DesignExport, 'schema' | 'note' | 'exported_at'>, at = new Date().toISOString()): DesignExport {
  return {
    schema: 'topicflow.explore.design/1',
    note: 'Model-generated representations and heuristic checks for exploration; researcher corrections are separate; '
      + 'not participant data. Contains conversation text: keep out of git.',
    exported_at: at,
    ...a,
  }
}

// ---------------------------------------------------------------- inspector C: how the meaning was encoded

export interface EncodingRow {
  component: string // semantic component of the decomposition
  element: string // what carries it in this representation
  source: 'decomposition' | 'model_words' | 'vocabulary' | 'rule' | 'omitted'
}

/** Semantic component -> visual / linguistic element of one representation (read from the spec, never guessed). */
export function encodingMap(item: RepresentationItem, d: Decomposition): EncodingRow[] {
  const s = item.spec
  if (!s) return []
  const rows: EncodingRow[] = []
  const act = [d.action_ko, d.secondary_action_ko].filter(Boolean).join(' · ')
  switch (item.family) {
    case 'semantic_anchor':
      rows.push({ component: `대상: ${d.referent}`, element: `글 "${s.text}"`, source: 'model_words' },
                { component: `행동: ${act}`, element: '없음 (설계상 생략)', source: 'omitted' })
      break
    case 'action_cue':
      rows.push({ component: `행동: ${act}`, element: `고정 어휘 라벨 "${s.text}"`, source: 'vocabulary' },
                { component: `대상: ${d.referent}`, element: '없음 (설계상 생략)', source: 'omitted' })
      break
    case 'symbolic':
      for (const i of s.variants.icon_only.icons as { id: string; role: string; for: string; gloss: string }[]) {
        rows.push({ component: i.role === 'action' ? `행동: ${i.for}` : `대상: ${i.for}`, element: `아이콘 ${i.id} (${i.gloss})`, source: 'vocabulary' })
      }
      rows.push({ component: `대상: ${d.referent}`, element: `라벨 "${s.variants.icon_label.label}" (아이콘+라벨 변형)`, source: 'model_words' })
      if (s.variants.icon_relation) rows.push({ component: `관계: ${d.relation.ko}`, element: `${s.variants.icon_relation.direction === 'mutual' ? '양방향' : '한 방향'} 화살표 + ${s.variants.icon_relation.glyph}`, source: 'rule' })
      break
    case 'relational':
      rows.push({ component: `관계 유형: ${d.relation.ko}`, element: `${s.direction === 'mutual' ? '양방향 ⟷' : '한 방향 ⟶'} + 라벨 "${s.label}"`, source: 'rule' },
                { component: `source: ${d.relation.source}`, element: `왼쪽 "${s.source}"`, source: 'model_words' },
                { component: `target: ${d.relation.target}`, element: `오른쪽 "${s.target}"`, source: 'model_words' })
      break
    case 'question_direction':
      rows.push({ component: `질문 초점: ${d.question_focus || d.referent}`, element: `질문 대상 "${s.topic}"`, source: 'model_words' },
                { component: `행동: ${act}`, element: `의도 라벨 "${s.intention_ko}"`, source: 'vocabulary' })
      break
    case 'scaffold':
      rows.push({ component: '제안 전체 (말의 방향)', element: `첫머리 "${s.text}" (${s.dictated_words}어절을 정해 줌)`, source: 'model_words' })
      break
    case 'full_response':
      rows.push({ component: '제안 전체', element: `완성 대사 (${s.dictated_words}어절을 정해 줌)`, source: 'model_words' })
      break
    case 'structured_visual':
      rows.push({ component: `관계 유형: ${d.relation.ko || '순서'}`, element: `배치 ${layoutKo(s.layout)}`, source: 'rule' })
      if (s.layout === 'sequence') rows.push({ component: '순서', element: `단계 ${(s.steps as string[]).join(' → ')}`, source: d.sequence.length ? 'decomposition' : 'model_words' })
      else rows.push({ component: 'source / target', element: `"${s.source}" / "${s.target}"`, source: 'model_words' },
                     { component: `대상: ${d.referent}`, element: `가운데 "${s.center}"`, source: 'model_words' })
      break
    case 'pictorial':
      rows.push({ component: `대상: ${d.referent}`, element: s.scene ? `사물 아이콘 ${s.scene} (${s.scene_gloss})` : '없음', source: s.scene ? 'vocabulary' : 'omitted' },
                { component: `행동: ${act}`, element: s.action_icon ? `내 말풍선 속 아이콘 ${s.action_icon}` : '없음', source: s.action_icon ? 'vocabulary' : 'omitted' },
                { component: `대상 쪽: ${d.target_ko}`, element: `사물 위치 ${s.placement}`, source: 'rule' })
      break
  }
  if (s.hedge) rows.push({ component: '불확실성 (본질)', element: "'?' 표지", source: 'rule' })
  return rows
}
