// Encoding-density matrix of the Representation Design Lab (frontend side): types of the server's cells and the pure
// helpers the view uses — independent filters for modality / semantic density / linguistic granularity (only valid
// combinations are drawn; unsupported ones are listed with their reason), coverage rows of a cell, and the rows of
// "how is the meaning encoded". Coverage is a lexical heuristic on the server; nothing here measures comprehension.

import type { FlowSpec, Glyph } from './pictograms.ts'
import type { Provenance } from './types.ts'

export type Density = 'low' | 'medium' | 'high'
export type Modality = 'text' | 'icon_only' | 'icon_text' | 'pictographic_flow'
export type Granularity = 'phrase' | 'one_sentence' | 'two_sentences' | 'full_response'
export type CellStatus = 'ok' | 'invalid' | 'ambiguous' | 'unsupported' | 'unavailable' | 'error'

export const DENSITIES: Density[] = ['low', 'medium', 'high']
export const MODALITIES: Modality[] = ['text', 'icon_only', 'icon_text', 'pictographic_flow']
export const GRANULARITIES: Granularity[] = ['phrase', 'one_sentence', 'two_sentences', 'full_response']

export const DENSITY_KO: Record<Density, string> = { low: '낮음', medium: '중간', high: '높음' }
export const MODALITY_KO: Record<Modality, string> = { text: '글', icon_only: '아이콘만', icon_text: '아이콘 + 글', pictographic_flow: '글 없는 픽토그램 흐름' }
export const GRANULARITY_KO: Record<Granularity, string> = { phrase: '키워드·구', one_sentence: '한 문장', two_sentences: '두 문장', full_response: '완성 응답 (비교 기준)' }
export const CELL_STATUS_KO: Record<CellStatus, string> = {
  ok: '생성됨', invalid: '규칙 위반', ambiguous: '모호함', unsupported: '지원 안 함', unavailable: '없음', error: '생성 실패',
}
export const RULE_KIND_KO: Record<string, string> = { empirical: '선행 연구 결과', design_hypothesis: '설계 가설', implementation_constraint: '구현 제약' }
export const CHECK_KO: Record<string, string> = {
  phrase_is_a_sentence: '구가 아니라 문장임', over_word_limit: '어절 한도 초과', not_two_sentences: '두 문장이 아님',
  second_sentence_adds_nothing: '둘째 문장이 새 의미 요소를 더하지 않음', second_sentence_repeats_first: '둘째 문장이 첫 문장과 많이 겹침',
  reads_as_response: '조언이 아니라 사용자가 그대로 말할 대사처럼 씀', empty_or_foreign_text: '비어 있거나 외국 문자', speaker_code: '화자 기호(A/B)',
  icon_familiarity_untested: '아이콘 친숙도 검증 안 됨', full_response_not_a_sentence: '완성 응답이 문장으로 끝나지 않음 (잘린 말)',
  full_response_too_short: '응답이 너무 짧음', full_response_is_an_instruction: '대사가 아니라 안내문임',
}
export function checkKo(code: string): string {
  if (code.startsWith('label:')) return `라벨: ${checkKo(code.slice(6))}`
  if (code.startsWith('same_first_sentence_as:')) return `더 밀도 높은 글(${code.slice(23)})의 첫 문장과 같음 (잘라 만든 것은 아님)`
  if (code.startsWith('prefix_of:')) return `더 밀도 높은 글(${code.slice(10)})의 앞부분과 같음 — 잘라 만든 것처럼 보임`
  if (code.startsWith('possible_filler:')) return `채움말 가능성: ${code.slice(16)}`
  const m = code.match(/^sentence_count_(\d+)_not_1$/)
  if (m) return `한 문장이어야 하는데 ${m[1]}문장`
  return CHECK_KO[code] ?? code
}

export interface MeaningComponent { id: string; kind: string; text: string; essential: boolean; epistemic?: string }

