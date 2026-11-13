import assert from 'node:assert/strict'
import test from 'node:test'
import type { ReplayLaneStep, ReplayStep } from '../src/api/client.ts'
import { changedRows, median, presentation, summarizeLane, triggerLabel } from '../src/yeay/view.ts'

function lane(id: string, extra: Partial<ReplayLaneStep> = {}): ReplayLaneStep {
  return {
    lane_id: id, ran: true, held: false, trigger: 'first', status: 'ok', error_type: null, latency_ms: 1000, wall_ms: 1100, stages_ms: null,
    kept_shown: false, current_topic: '여행', transition: 'start', personalization: 'used', flow: { state: 'steady', reason: 'neutral' },
    suggestions: [], links: [], ...extra,
  }
}
const step = (index: number, lanes: ReplayLaneStep[]): ReplayStep => ({ index, speaker: 'A', text: 't', lanes })

test('presentation: flowing keeps cards quiet, a lull or silence highlights them', () => {
  assert.equal(presentation('flowing', 2, null), 'quiet')
  assert.equal(presentation('flowing', 2, 7000), 'highlight')
  assert.equal(presentation('needs_help', 1, null), 'highlight')
  assert.equal(presentation('steady', 1, 1000), 'normal')
  assert.equal(presentation('needs_help', 0, 9000), 'empty')
})

test('trigger labels', () => {
  assert.equal(triggerLabel('held:too_short'), '대기: 발화 부족')
  assert.equal(triggerLabel('question'), '질문 감지')
  assert.equal(triggerLabel('held:weird'), '유지: weird')
  assert.equal(triggerLabel(null), '—')
})

test('lane summary counts rounds, holds, distinct personal cards and median latency', () => {
  const yt = { id: '1', topic: '여행지 사진', type: 'bridging' as const, source: 'youtube' as const, explanation: null, interest: null, connection_type: null, engagement: null }
  const ctx = { ...yt, id: '2', topic: '다음 여행', source: 'context' as const }
  const steps = [
    step(0, [lane('p', { ran: false, held: true, trigger: 'held:too_short', latency_ms: null })]),
    step(1, [lane('p', { suggestions: [yt, ctx], latency_ms: 1000 })]),
    step(2, [lane('p', { ran: false, held: true, suggestions: [yt, ctx], latency_ms: null })]),
    step(3, [lane('p', { suggestions: [yt], latency_ms: 3000 })]),
  ]
  assert.deepEqual(summarizeLane(steps, 'p'), { rounds: 2, held: 2, errors: 0, personalCards: 1, distinctTopics: 2, medianLatencyMs: 2000 })
  assert.deepEqual(changedRows(steps, 'p').map((r) => r.step.index), [1, 3])
  assert.equal(median([]), null)
})
