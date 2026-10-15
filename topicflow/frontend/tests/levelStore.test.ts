import assert from 'node:assert/strict'
import { test } from 'node:test'
import { LevelStore, levelPercent } from '../src/audio/levelStore.ts'

test('level store notifies subscribers and stops after unsubscribe', () => {
  const store = new LevelStore()
  let calls = 0
  const off = store.subscribe(() => calls++)
  store.set(0.04, 0.2)
  assert.deepEqual(store.get(), { level: 0.04, peak: 0.2 })
  assert.equal(calls, 1)
  const snapshot = store.get()
  assert.equal(store.get(), snapshot) // stable between updates (required by useSyncExternalStore)
  off()
  store.set(0, 0)
  assert.equal(calls, 1)
})

test('meter width keeps the formula the dashboard used before (sqrt scaling x140, capped at 100)', () => {
  for (const lv of [0, 0.0001, 0.01, 0.04, 0.2, 0.51, 1]) assert.equal(levelPercent(lv), Math.min(100, Math.round(Math.sqrt(lv) * 140)))
  assert.equal(levelPercent(1), 100)
})
