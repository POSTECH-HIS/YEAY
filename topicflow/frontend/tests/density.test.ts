// Encoding-density matrix helpers. Fixture: the backend's build_matrix output for the test decomposition and the
// test texts (tests/fixtures/density_matrix.json; regenerated from backend/tests/test_explore_density.py:matrix()).
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { acceptDensity, coverageRows, encodingRows, filterCells, isFlowSpec, type DensityCell, type MeaningComponent } from '../src/explore/density.ts'

const m = JSON.parse(readFileSync(new URL('./fixtures/density_matrix.json', import.meta.url), 'utf8')) as { cells: DensityCell[]; components: MeaningComponent[] }
const all = { modalities: ['text', 'icon_only', 'icon_text', 'pictographic_flow'] as const, densities: ['low', 'medium', 'high'] as const,
              granularities: ['phrase', 'one_sentence', 'two_sentences', 'full_response'] as const }
const f = (o: Partial<{ modalities: string[]; densities: string[]; granularities: string[] }>) =>
  ({ modalities: [...all.modalities], densities: [...all.densities], granularities: [...all.granularities], ...o }) as Parameters<typeof filterCells>[1]

test('only valid combinations are drawn; unsupported ones are listed separately with a reason', () => {
  const { shown, unsupported } = filterCells(m.cells, f({}))
  assert.ok(shown.length > 0 && unsupported.length > 0)
  assert.ok(shown.every((c) => c.status !== 'unsupported' && (c.spec !== null || c.status === 'unavailable' || c.status === 'error')))
  assert.ok(unsupported.every((c) => c.reason && c.spec === null))
  assert.equal(shown.length + unsupported.length, m.cells.length)
})

test('the three controls are independent; granularity does not apply to icon-only or flows', () => {
  const onlyIcons = filterCells(m.cells, f({ modalities: ['icon_only'], granularities: ['two_sentences'] }))
  assert.ok(onlyIcons.shown.length >= 1 && onlyIcons.shown.every((c) => c.modality === 'icon_only' && c.granularity === null))
  const lowText = filterCells(m.cells, f({ modalities: ['text'], densities: ['low'], granularities: ['phrase', 'one_sentence', 'two_sentences'] }))
  assert.deepEqual(lowText.shown.map((c) => c.id), ['text:low:phrase'])
  // the baseline is a reference without a density: it stays available next to any density when selected
  assert.ok(filterCells(m.cells, f({ modalities: ['text'], densities: ['low'] })).shown.some((c) => c.baseline))
  assert.ok(lowText.unsupported.some((c) => c.id === 'text:low:one_sentence'))
  const baseline = filterCells(m.cells, f({ modalities: ['text'], densities: [], granularities: ['full_response'] }))
  assert.deepEqual(baseline.shown.map((c) => c.id), ['text:-:full_response']) // the baseline has no density
})

test('coverage rows name every intended component, omissions with their reason', () => {
  const flow = m.cells.find((c) => c.id === 'pictographic_flow:high:-')!
  const rows = coverageRows(flow, m.components)
  const intended = rows.filter((r) => r.status !== 'not_intended' && r.status !== 'extra')
  assert.deepEqual(intended.map((r) => r.component.id).sort(), [...flow.intended].sort())
  assert.ok(intended.filter((r) => r.status === 'omitted').every((r) => r.reason.length > 0))
  assert.ok(intended.some((r) => r.status === 'partial')) // pictograms count as partial: their reading is untested
})

test('encoding rows are read from the spec: sentences with components, icons with ambiguities, flow operator and arrows', () => {
  const two = m.cells.find((c) => c.id === 'text:high:two_sentences')!
  const rows = encodingRows(two, m.components)
  assert.equal(rows.length, 2)
  assert.ok(rows[1].carries.length > 1)
  const icon = encodingRows(m.cells.find((c) => c.id === 'icon_only:medium:-')!, m.components)
  assert.ok(icon.every((r) => r.note.includes('친숙도 untested')))
  const flowCell = m.cells.find((c) => c.id === 'pictographic_flow:medium:-')!
  assert.ok(isFlowSpec(flowCell.spec))
  const fr = encodingRows(flowCell, m.components)
  assert.ok(fr[0].element.startsWith('연산자 direction') && fr.some((r) => r.element.startsWith('화살표')))
})

test('a density response for another decomposition or an older request is not shown', () => {
  assert.equal(acceptDensity({ decomposition_id: 'a' }, 'a', 3, 3), true)
  assert.equal(acceptDensity({ decomposition_id: 'a' }, 'b', 3, 3), false)
  assert.equal(acceptDensity({ decomposition_id: 'a' }, 'a', 2, 3), false)
  assert.equal(acceptDensity({ decomposition_id: 'a' }, null, 3, 3), false)
})
