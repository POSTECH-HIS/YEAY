import assert from 'node:assert/strict'
import test from 'node:test'
import type { UserInterest } from '../src/api/client.ts'
import { LABEL_TEXT, confidenceBand, evidenceSummary, groupByCategory, interestBand, recencyLabel, topicTrail, usable } from '../src/usermodel/view.ts'

function interest(id: string, name: string, cats: UserInterest['categories'], confidence: number, extra: Partial<UserInterest> = {}): UserInterest {
  return {
    interest_id: id, canonical_name: name, categories: cats, related_topics: [], evidence_ids: [], evidence_count: 3,
    evidence_sources: { liked_video: 2, watch_history: 1 }, confidence,
    confidence_breakdown: { distinct_items: 3, distinct_channels: 2, source_types: ['liked_video'], reliability: 1, volume: 0.4, diversity: 0.3,
      concentration: 0.5, specificity: 1, recency: 1, user_confirmed: false, formula: '', weights_version: 'conf-v1' },
    engagement_type: 'content_consumption', first_seen: null, last_seen: null, recency_days: 3, user_confirmed: false,
    status: 'active', visibility: 'private', origin: 'inferred', user_edited_fields: [], inferred_at: '', updated_at: '', ...extra,
  }
}

test('groups multi-label interests under every category, keeps empty categories, disabled last', () => {
  const groups = groupByCategory([
    interest('1', '일본 여행', ['lifestyle', 'cultural'], 0.7),
    interest('2', '카페', ['lifestyle'], 0.9, { status: 'disabled' }),
    interest('3', '인테리어', ['lifestyle'], 0.5),
  ])
  assert.equal(groups.length, 5)
  const lifestyle = groups.find((g) => g.category === 'lifestyle')!
  assert.deepEqual(lifestyle.items.map((i) => i.canonical_name), ['일본 여행', '인테리어', '카페'])
  assert.deepEqual(groups.find((g) => g.category === 'cultural')!.items.map((i) => i.interest_id), ['1'])
  assert.equal(groups.find((g) => g.category === 'learning')!.items.length, 0)
})

test('confidence bands and usability follow the server threshold', () => {
  assert.equal(confidenceBand(0.8, 0.35), 'high')
  assert.equal(confidenceBand(0.4, 0.35), 'medium')
  assert.equal(confidenceBand(0.3, 0.35), 'low')
  assert.equal(usable(interest('1', 'x', ['learning'], 0.3), 0.35), false)
  assert.equal(usable(interest('1', 'x', ['learning'], 0.9, { status: 'disabled' }), 0.35), false)
})

test('evidence summary shows counts only, never titles', () => {
  const s = evidenceSummary(interest('1', '러닝', ['hobbies_activities'], 0.7))
  assert.equal(s, '근거 3개 · 채널 2곳 · (좋아요 2, 시청 기록 1)')
})

test('recency and topic trail', () => {
  assert.equal(recencyLabel(null), '날짜 없음')
  assert.equal(recencyLabel(10), '최근')
  assert.equal(recencyLabel(800), '2.2년 전 (오래됨)')
  const trail = topicTrail([{ topic: 'a', from_turn: 1 }, { topic: 'b', from_turn: 3 }, { topic: 'c', from_turn: 6 }], 2)
  assert.deepEqual(trail, [{ topic: 'b', turn: 3 }, { topic: 'c', turn: 6 }])
})

test('profiler interests: label instead of a percentage, support days in the summary', () => {
  const p = interest('9', '에스파', ['entertainment_media'], 0.8, {
    confidence_breakdown: null, confidence_label: 'high', support_days: 6, evidence_count: 2,
    evidence_sources: { watch_history: 1, music_history: 1 },
  })
  assert.equal(evidenceSummary(p), '근거 2개 · 관찰 6일 · (시청 기록 1, YouTube Music 1)')
  assert.equal(interestBand(p, 0.35), 'high')
  const low = { ...p, confidence: 0.3, confidence_label: 'low' as const }
  assert.equal(interestBand(low, 0.35), 'low')  // shown, not used until confirmed
  assert.equal(interestBand({ ...low, user_confirmed: true, confidence: 0.9 }, 0.35), 'high')
  assert.equal(LABEL_TEXT.medium, '근거 보통')
})

test('google revocation: only a confirmed answer reads as revoked; a failure says the grant may remain', async () => {
  const { revocationNotice } = await import('../src/api/revocation.ts')
  assert.equal(revocationNotice('none'), null)
  assert.equal(revocationNotice(null), null)
  assert.equal(revocationNotice('revoked')?.warn, false)
  assert.match(revocationNotice('revoked')!.text, /취소했어요/)
  assert.equal(revocationNotice('already_invalid')?.warn, false)
  const failed = revocationNotice('failed')!
  assert.equal(failed.warn, true)
  assert.doesNotMatch(failed.text, /취소했어요/)
  assert.match(failed.text, /myaccount\.google\.com\/permissions/)
})
