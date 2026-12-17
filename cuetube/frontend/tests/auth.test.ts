import assert from 'node:assert/strict'
import test from 'node:test'
import { needsTokenGate, onUnauthorized, reportUnauthorized, stored } from '../src/api/auth.ts'

test('token gate: shown when the server requires a token and none is stored', () => {
  assert.equal(needsTokenGate(true, null, false), true)
  assert.equal(needsTokenGate(true, '', false), true)
})

test('token gate: hidden when a token is stored, or the server needs none, or health is unknown', () => {
  assert.equal(needsTokenGate(true, 'abc', false), false)
  assert.equal(needsTokenGate(false, null, false), false)
  assert.equal(needsTokenGate(undefined, null, false), false)
})

test('token gate: a rejected (401) token always shows the form, even before health arrives', () => {
  assert.equal(needsTokenGate(true, 'wrong', true), true)
  assert.equal(needsTokenGate(undefined, 'wrong', true), true)
  assert.equal(needsTokenGate(false, null, true), true)
})

test('unauthorized notifier: every listener hears a 401 until it unsubscribes', () => {
  let a = 0
  let b = 0
  const offA = onUnauthorized(() => (a += 1))
  const offB = onUnauthorized(() => (b += 1))
  reportUnauthorized()
  offA()
  reportUnauthorized()
  offB()
  reportUnauthorized()
  assert.equal(a, 1)
  assert.equal(b, 2)
})

test('login failure: 401 is a wrong ID/password, 429 a lockout, anything else a server problem', async () => {
  const { loginFailure } = await import('../src/api/auth.ts')
  assert.equal(loginFailure(401), 'invalid')
  assert.equal(loginFailure(429), 'locked')
  assert.equal(loginFailure(500), 'error')
  assert.equal(loginFailure(404), 'error')
})

test('a token stored under the name of before the rename (TopicFlow) is moved to the new key, once', () => {
  const mem = new Map<string, string>()
  const ls = { getItem: (k: string) => mem.get(k) ?? null, setItem: (k: string, v: string) => void mem.set(k, v), removeItem: (k: string) => void mem.delete(k) }
  ;(globalThis as { localStorage?: unknown }).localStorage = ls
  try {
    mem.set('topicflow.device_token', 'dev-1')
    const t = stored('cuetube.device_token', 'topicflow.device_token')
    assert.equal(t.get(), 'dev-1')
    assert.deepEqual([...mem.entries()], [['cuetube.device_token', 'dev-1']])
    mem.set('topicflow.device_token', 'stale')
    assert.equal(t.get(), 'dev-1') // the new key wins
    t.set(null)
    assert.equal(mem.has('cuetube.device_token'), false)
  } finally {
    delete (globalThis as { localStorage?: unknown }).localStorage
  }
})
