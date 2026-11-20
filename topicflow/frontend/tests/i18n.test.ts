import assert from 'node:assert/strict'
import test from 'node:test'
import { bi, koOf, parts, plain } from '../src/i18n.ts'

test('i18n: one string holds Korean and English, and reads well even when not split', () => {
  const s = bi('진행', 'Live')
  assert.deepEqual(parts(s), { ko: '진행', en: 'Live' })
  assert.equal(plain(s), '진행 · Live')
  assert.equal(koOf(s), '진행')
  assert.match(s, /진행.*·.*Live/)  // rendered unsplit it is still both languages
  assert.deepEqual(parts('그냥 데이터'), { ko: '그냥 데이터', en: '' })
  assert.equal(bi('데이터', ''), '데이터')
})
