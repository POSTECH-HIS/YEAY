import assert from 'node:assert/strict'
import test from 'node:test'
import type { Category, Universe, UserInterest } from '../src/api/client.ts'
import { RINGS, bandOf, orbitLayout, sectors } from '../src/usermodel/orbit.ts'
import { clearestAngle } from '../src/usermodel/universePaint.ts'

const CATS: Category[] = ['hobbies_activities', 'entertainment_media', 'learning', 'cultural', 'lifestyle']

function interest(id: string, cat: Category, extra: Partial<UserInterest> = {}): UserInterest {
  return {
    interest_id: id, canonical_name: id, categories: [cat], related_topics: [], evidence_ids: [], evidence_count: 2,
    evidence_sources: {}, confidence: 0.6, confidence_breakdown: null, engagement_type: 'unknown', first_seen: null,
    last_seen: null, recency_days: null, user_confirmed: false, validation: null, validated_at: null, status: 'active',
    visibility: 'private', origin: 'inferred', user_edited_fields: [], inferred_at: '', updated_at: '', confidence_label: 'medium',
    support_days: 5, ...extra,
  }
}

function universe(items: UserInterest[]): Universe {
  return {
    revision: 1, algorithm: 'x', from_cache: true, compute_ms: 0, anchors: {}, neighbours: {}, regions: {},
    nodes: items.map((i, n) => ({ interest_id: i.interest_id, x: Math.cos(n) * 50, y: Math.sin(n) * 50, r: 6, category: i.categories[0] })),
    records: items.flatMap((i) => [0, 1, 2].map((k) => ({ evidence_id: `${i.interest_id}-${k}`, interest_id: i.interest_id, kind: k ? 'video' : 'channel', days: 2, x: 0, y: 0, dots: [[0, 0]] as [number, number][] }))),
  }
}

test('orbit: direction is the category, distance is how sure, every record is one satellite', () => {
  const items = [
    interest('confirmed', 'entertainment_media', { validation: 'confirmed', user_confirmed: true, confidence: 0.9 }),
    interest('used', 'entertainment_media', { confidence: 0.6 }),
    interest('thin', 'cultural', { confidence: 0.3, confidence_label: 'low' }),
    ...Array.from({ length: 30 }, (_, n) => interest(`e${n}`, 'entertainment_media')),
  ]
  const min = 0.35
  assert.deepEqual([bandOf(items[0], min), bandOf(items[1], min), bandOf(items[2], min)], [0, 1, 2])
  const { u, meta } = orbitLayout(universe(items), items, min)
  assert.equal(u.nodes.length, items.length) // nobody lost
  const sec = new Map(meta.sectors.map((s) => [s.category, s]))
  for (const n of u.nodes) {
    const i = items.find((x) => x.interest_id === n.interest_id)!
    const band = bandOf(i, min)
    const r = Math.hypot(n.x, n.y)
    assert.ok(r >= RINGS[band] && r <= RINGS[band + 1], `${n.interest_id} in its ring`)
    const s = sec.get(n.category)!
    let a = Math.atan2(n.y, n.x)
    while (a < s.a0) a += Math.PI * 2
    assert.ok(a <= s.a1, `${n.interest_id} inside its sector`)
  }
  // no two stars on top of each other
  for (const a of u.nodes) for (const b of u.nodes) if (a !== b) assert.ok(Math.hypot(a.x - b.x, a.y - b.y) > 8, 'stars apart')
  assert.deepEqual(meta.records.used, { channel: 1, video: 2 }) // satellites: one per record, by kind
  assert.ok(u.records.every((r) => r.dots.length === 0)) // no dust cloud any more
  assert.deepEqual(Object.keys(u.regions).sort(), [...CATS].sort()) // every category has its sector, even when empty
})

test('orbit: sectors cover the circle in order, a big category does not swallow the rest', () => {
  const s = sectors({ entertainment_media: 34, cultural: 4, hobbies_activities: 3 })
  assert.deepEqual(s.map((x) => x.category), CATS)
  for (let n = 1; n < s.length; n++) assert.ok(s[n].a0 > s[n - 1].a1) // a gap between neighbours
  const span = (c: Category) => { const x = s.find((y) => y.category === c)!; return x.a1 - x.a0 }
  assert.ok(span('entertainment_media') < Math.PI * 1.2)
  assert.ok(span('learning') > 0.1) // empty, still visible
})

test('orbit: ring names go where no star is', () => {
  const a = clearestAngle([0, 0.2, 0.4, Math.PI / 2])
  const far = (x: number) => Math.min(...[0, 0.2, 0.4, Math.PI / 2].map((s) => Math.abs(((x - s + Math.PI * 3) % (Math.PI * 2)) - Math.PI)))
  assert.ok(far(a) > 2, `clear angle ${a}`)
})
