import assert from 'node:assert/strict'
import test from 'node:test'
import type { Category, UniverseData, UserInterest } from '../src/api/client.ts'
import { LAND, cellAt, r2, squarify, tileLayout } from '../src/usermodel/territory.ts'

function interest(id: string, cat: Category): UserInterest {
  return {
    interest_id: id, canonical_name: id, categories: [cat], related_topics: [], evidence_ids: [], evidence_count: 2,
    evidence_sources: {}, confidence: 0.6, confidence_breakdown: null, engagement_type: 'unknown', first_seen: null,
    last_seen: null, recency_days: null, user_confirmed: false, validation: null, validated_at: null, status: 'active',
    visibility: 'private', origin: 'inferred', user_edited_fields: [], inferred_at: '', updated_at: '', support_days: 5,
  }
}

function data(items: UserInterest[], plays: (n: number) => number): UniverseData {
  return {
    revision: 1, algorithm: 'tiles-v1', neighbours: {},
    nodes: items.map((i) => ({ interest_id: i.interest_id, category: i.categories[0] })),
    records: items.map((i, n) => ({ evidence_id: `r${n}`, interest_id: i.interest_id, kind: 'video', days: 3, plays: plays(n), shown: Math.min(plays(n), 160) })),
  }
}

test('tiles: the treemap fills the land exactly, areas follow the weights', () => {
  const tiles = squarify([{ item: 'a', weight: 34 }, { item: 'b', weight: 4 }, { item: 'c', weight: 3 }], LAND)
  assert.ok(Math.abs(tiles.reduce((s, t) => s + t.w * t.h, 0) - LAND.w * LAND.h) < 1)
  const a = tiles.find((t) => t.item === 'a')!, b = tiles.find((t) => t.item === 'b')!
  assert.ok(Math.abs((a.w * a.h) / (b.w * b.h) - 34 / 4) < 0.01)
})

test('tiles: categories are tiles that grow with plays, interests are sub-tiles inside them, one dot per recorded play', () => {
  const items = [...Array.from({ length: 12 }, (_, n) => interest(`e${n}`, 'entertainment_media')), interest('c0', 'cultural'), interest('c1', 'cultural')]
  const plays = (n: number) => (n < 12 ? 40 : 200) // the cultural records have more plays than the cap
  const { u, meta } = tileLayout(data(items, plays), items)
  assert.equal(meta.cells.length, items.length)
  // every sub-tile inside its own category's tile; sub-tiles do not overlap
  for (const c of meta.cells) {
    const t = meta.tiles.find((x) => x.category === c.category)!
    assert.ok(c.x >= t.x - 1e-6 && c.y >= t.y - 1e-6 && c.x + c.w <= t.x + t.w + 1e-6 && c.y + c.h <= t.y + t.h + 1e-6)
  }
  for (const a of meta.cells) for (const b of meta.cells) {
    if (a === b) continue
    const ox = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x), oy = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y)
    assert.ok(ox <= 1e-6 || oy <= 1e-6, 'sub-tiles apart')
  }
  // dots: exactly the shown plays (cap 160), each near its own interest's sub-tile
  assert.equal(u.records.reduce((s, r) => s + r.dots.length, 0), 12 * 40 + 2 * 160)
  for (const r of u.records) {
    const c = meta.cells.find((x) => x.id === r.interest_id)!
    for (const [x, y] of r.dots) assert.ok(x >= c.x - 0.05 * c.w && x <= c.x + 1.05 * c.w && y >= c.y - 0.05 * c.h && y <= c.y + 1.05 * c.h)
  }
  // tile area grows with plays, softened (plays^0.6 per interest, summed): 12 x 40^0.6 vs 2 x 160^0.6
  const area = (cat: Category) => { const t = meta.tiles.find((x) => x.category === cat)!; return t.w * t.h }
  assert.ok(Math.abs(area('entertainment_media') / area('cultural') - (12 * 40 ** 0.6) / (2 * 160 ** 0.6)) < 0.01)
  // picking by sub-tile
  const c0 = meta.cells.find((x) => x.id === 'c0')!
  assert.equal(cellAt(meta.cells, c0.x + c0.w / 2, c0.y + c0.h / 2)?.id, 'c0')
  assert.equal(cellAt(meta.cells, -50, -50), null)
})

test('tiles: the dot fill is even (low-discrepancy), not a grid', () => {
  const pts = Array.from({ length: 400 }, (_, n) => r2(n + 1))
  const quad = [0, 0, 0, 0]
  for (const [x, y] of pts) quad[(x < 0.5 ? 0 : 1) + (y < 0.5 ? 0 : 2)]++
  for (const q of quad) assert.ok(Math.abs(q - 100) < 12, `quadrant ${q}`)
})