export interface Coverage {
  essential_components: string[]
  optional_components: string[]
  intended_components: string[]
  included_components: string[]
  partially_included: string[]
  omitted_components: { component: string; reason: string }[]
  additional_components: string[]
  essential_omitted: string[]
  contradicted_components: string[]
  basis: string
  kind: 'deterministic_check'
  note: string
}

export interface CellProperties {
  visible_text: boolean
  chars: number
  words: number
  sentence_count: number
  icon_count: number
  visual_elements: number
  relationships: { op: string; directed: boolean }[]
  relationship_count: number
  group_count: number
  ambiguity?: boolean
}

export interface TextSpec { text: string; form: 'phrase' | 'sentence' | 'two_sentences' | 'utterance'; sentences?: { text: string; components: string[]; planned: string[] }[]; dictated_words?: number }
export interface IconCellSpec { icons: (Glyph & { component: string })[]; label: string | null; text_free: boolean }

export interface DensityCell {
  id: string
  modality: Modality
  density: Density | null
  granularity: Granularity | null
  status: CellStatus
  reason: string
  errors: string[]
  warnings: string[]
  spec: TextSpec | IconCellSpec | FlowSpec | null
  coverage: Coverage | null
  properties: CellProperties | null
  rules: string[]
  baseline: boolean
  generator: string | null
  intended: string[]
}

export interface DensityResult extends Provenance {
  status: 'ok' | 'partial'
  decomposition_id: string
  turn: number
  prompt_version: string
  model: string
  config: {
    prompt_version: string
    picto_version: string
    limits: Record<string, number>
    rules: Record<string, { kind: string; refs: string[]; text: string }>
    vocabulary: { operators: Record<string, { ko: string; directed: boolean; drawing: string; meaning: string }> }
  }
  coverage_plan: Record<string, unknown>
  components: MeaningComponent[]
  selection: Record<Density, { components: string[]; rule: string }> & { high: { sentence_1: string[]; sentence_2: string[] } }
  cells: DensityCell[]
  generated?: Record<string, unknown> | null
  text_error?: string | null
  latency_ms?: number
  cached?: boolean
  validation_ms?: number
  baseline_available: boolean
  received_at?: number
  requested_at?: number
}

export interface DensityFilter { modalities: Modality[]; densities: Density[]; granularities: Granularity[] }

/** Cells matching the independent filters. Granularity filters only cells that have one (text, icon + text label);
 *  the full-response baseline has no density and is shown when its granularity is selected. */
export function filterCells(cells: DensityCell[], f: DensityFilter): { shown: DensityCell[]; unsupported: DensityCell[] } {
  const match = (c: DensityCell) => f.modalities.includes(c.modality)
    && (c.density === null ? c.baseline : f.densities.includes(c.density))
    && (c.granularity === null || f.granularities.includes(c.granularity))
  const hit = cells.filter(match)
  return { shown: hit.filter((c) => c.status !== 'unsupported'), unsupported: hit.filter((c) => c.status === 'unsupported') }
}

export type CoverageStatus = 'included' | 'partial' | 'omitted' | 'not_intended' | 'extra'

/** One row per decomposition component: what this cell intended, carried, left out (with reason) or added. */
export function coverageRows(c: DensityCell, comps: MeaningComponent[]): { component: MeaningComponent; status: CoverageStatus; reason: string }[] {
  const cov = c.coverage
  if (!cov) return []
  const omitted = new Map(cov.omitted_components.map((o) => [o.component, o.reason]))
  return comps.map((m) => {
    if (cov.included_components.includes(m.id)) return { component: m, status: 'included', reason: '' }
    if (cov.partially_included.includes(m.id)) return { component: m, status: 'partial', reason: c.modality === 'text' ? '일부 단어만 겹침' : '그림으로만 (해석 미검증)' }
    if (omitted.has(m.id)) return { component: m, status: 'omitted', reason: omitted.get(m.id)! }
    if (cov.additional_components.includes(m.id)) return { component: m, status: 'extra', reason: '밀도 계획에는 없지만 글에 나타남' }
    return { component: m, status: 'not_intended', reason: '' }
  })
}

