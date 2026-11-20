import assert from 'node:assert/strict'
import test from 'node:test'
import type { Category, Universe, UserInterest } from '../src/api/client.ts'
import { LAND, rasterize, squarify, territoryLayout } from '../src/usermodel/territory.ts'

function interest(id: string, cat: Category): UserInterest {
  return {
    interest_id: id, canonical_name: id, categories: [cat], related_topics: [], evidence_ids: [], evidence_count: 2,
    evidence_sources: {}, confidence: 0.6, confidence_breakdown: null, engagement_type: 'unknown', first_seen: null,
    last_seen: null, recency_days: null, user_confirmed: false, validation: null, validated_at: null, status: 'active',
    visibility: 'private', origin: 'inferred', user_edited_fields: [], inferred_at: '', updated_at: '', support_days: 5,
  }
}

function universe(items: UserInterest[]): Universe {
  const pos = (i: UserInterest, n: number): [number, number] => [(n % 7) * 40 + (i.categories[0] === 'cultural' ? 600 : 0), Math.floor(n / 7) * 40]
  return {
    revision: 1, algorithm: 'x', from_cache: true, compute_ms: 0, anchors: {}, neighbours: {}, regions: {},
    nodes: items.map((i, n) => ({ interest_id: i.interest_id, x: pos(i, n)[0], y: pos(i, n)[1], r: 10, category: i.categories[0] })),
    records: items.map((i, n) => {
      const [x, y] = pos(i, n)
      return { evidence_id: `r${n}`, interest_id: i.interest_id, kind: 'video', days: 3, x, y, spread: 10, dots: [[x + 3, y + 2], [x - 4, y]] as [number, number][] }
    }),
  }
}

test('territory: the treemap fills the land exactly, areas follow the weights', () => {
  const tiles = squarify([{ item: 'a', weight: 34 }, { item: 'b', weight: 4 }, { item: 'c', weight: 3 }], LAND)
  const area = tiles.reduce((s, t) => s + t.w * t.h, 0)
  assert.ok(Math.abs(area - LAND.w * LAND.h) < 1)
  const a = tiles.find((t) => t.item === 'a')!, b = tiles.find((t) => t.item === 'b')!
  assert.ok(Math.abs((a.w * a.h) / (b.w * b.h) - 34 / 4) < 0.01)
  for (const t of tiles) assert.ok(t.x >= LAND.x - 1e-6 && t.y >= LAND.y - 1e-6 && t.x + t.w <= LAND.x + LAND.w + 1e-6 && t.y + t.h <= LAND.y + LAND.h + 1e-6)
})

test('territory: every interest lands in its own category tile, apart from the others; dots move with it', () => {
  const items = [...Array.from({ length: 20 }, (_, n) => interest(`e${n}`, 'entertainment_media')), ...Array.from({ length: 4 }, (_, n) => interest(`c${n}`, 'cultural'))]
  const { u, meta } = territoryLayout(universe(items), items)
  assert.equal(u.nodes.length, items.length)
  for (const n of u.nodes) {
    const t = meta.territories.find((x) => x.category === n.category)!
    assert.ok(n.x >= t.x && n.x <= t.x + t.w && n.y >= t.y && n.y <= t.y + t.h, `${n.interest_id} in its tile`)
  }
  for (const a of u.nodes) for (const b of u.nodes) if (a !== b) assert.ok(Math.hypot(a.x - b.x, a.y - b.y) > 15, 'apart')
  // the same number of real dots, each still next to its own interest
  assert.equal(u.records.reduce((s, r) => s + r.dots.length, 0), items.length * 2)
  for (const r of u.records) {
    const n = u.nodes.find((x) => x.interest_id === r.interest_id)!
    for (const [x, y] of r.dots) assert.ok(Math.hypot(x - n.x, y - n.y) < 12)
  }
})

test('territory: the land belongs to the nearest interest, so the categories are contiguous', () => {
  const nodes = [
    { interest_id: 'a', x: 0, y: 0, r: 10, category: 'learning' as Category },
    { interest_id: 'b', x: 200, y: 0, r: 10, category: 'cultural' as Category },
  ]
  const r = rasterize(nodes, 4, 90)
  const at = (wx: number, wy: number) => r.owner[Math.floor((wy - r.y0) / r.cell) * r.cols + Math.floor((wx - r.x0) / r.cell)]
  assert.equal(at(10, 0), 0)
  assert.equal(at(190, 0), 1)
  assert.equal(at(100, 400), undefined) // outside the grid
  assert.equal(at(-150, -150 + 50), -1) // sea beyond the coast
  assert.ok(r.centre.learning && r.centre.cultural && r.centre.learning.x < r.centre.cultural.x)
  assert.ok(r.bounds.learning!.x < -60 && r.bounds.cultural!.x + r.bounds.cultural!.w > 260)
})
