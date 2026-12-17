import assert from 'node:assert/strict'
import test from 'node:test'
import type { UserInterest } from '../src/api/client.ts'
import { koOf, parts } from '../src/i18n.ts'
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
  assert.deepEqual(strengthReasons(capped).map(koOf), ['출처 1곳 · 본 날 4일', '한 채널에서만 나왔어요', '근거에 맞춰 등급을 낮췄어요'])
  assert.deepEqual(strengthReasons(capped).map((x) => parts(x).en), ['1 sources · seen on 4 days', 'Comes from a single channel', 'Label lowered to match the evidence'])
})

test('coverage warnings read in Korean with English', () => {
  const w = parts(coverageText('history ends 2026-09-03, before study end 2026-10-13'))
  assert.equal(w.ko, '기록이 2026-09-03에서 끝나요 (분석 기간 끝 2026-10-13)')
  assert.equal(w.en, 'History ends 2026-09-03 (analysis period ends 2026-10-13)')
  assert.equal(coverageText('something new'), 'something new')
})
