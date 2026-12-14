import assert from 'node:assert/strict'
import test from 'node:test'
import { noticeReason, presentation } from '../src/term/presentation.ts'

test('presentation: flowing keeps cards quiet, a lull or silence highlights them', () => {
  assert.equal(presentation('flowing', 2, null), 'quiet')
  assert.equal(presentation('flowing', 2, 7000), 'highlight')
  assert.equal(presentation('needs_help', 1, null), 'highlight')
  assert.equal(presentation('steady', 1, 1000), 'normal')
  assert.equal(presentation('needs_help', 0, 9000), 'empty')
})

test('notice-only display: a common interest or a lull with cards waiting, otherwise stay hidden', () => {
  assert.equal(noticeReason([{ common: false }, { common: true }], 'quiet'), 'common')
  assert.equal(noticeReason([{ common: false }], 'highlight'), 'lull')
  assert.equal(noticeReason([{ common: false }], 'normal'), null)
  assert.equal(noticeReason([], 'empty'), null)
})