export const COVERAGE_KO: Record<CoverageStatus, string> = { included: '담음', partial: '일부', omitted: '빠짐', not_intended: '계획 밖', extra: '추가로 담음' }

export function isTextSpec(s: DensityCell['spec']): s is TextSpec { return !!s && 'text' in s }
export function isIconSpec(s: DensityCell['spec']): s is IconCellSpec { return !!s && 'icons' in s }
export function isFlowSpec(s: DensityCell['spec']): s is FlowSpec { return !!s && 'operator' in s }

export function cellTitle(c: DensityCell): string {
  return [MODALITY_KO[c.modality], c.density ? `밀도 ${DENSITY_KO[c.density]}` : null, c.granularity ? GRANULARITY_KO[c.granularity] : null].filter(Boolean).join(' · ')
}

/** "How is the meaning encoded?" rows, read from the spec (never inferred). */
export function encodingRows(c: DensityCell, comps: MeaningComponent[]): { element: string; carries: string; note: string }[] {
  const name = (id: string) => comps.find((m) => m.id === id)?.text ?? id
  const s = c.spec
  if (isTextSpec(s)) {
    if (s.sentences) return s.sentences.map((x, i) => ({ element: `${i + 1}번째 문장 "${x.text}"`, carries: x.components.map(name).join(' · ') || '—',
                                                         note: `계획: ${x.planned.map(name).join(' · ')}` }))
    return [{ element: `${s.form === 'phrase' ? '구' : s.form === 'utterance' ? '완성 대사' : '문장'} "${s.text}"`,
              carries: (c.coverage?.included_components ?? []).map(name).join(' · ') || '—', note: c.generator ?? '' }]
  }
  if (isIconSpec(s)) {
    const rows = s.icons.map((i) => ({ element: `아이콘 ${i.id} (${i.set === 'picto' ? '의미 픽토그램' : '사물 아이콘'})`, carries: `${name(i.component)} → "${i.meaning}"`,
                                       note: `모호함: ${i.ambiguities.join(' / ') || '기록 없음'} · 친숙도 ${i.familiarity}` }))
    if (s.label) rows.push({ element: `글 라벨 "${s.label}"`, carries: (c.coverage?.included_components ?? []).map(name).join(' · ') || '—', note: '아이콘 해석을 글로 고정' })
    return rows
  }
  if (isFlowSpec(s)) {
    const rows = [{ element: `연산자 ${s.operator} (${s.operator_meaning.ko})`, carries: s.operator_meaning.meaning, note: `그리는 법: ${s.operator_meaning.drawing}` }]
    for (const n of s.nodes) {
      rows.push({ element: `노드 ${n.id}: ${n.glyph.id}${n.badge ? ` + 배지 ${n.badge.id}` : ''}${n.optional ? ' (점선 = 선택)' : ''}${n.faded ? ' (흐리게 = 앞의 것)' : ''}`,
                  carries: n.component ? `${name(n.component)} → "${n.glyph.meaning}"` : `${n.glyph.meaning} (역할 표시)`, note: n.glyph.ambiguities[0] ?? '' })
    }
    for (const r of s.relations) rows.push({ element: `${r.directed ? '화살표' : '선'} ${r.from} → ${r.to}`, carries: r.op, note: r.directed ? '방향·순서가 의미의 일부' : '방향 없음' })
    return rows
  }
  return []
}

/** A density response may be shown only for the locked decomposition and the newest request (no stale overwrite). */
export function acceptDensity(r: { decomposition_id: string }, lockedId: string | null, token: number, current: number): boolean {
  return lockedId !== null && r.decomposition_id === lockedId && token === current
}
