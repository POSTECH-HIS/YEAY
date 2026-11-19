import assert from 'node:assert/strict'
import test from 'node:test'
import {
  MAX_K, MIN_K, bounds, centreOn, fit, hit, labelBudget, lerpTransform, overlaps, placeLabels, regionTitleAt, toWorld,
  nodeAt, recordAt, rollupLinks, withAlpha, zoomAt, type LabelCandidate,
} from '../src/usermodel/universe.ts'

test('universe: fit shows the whole world centred; zoom keeps the pointer fixed and stays clamped', () => {
  const box = bounds([{ x: -100, y: -50 }, { x: 300, y: 150, r: 10 }])
  const t = fit(box, 800, 600, 20)
  const [cx, cy] = toWorld(t, 400, 300)
  assert.ok(Math.abs(cx - (box.x + box.w / 2)) < 1e-6 && Math.abs(cy - (box.y + box.h / 2)) < 1e-6)
  assert.ok(box.w * t.k <= 760 + 1e-6 && box.h * t.k <= 560 + 1e-6)
  const z = zoomAt(t, 2, 123, 77)
  const before = toWorld(t, 123, 77), after = toWorld(z, 123, 77)
  assert.ok(Math.abs(before[0] - after[0]) < 1e-9 && Math.abs(before[1] - after[1]) < 1e-9)
  assert.equal(zoomAt(t, 1e6, 0, 0).k, MAX_K)
  assert.equal(zoomAt(t, 1e-6, 0, 0).k, MIN_K)
  const c = centreOn(50, 60, 2, 800, 600)
  assert.deepEqual(toWorld(c, 400, 300), [50, 60])
  const mid = lerpTransform({ k: 1, x: 0, y: 0 }, { k: 4, x: 100, y: 0 }, 0.5)
  assert.equal(mid.k, 2) // zoom interpolated geometrically
})

test('universe: label density grows with zoom; the overview shows only representative labels', () => {
  assert.equal(labelBudget(1, 1, 41), 8)
  assert.ok(labelBudget(1.5, 1, 41) > labelBudget(1, 1, 41))
  assert.equal(labelBudget(5, 1, 41), 41)
  assert.equal(labelBudget(1, 1, 3), 3)
})

test('universe: placed labels never overlap each other or other nodes, stay inside, and forced ones always place', () => {
  const cands: LabelCandidate[] = []
  for (let n = 0; n < 40; n++) cands.push({ id: `i${n}`, sx: 100 + (n % 8) * 40, sy: 100 + Math.floor(n / 8) * 30, r: 6, w: 70, h: 20, priority: 40 - n })
  cands.push({ id: 'sel', sx: 140, sy: 130, r: 6, w: 70, h: 20, priority: 0, forced: true })
  const view = { x: 0, y: 0, w: 600, h: 400 }
  const placed = placeLabels(cands, 41, view, cands.map((c) => ({ sx: c.sx, sy: c.sy, r: c.r })))
  assert.ok(placed.some((p) => p.id === 'sel'))
  for (let a = 0; a < placed.length; a++) for (let b = a + 1; b < placed.length; b++) assert.ok(!overlaps(placed[a].box, placed[b].box), `${placed[a].id}/${placed[b].id}`)
  for (const p of placed) if (p.id !== 'sel') assert.ok(p.box.x >= 0 && p.box.y >= 0 && p.box.x + p.box.w <= 600 && p.box.y + p.box.h <= 400)
  assert.ok(placed.length < cands.length) // a dense cluster drops labels instead of stacking them
  const few = placeLabels(cands.slice(0, 40), 5, view)
  assert.equal(few.length, 5)
  const order = few.map((p) => Number(p.id.slice(1)))
  assert.equal(order[0], 0) // the most important label always places
  assert.deepEqual(order, [...order].sort((a, b) => a - b)) // then by priority; crowded ones are skipped, not stacked
})

test('universe: hit-testing picks the closest node within its radius; helpers', () => {
  const nodes = [{ id: 'a', x: 0, y: 0, r: 5 }, { id: 'b', x: 8, y: 0, r: 5 }]
  assert.equal(hit(nodes, 5, 0, 0)?.id, 'b')
  assert.equal(hit(nodes, 50, 50, 1), null)
  assert.equal(withAlpha('#3b5bdb', 0.5), 'rgba(59, 91, 219, 0.5)')
  const at = regionTitleAt([[[0, 0], [10, 0], [10, 10], [0, 10]]])
  assert.ok(at && Math.abs(at.x - 5) < 1e-9 && at.y === 0)
})

test('universe: roll-up links by name or alias; node and record picking at a zoom', () => {
  const links = rollupLinks([
    { interest_id: 'r', canonical_name: 'K-pop', includes: ['아이유', 'new jeans', 'nobody'] },
    { interest_id: 'a', canonical_name: '아이유' },
    { interest_id: 'b', canonical_name: 'NewJeans', aliases: ['뉴진스'] },
  ])
  assert.deepEqual(links, [['r', 'a'], ['r', 'b']]) // case / spaces ignored; unknown members draw no link
  const nodes = [{ id: 'a', x: 0, y: 0, r: 4 }, { id: 'b', x: 40, y: 0, r: 4 }]
  assert.equal(nodeAt(nodes, 1, 2, 0, 0)?.id, 'a')
  assert.equal(nodeAt(nodes, 1, 20, 0, 4), null)
  assert.equal(nodeAt(nodes, 4, 41, 0, 0)?.id, 'b') // screen-size discs: still hit when zoomed in
  const recs = [{ id: 'e', x: 100, y: 100, dots: new Array(16).fill([0, 0]) }]
  assert.equal(recordAt(recs, 1, 105, 100)?.id, 'e')
  assert.equal(recordAt(recs, 1, 130, 100), null)
})
