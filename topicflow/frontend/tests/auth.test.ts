import assert from 'node:assert/strict'
import test from 'node:test'
import { needsTokenGate, onUnauthorized, reportUnauthorized } from '../src/api/auth.ts'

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

test('phone pass: the phone screen prefers its pass over a stale access token; other screens never send it', async () => {
  const { pickToken } = await import('../src/api/auth.ts')
  assert.equal(pickToken(true, 'pass', 'stale-token'), 'pass')
  assert.equal(pickToken(true, null, 'token'), 'token')
  assert.equal(pickToken(true, null, null), null)
  assert.equal(pickToken(false, 'pass', 'token'), 'token')
  assert.equal(pickToken(false, 'pass', null), null)
})
