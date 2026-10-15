import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ChatForwarder, resolveSpeaker, type ChatSpeaker, type ForwardItem } from '../src/voice/chatForwarder.ts'

function setup(opts: { fallback?: ChatSpeaker | null; canSend?: () => boolean; fail?: boolean } = {}) {
  let clock = 0
  const timers: { at: number; fn: () => void }[] = []
  const sent: [ChatSpeaker, string][] = []
  let inFlight = false
  const fwd = new ChatForwarder({
    send: async (speaker, text) => {
      inFlight = true
      await Promise.resolve()
      inFlight = false
      if (opts.fail) return false
      sent.push([speaker, text])
      return true
    },
    canSend: opts.canSend ?? (() => !inFlight),
    fallbackSpeaker: () => opts.fallback ?? null,
    holdMs: 4000,
    now: () => clock,
    schedule: (fn, ms) => void timers.push({ at: clock + ms, fn }),
  })
  const advance = async (ms: number) => {
    clock += ms
    for (const t of timers.splice(0).filter((x) => x.at <= clock || (timers.push(x), false))) t.fn()
    await flush()
  }
  return { fwd, sent, advance }
}

const flush = async () => {
  for (let i = 0; i < 20; i++) await Promise.resolve()
}

const item = (key: string, speakerId: string | null, text = key): ForwardItem => ({ key, text, speakerId, correctedSpeaker: null })

test('speaker resolution: correction > model A/B > fallback only without diarization; never invents A/B', () => {
  assert.equal(resolveSpeaker({ ...item('1', 'A'), correctedSpeaker: 'B' }, null), 'B')
  assert.equal(resolveSpeaker(item('1', 'B'), 'A'), 'B')
  assert.equal(resolveSpeaker(item('1', null), 'A'), 'A') // diarization off: manual speaker
  assert.equal(resolveSpeaker(item('1', 'unknown'), 'A'), null) // diarized but unknown: no fallback
  assert.equal(resolveSpeaker({ ...item('1', 'A'), correctedSpeaker: 'unknown' }, null), null)
})

test('finals are forwarded once each, in order, with the diarized speaker', async () => {
  const { fwd, sent } = setup()
  fwd.add(item('s/u1', 'A', '요즘 어떤 연구를 하세요?'))
  fwd.add(item('s/u2', 'B', '저는 인터페이스를 연구해요.'))
  fwd.add(item('s/u2', 'B', '저는 인터페이스를 연구해요.')) // duplicate final event
  fwd.add(item('s/u3', 'B', '특히 상황 인식이요.'))
  await flush()
  assert.deepEqual(sent, [['A', '요즘 어떤 연구를 하세요?'], ['B', '저는 인터페이스를 연구해요.'], ['B', '특히 상황 인식이요.']])
  assert.equal(fwd.records.get('s/u2')!.state, 'sent')
})

test('sends wait while the conversation is busy instead of being dropped', async () => {
  let busy = true
  const { fwd, sent, advance } = setup({ canSend: () => !busy })
  fwd.add(item('k1', 'A'))
  await flush()
  assert.equal(sent.length, 0)
  busy = false
  await advance(300)
  assert.deepEqual(sent, [['A', 'k1']])
})

test('unknown speaker waits for a revision, keeps order, then sends with the revised label', async () => {
  const { fwd, sent, advance } = setup()
  fwd.add(item('k1', 'unknown'))
  fwd.add(item('k2', 'A'))
  await flush()
  assert.equal(sent.length, 0)
  assert.equal(fwd.records.get('k1')!.state, 'waiting_speaker')
  fwd.update('k1', { speakerId: 'B' }) // speaker.revised
  await advance(10)
  assert.deepEqual(sent, [['B', 'k1'], ['A', 'k2']])
})

test('still unknown after the hold time: held (not sent), the queue moves on; researcher can send it explicitly', async () => {
  const { fwd, sent, advance } = setup()
  fwd.add(item('k1', 'unknown'))
  fwd.add(item('k2', 'A'))
  await advance(4000)
  assert.deepEqual(sent, [['A', 'k2']])
  assert.deepEqual(fwd.records.get('k1'), { state: 'held', reason: 'unknown_speaker' })
  fwd.update('k1', { speakerId: 'B' }) // a late revision does not auto-send out of order
  await flush()
  assert.equal(sent.length, 1)
  await fwd.sendNow('k1', 'B')
  assert.deepEqual(sent[1], ['B', 'k1'])
  await fwd.sendNow('k1', 'B') // only once
  assert.equal(sent.length, 2)
})

test('revision after sending is recorded, not re-sent', async () => {
  const { fwd, sent } = setup()
  fwd.add(item('k1', 'A'))
  await flush()
  fwd.update('k1', { correctedSpeaker: 'B' })
  await flush()
  assert.deepEqual(sent, [['A', 'k1']])
  assert.equal(fwd.records.get('k1')!.laterSpeaker, 'B')
})

test('without diarization the selected speaker is used (manual mode)', async () => {
  const { fwd, sent } = setup({ fallback: 'B' })
  fwd.add(item('k1', null))
  await flush()
  assert.deepEqual(sent, [['B', 'k1']])
})

test('failed sends are marked and not retried automatically', async () => {
  const { fwd, sent } = setup({ fail: true })
  fwd.add(item('k1', 'A'))
  await flush()
  assert.equal(sent.length, 0)
  assert.equal(fwd.records.get('k1')!.state, 'failed')
})
