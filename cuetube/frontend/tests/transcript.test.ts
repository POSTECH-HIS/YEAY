import assert from 'node:assert/strict'
import test from 'node:test'
import type { ServerEvent } from '../src/voice/liveVoiceClient.ts'
import { applyTranscript, MAX_UTTERANCES, type Utterance } from '../src/voice/transcript.ts'

const ev = (x: Record<string, unknown>) => ({ session_id: 's1', ...x }) as unknown as ServerEvent

test('transcript: partials replace text in order, the final commits once, stale revisions are ignored', () => {
  let u: Utterance[] = []
  u = applyTranscript(u, ev({ type: 'vad.speech_start', utterance_id: 'u1' }))
  u = applyTranscript(u, ev({ type: 'transcript.partial', utterance_id: 'u1', revision: 2, text: '안녕하' }))
  u = applyTranscript(u, ev({ type: 'transcript.partial', utterance_id: 'u1', revision: 1, text: '안' }))
  assert.equal(u[0].text, '안녕하')
  u = applyTranscript(u, ev({ type: 'transcript.final', utterance_id: 'u1', text: '안녕하세요' }))
  u = applyTranscript(u, ev({ type: 'transcript.partial', utterance_id: 'u1', revision: 9, text: 'late' }))
  assert.deepEqual(u.map((x) => [x.text, x.final]), [['안녕하세요', true]])
})

test('transcript: an empty result closes the utterance; memory stays bounded in a long conversation', () => {
  let u: Utterance[] = applyTranscript([], ev({ type: 'vad.speech_start', utterance_id: 'u0' }))
  u = applyTranscript(u, ev({ type: 'transcript.empty', utterance_id: 'u0', reason: 'no_speech' }))
  assert.equal(u[0].final, true)
  for (let i = 1; i <= 500; i++) {
    u = applyTranscript(u, ev({ type: 'vad.speech_start', utterance_id: `u${i}` }))
    u = applyTranscript(u, ev({ type: 'transcript.final', utterance_id: `u${i}`, text: `발화 ${i}` }))
  }
  assert.equal(u.length, MAX_UTTERANCES)
  assert.equal(u.at(-1)?.text, '발화 500')
})
