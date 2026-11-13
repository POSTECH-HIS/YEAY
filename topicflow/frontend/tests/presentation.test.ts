import assert from 'node:assert/strict'
import test from 'node:test'
import { presentation } from '../src/term/presentation.ts'

test('presentation: flowing keeps cards quiet, a lull or silence highlights them', () => {
  assert.equal(presentation('flowing', 2, null), 'quiet')
  assert.equal(presentation('flowing', 2, 7000), 'highlight')
  assert.equal(presentation('needs_help', 1, null), 'highlight')
  assert.equal(presentation('steady', 1, 1000), 'normal')
  assert.equal(presentation('needs_help', 0, 9000), 'empty')
})
