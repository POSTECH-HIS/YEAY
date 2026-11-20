import assert from 'node:assert/strict'
import test from 'node:test'
import type { UserInterest } from '../src/api/client.ts'
import { bi, parts, plain } from '../src/i18n.ts'
import { CATEGORY_LABEL, LABEL_TEXT, STATE_LABEL, evidenceSummary } from '../src/usermodel/view.ts'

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

test('evidence summary shows counts only, never titles', () => {
  const s = evidenceSummary(interest('1', '러닝', ['hobbies_activities'], 0.7))
  assert.equal(s, bi('근거 3개 · 채널 2곳 · (좋아요 2, 시청 기록 1)', '3 records · 2 channels · (Likes 2, Watch history 1)'))
})

test('profiler interests: label instead of a percentage, support days in the summary', () => {
  const p = interest('9', '에스파', ['entertainment_media'], 0.8, {
    confidence_breakdown: null, confidence_label: 'high', support_days: 6, evidence_count: 2,
    evidence_sources: { watch_history: 1, music_history: 1 },
  })
  assert.equal(evidenceSummary(p), bi('근거 2개 · 관찰 6일 · (시청 기록 1, YouTube Music 1)', '2 records · seen on 6 days · (Watch history 1, YouTube Music 1)'))
  assert.equal(LABEL_TEXT.medium, bi('근거 보통', 'Moderate evidence'))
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

test('profile labels carry both languages', () => {
  assert.deepEqual(parts(CATEGORY_LABEL.cultural), { ko: '문화적 취향', en: 'Cultural affinities' })
  assert.equal(plain(STATE_LABEL.rejected), '아니에요 · Not me')
  assert.equal(parts(LABEL_TEXT.high).en, 'Strong evidence')
})
