import assert from 'node:assert/strict'
import test from 'node:test'
import type { UserInterest } from '../src/api/client.ts'
import { layoutMap } from '../src/usermodel/mapLayout.ts'
import { coverageText, interestState, stateCounts, strengthDots, strengthReasons, usableNow } from '../src/usermodel/view.ts'

const CATS = ['hobbies_activities', 'entertainment_media', 'learning', 'cultural', 'lifestyle'] as const

function mk(n: number, extra: Partial<UserInterest> = {}): UserInterest {
  return {
    interest_id: `i_${n}`, canonical_name: `관심사 ${n}`, categories: [extra.categories?.[0] ?? CATS[1]], related_topics: [],
    evidence_ids: [], evidence_count: 2, evidence_sources: {}, confidence: 0.6, confidence_breakdown: null,
    engagement_type: 'content_consumption', first_seen: null, last_seen: null, recency_days: null, user_confirmed: false,
    validation: null, validated_at: null, status: 'active', visibility: 'private', origin: 'inferred', user_edited_fields: [],
    inferred_at: '', updated_at: '', confidence_label: 'medium', support_days: 2 + (n % 30), ...extra,
  }
}

test('map: all five fixed categories, every interest placed once, no overlapping nodes in a 41-interest profile', () => {
  // like real sample 2: 36 media, 4 cultural, 1 hobby
  const items = [...Array.from({ length: 36 }, (_, n) => mk(n)), ...[36, 37, 38, 39].map((n) => mk(n, { categories: ['cultural'] })),
    mk(40, { categories: ['hobbies_activities'] })]
  const m = layoutMap(items)
  assert.deepEqual(m.clusters.map((c) => c.category), [...CATS])
  assert.equal(m.clusters.find((c) => c.category === 'learning')!.count, 0)  // empty categories stay visible
  assert.equal(new Set(m.nodes.map((n) => n.id)).size, 41)
  for (let a = 0; a < m.nodes.length; a++) {
    for (let b = a + 1; b < m.nodes.length; b++) {
      const p = m.nodes[a], q = m.nodes[b]
      assert.ok(Math.hypot(p.x - q.x, p.y - q.y) >= p.r + q.r, `${p.id} overlaps ${q.id}`)
    }
  }
  assert.equal(m.nodes.filter((n) => n.label).length <= 5 * 5, true)  // labels bounded per cluster
  const [x0, y0, w, h] = m.viewBox
  for (const n of m.nodes) assert.ok(n.x - n.r >= x0 && n.x + n.r <= x0 + w && n.y - n.r >= y0 && n.y + n.r + 14 <= y0 + h, `${n.id} outside`)
})

test('map: edges only from roll-up members that exist, by name or alias', () => {
  const kpop = mk(1, { canonical_name: 'K-pop', categories: ['cultural'], includes: ['에스파', 'IU', '없는 관심사'] })
  const esp = mk(2, { canonical_name: '에스파' })
  const iu = mk(3, { canonical_name: '아이유', aliases: ['IU'] })
  const run = mk(4, { canonical_name: '러닝', categories: ['hobbies_activities'] })
  const { edges } = layoutMap([kpop, esp, iu, run])
  assert.deepEqual(edges, [{ from: 'i_1', to: 'i_2' }, { from: 'i_1', to: 'i_3' }])  // nothing invented, none for 러닝
})

test('states, usability and strength reasons follow the server data', () => {
  const hidden = mk(1, { status: 'disabled', validation: 'confirmed' })
  assert.equal(interestState(hidden), 'hidden')  // hidden wins over the answer
  assert.equal(usableNow(hidden, 0.35), false)
  assert.equal(usableNow(mk(2, { validation: 'rejected' }), 0.35), false)
  assert.equal(usableNow(mk(3, { confidence: 0.3, confidence_label: 'low' }), 0.35), false)
  assert.equal(usableNow(mk(4), 0.35), true)  // unanswered + medium: used as inferred
  assert.deepEqual(stateCounts([hidden, mk(5), mk(6, { validation: 'unsure' })]), { unanswered: 1, confirmed: 0, unsure: 1, rejected: 0, hidden: 1 })
  assert.equal(strengthDots(mk(7, { confidence_label: 'high' })), 3)
  const capped = mk(8, { confidence_label: 'low', quality: { sources: 1, support_days: 4, top_share: 1, flags: ['single_source', 'description_echo'], label_before: 'high' } })
  assert.deepEqual(strengthReasons(capped), ['출처 1곳 · 본 날 4일', '한 채널에서만 나왔어요', '근거에 맞춰 등급을 낮췄어요'])
})

test('coverage warnings read in Korean', () => {
  assert.equal(coverageText('history ends 2026-09-03, before study end 2026-10-13'), '기록이 2026-09-03에서 끝나요 (분석 기간 끝 2026-10-13)')
  assert.equal(coverageText('something new'), 'something new')
})

test('recommendation map shows evidence dots, never a percentage', async () => {
  const { confidenceDots, SOURCE_TEXT } = await import('../src/term/model.ts')
  assert.deepEqual([0.9, 0.8, 0.6, 0.3].map(confidenceDots), ['●●●', '●●●', '●●○', '●○○'])
  assert.equal(SOURCE_TEXT.imported, 'YouTube 기록 (Takeout)')
})
