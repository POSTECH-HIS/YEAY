import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  acceptDesign, buildDesignExport, corrected, countShapes, deliverySchedule, deliveryTimes, encodingMap, essentialLost, progressiveLevels,
  structuredLayout, type Decomposition, type DesignResult, type Preservation, type RepresentationItem,
} from '../src/explore/design.ts'
import { ICON_COMPONENTS } from '../src/explore/icons.ts'

const LAYOUTS = ['overlap', 'experience_link', 'contrast', 'mapping', 'sequence', 'transition', 'question_target', 'context_return', 'response_link']
const SPEC = { source: '부산 바다 러닝', target: '뛴 느낌', center: '부산 러닝', relation: '질문 대상', steps: ['한계 인정', '보완 계획'] }

const D: Decomposition = {
  action: 'ask_more', action_ko: '더 묻기', secondary_action: null, secondary_action_ko: null, referent: '부산 러닝', referent_grounding: ['t4'],
  target: 'partner', target_ko: '상대에게',
  relation: { type: 'question_about', ko: '질문 대상', direction: 'directed', layout: 'question_target', glyph: '?→', meaning: '', source: '부산 바다 러닝', target: '뛴 느낌', valid: true },
  question_focus: '뛴 느낌', is_question: true, sequence: [], essential_meaning: ['상대의 부산 러닝 경험을 더 묻기'], optional_context: [],
  constraint_flags: ['no_exact_wording'], constraint_flags_ko: ['정확한 말을 정해 주지 않음'], constraints: [], uncertainty: [], uncertainty_essential: false,
  does_not_prescribe: [], claims: [], claim_counts: { observed: 1, inferred: 0, hypothetical: 0 },
}

const item = (family: RepresentationItem['family'], spec: Record<string, unknown> | null, status: RepresentationItem['status'] = 'ok'): RepresentationItem => ({
  family, ko: family, status, error: null, spec, issues: [], model_fit_note: '',
  plan: { family, ko: family, status: status === 'unsupported' ? 'unsupported' : 'candidate', rules: [], reasons: [], expected_loss: [], requirements: [], variant: null, generator: 'x' },
})

test('every structured layout draws its own structure; arrows are bidirectional only for mutual relations', () => {
  const seen = new Set<string>()
  for (const layout of LAYOUTS) {
    const shapes = structuredLayout({ layout, ...SPEC })
    assert.ok(shapes.length >= 2, layout)
    seen.add(JSON.stringify(shapes.map((s) => s.kind)) + layout)
    const c = countShapes(shapes)
    if (layout === 'experience_link') assert.equal(c.bidirectional, 1)
    else assert.equal(c.bidirectional, 0, `${layout} must not be drawn as mutual`)
    for (const s of shapes) if (s.kind === 'box') assert.ok(s.x >= 0 && s.x + s.w <= 340, `${layout} box inside the canvas`)
  }
  assert.equal(seen.size, LAYOUTS.length)
  assert.equal(countShapes(structuredLayout({ layout: 'overlap', ...SPEC })).arrows, 0) // overlap is a shared region, not a flow
  assert.equal(structuredLayout({ layout: 'sequence', ...SPEC }).filter((s) => s.kind === 'box').length, 2)
  assert.ok(structuredLayout({ layout: 'overlap', ...SPEC, hedge: true }).some((s) => s.kind === 'text' && s.lines[0] === '?'))
})

test('delivery schedules keep the same states but drop all motion under reduced motion', () => {
  for (const d of ['static', 'gradual', 'progressive', 'contextual', 'expiring'] as const) {
    const reduced = deliverySchedule(d, { reducedMotion: true })
    assert.ok(reduced.every((s) => s.transition_ms === 0), d)
    assert.deepEqual(reduced.map((s) => [s.show, s.opacity]), deliverySchedule(d, { reducedMotion: false }).map((s) => [s.show, s.opacity]))
  }
  assert.deepEqual(deliveryTimes(deliverySchedule('gradual', { reducedMotion: false, fadeMs: 600 })), { animation_ms: 600, display_ms: null })
  const exp = deliveryTimes(deliverySchedule('expiring', { reducedMotion: false, fadeMs: 400, displayS: 5 }))
  assert.equal(exp.animation_ms, 800)
  assert.equal(exp.display_ms, 5016)
  assert.equal(deliverySchedule('contextual', { reducedMotion: false })[0].show, 'previous')
})

test('progressive levels reuse generated pieces only; invalid pieces are skipped', () => {
  const r = { representations: { semantic_anchor: item('semantic_anchor', { text: '부산 러닝' }), action_cue: item('action_cue', { text: '더 묻기' }, 'invalid') } } as unknown as DesignResult
  assert.deepEqual(progressiveLevels(r, D).map((l) => l.source), ['semantic_anchor', 'decomposition.essential_meaning'])
})

test('researcher corrections override but keep the automatic verdict visible', () => {
  const p: Preservation = { components: { action: { status: 'omitted', basis: 'by_design', note: '' }, referent: { status: 'preserved', basis: 'lexical_overlap', note: '' } },
                            essential: ['action', 'referent'], essential_lost: ['action'], constraints_violated: [], kind: 'deterministic_check' }
  assert.deepEqual(essentialLost(p, undefined), ['action'])
  const rows = corrected(p, { action: 'partial' })
  assert.equal(rows[0].automatic, 'omitted')
  assert.equal(rows[0].status, 'partial')
  assert.equal(rows[0].corrected, true)
  assert.deepEqual(essentialLost(p, { action: 'partial', referent: 'contradicted' }), ['referent'])
})

test('stale design responses are dropped', () => {
  assert.equal(acceptDesign({ decomposition_id: 'a' }, 'a', 3, 3), true)
  assert.equal(acceptDesign({ decomposition_id: 'a' }, 'b', 3, 3), false) // another suggestion was locked meanwhile
  assert.equal(acceptDesign({ decomposition_id: 'a' }, 'a', 2, 3), false) // a newer request was sent
  assert.equal(acceptDesign({ decomposition_id: 'a' }, null, 3, 3), false)
})

test('encoding map names the element carrying each component and what was omitted', () => {
  const sym = item('symbolic', { variants: { icon_only: { icons: [{ id: 'question', role: 'action', for: 'ask_more', gloss: '질문하기' }, { id: 'running', role: 'referent', for: '부산 러닝', gloss: '러닝·운동' }] },
                                             icon_label: { label: '부산 러닝' } }, hedge: false })
  const rows = encodingMap(sym, D)
  assert.ok(rows.some((r) => r.element.startsWith('아이콘 question') && r.source === 'vocabulary'))
  assert.ok(encodingMap(item('semantic_anchor', { text: '부산 러닝' }), D).some((r) => r.source === 'omitted'))
  assert.deepEqual(encodingMap(item('relational', null, 'unsupported'), D), [])
  for (const i of sym.spec!.variants.icon_only.icons) assert.ok(ICON_COMPONENTS[i.id], 'allowlisted icon has a local component')
})

test('export is labelled and carries corrections separately', () => {
  const e = buildDesignExport({ script_id: 's', turn: 4, assisted_speaker: 'A', decomposition: {} as never, designs: [], verifications: [],
                                corrections: { symbolic: { action: 'partial' } }, notes: { general: 'n' }, rendering: [] }, '2026-10-19T00:00:00Z')
  assert.equal(e.schema, 'topicflow.explore.design/1')
  assert.match(e.note, /keep out of git/)
  assert.equal(e.corrections.symbolic?.action, 'partial')
})
