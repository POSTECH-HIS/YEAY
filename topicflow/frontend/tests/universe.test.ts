import assert from 'node:assert/strict'
import test from 'node:test'
import { MAX_K, MIN_K, bounds, centreOn, fit, lerpTransform, rollupLinks, toWorld, withAlpha, zoomAt } from '../src/usermodel/universe.ts'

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
  assert.deepEqual(toWorld(centreOn(50, 60, 2, 800, 600), 400, 300), [50, 60])
  assert.equal(lerpTransform({ k: 1, x: 0, y: 0 }, { k: 4, x: 100, y: 0 }, 0.5).k, 2) // zoom interpolated geometrically
  assert.equal(withAlpha('#ff0000', 0.5), 'rgba(255, 0, 0, 0.5)')
})

test('universe: roll-up links by name or alias', () => {
  const links = rollupLinks([
    { interest_id: 'r', canonical_name: 'K-pop', includes: ['아이유', 'new jeans', 'nobody'] },
    { interest_id: 'a', canonical_name: '아이유' },
    { interest_id: 'b', canonical_name: 'NewJeans', aliases: ['뉴진스'] },
  ])
  assert.deepEqual(links, [['r', 'a'], ['r', 'b']]) // case / spaces ignored; unknown members draw no link
})
