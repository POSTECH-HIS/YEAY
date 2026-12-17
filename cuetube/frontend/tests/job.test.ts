import assert from 'node:assert/strict'
import test from 'node:test'
import type { BuildJob } from '../src/api/client.ts'
import { bi, koOf, parts } from '../src/i18n.ts'
import { QUIET_WARN_MS, durationParts, jobActivity, jobExplaining, jobHeadline } from '../src/usermodel/job.ts'

const base: BuildJob = { status: 'running', slot: 's', stage: null, progress: 0, error: null, model_calls: 3, model_tokens: 0 }
const now = Date.parse('2026-11-19T12:00:00Z')

test('job: headline and activity come only from what the server reported', () => {
  assert.deepEqual(jobHeadline({ ...base }), { title: bi('분석 중', 'Analysing'), tone: 'run' })
  assert.equal(jobHeadline({ ...base, waiting: 'live_conversation' }).tone, 'wait')
  assert.equal(koOf(jobHeadline({ ...base, status: 'interrupted' }).title), '분석 중단됨')
  const reading = jobActivity({ ...base, updated_at: new Date(now - 30_000).toISOString() }, now)!
  assert.match(reading.text, /입력을 읽는 중/)  // no tokens yet: the model reads its prompt (not "stuck")
  assert.equal(reading.warn, false)
  const writing = jobActivity({ ...base, model_tokens: 412, updated_at: new Date(now - 1000).toISOString() }, now)!
  assert.match(writing.text, /412토큰/)
  assert.match(parts(writing.text).en, /412 tokens/)
  const quiet = jobActivity({ ...base, updated_at: new Date(now - QUIET_WARN_MS - 1000).toISOString() }, now)!
  assert.equal(quiet.warn, true)  // long silence is said plainly, never shown as progress
  assert.match(parts(quiet.text).en, /no response for 2m 31s/)
  assert.match(jobActivity({ ...base, waiting: 'live_conversation' }, now)!.text, /녹음/)
  assert.equal(jobHeadline({ ...base, waiting: 'model_busy' }).tone, 'wait')
  assert.match(jobActivity({ ...base, waiting: 'model_busy' }, now)!.text, /끝나면 바로 시작/)
  assert.equal(jobActivity({ ...base, status: 'done' }, now), null)
  assert.deepEqual(durationParts(689_285), { ko: '11분 29초', en: '11m 29s' })
  assert.deepEqual(durationParts(42_000), { ko: '42초', en: '42s' })
  assert.equal(parts(jobHeadline({ ...base, status: 'done' }).title).en, 'Analysis done')
})

test('job: after the save the profile is ready and only descriptions are being written', () => {
  const stage = (key: string, state: 'done' | 'active' | 'pending') => ({ key, label: key, state, done: null, total: null }) as never
  const saved = { ...base, stages: [stage('save', 'done'), stage('explain', 'active')] }
  assert.equal(jobExplaining(saved), true)
  assert.match(jobHeadline(saved).title, /프로필 준비됨/)
  assert.equal(jobExplaining({ ...base, stages: [stage('candidates', 'active'), stage('explain', 'pending')] }), false)
  assert.equal(jobExplaining({ ...saved, status: 'done' }), false)
  assert.equal(jobExplaining(null), false)
  // a pause for a live conversation is still said first
  assert.equal(jobHeadline({ ...saved, waiting: 'live_conversation' }).tone, 'wait')
})
