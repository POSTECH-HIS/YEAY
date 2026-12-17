import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { fileURLToPath } from 'node:url'
import { parts, serverText } from '../src/i18n.ts'
import { SERVER_EN, serverEn } from '../src/serverEn.ts'

// The backend files whose Korean sentences reach the screen through the API (src/serverEn.ts names each one).
const BACKEND = [
  'topics/recommender.py', 'topics/rank.py', 'chat/service.py', 'chat/participants.py', 'chat/routes.py',
  'chat/voice_bridge.py', 'chat/devices.py', 'usermodel/service.py', 'usermodel/jobs.py', 'usermodel/routes.py',
  'usermodel/schemas.py', 'profiler/upload.py', 'profiler/adapter.py', 'profiler/schema.py', 'profiler/culture.py',
  'profiler/assess.py', 'voice/routes.py', 'voice/session.py', 'youtube/routes.py', 'profile/service.py', 'profile/store.py',
]

function backendSource(): string {
  return BACKEND.map((f) => {
    const src = readFileSync(fileURLToPath(new URL(`../../backend/app/${f}`, import.meta.url)), 'utf8')
    // Python joins adjacent literals ("a "\n "b" == "a b"): join them here too, so a wrapped sentence matches
    return src.replace(/(["'])\s*\n\s*\1/g, '')
  }).join('\n')
}

test('serverEn: every Korean key still occurs verbatim as a string literal in the backend', () => {
  const src = backendSource()
  const stale = Object.keys(SERVER_EN).filter((ko) => !src.includes(`"${ko}"`) && !src.includes(`'${ko}'`))
  assert.deepEqual(stale, [], 'sentences changed or removed in the backend: update src/serverEn.ts')
  for (const [ko, en] of Object.entries(SERVER_EN)) {
    assert.ok(en.trim(), `no English for ${ko}`)
    assert.doesNotMatch(en.replace('시청 기록.html', ''), /[가-힣]/, `Korean left in the English of ${ko}`) // a file name may stay
  }
})

test('serverText: a known server sentence comes back in both languages; an unknown one stays Korean', () => {
  const s = serverText('아직 추천할 만한 주제가 뚜렷하지 않아요.')
  assert.deepEqual(parts(s), { ko: '아직 추천할 만한 주제가 뚜렷하지 않아요.', en: 'No clear topic to suggest yet.' })
  assert.equal(parts(serverText(' 기록 불러오기 ')).en, 'Loading records') // trimmed
  assert.equal(serverText('모르는 문장'), '모르는 문장')
  assert.equal(serverText(null), '')
  assert.equal(serverText(serverText('완료')), serverText('완료')) // already bilingual: unchanged
})

test('serverEn patterns: sentences the backend builds with f-strings', () => {
  assert.equal(serverEn('프로필 3'), 'Profile 3')
  assert.equal(serverEn('A님, 몇 초 동안 편하게 말해 주세요.'), 'A, please speak naturally for a few seconds.')
  assert.equal(serverEn('B님의 목소리를 등록했어요 (목소리 2).'), "Registered B's voice (voice 2).")
  assert.equal(serverEn('이 목소리는 이미 AY님으로 등록되어 있어요. 같은 분이 다시 말했다면 YE님이 말해 주세요. 두 분이 각자 말했는데도 이렇게 나오면 두 목소리가 하나로 들린 거예요: ‘다시 등록’을 눌러 주세요.'),
    'This voice is already registered as AY. If the same person spoke again, YE, please speak. If you each spoke and still see this, your two voices were heard as one: tap ‘Enrol again’.')
  assert.equal(serverEn('목소리 1: AY님으로 정했어요.'), 'Voice 1 is now AY.')
  assert.equal(serverEn('지금 대화(여행)에서 이어지는 심화 주제'),
    'A deepening topic following on from the current conversation (여행)')
  assert.equal(serverEn("내 YouTube 관심사 '러닝'(근거 4개, 채널 2곳)에서 고른 주제"),
    "A topic picked from my YouTube interest '러닝' (4 pieces of evidence, 2 channels)")
  assert.equal(serverEn("A의 YouTube 관심사 '요리'(근거 3개)와 지금 대화(여행)의 연결: 같은 대상"),
    "Link between A's YouTube interest '요리' (3 pieces of evidence) and the current conversation (여행): Same person or work")
  assert.equal(serverEn('B님의 관심사와 지금 대화의 연결 (공개하지 않은 관심사)'),
    "Link between B's interests and the current conversation (interest not shared)")
  assert.equal(serverEn('채널 · 영상 기록 6개(출처 2곳, 모두 9일)에서 반복해서 나타난 관심사예요.'),
    'An interest that kept appearing in 6 records (channels, videos) from 2 sources over 9 days.')
})

test('serverEn patterns: the fixed Korean around the placeholders is still what the backend writes', () => {
  const src = backendSource()
  for (const piece of ['님, 몇 초 동안 편하게 말해 주세요.', '님의 목소리를 등록했어요 (목소리 ', '로 등록되어 있어요. ',
    '에서 이어지는 ', '에서 고른 주제', '의 연결: ', '님의 관심사와 지금 대화의 연결 (공개하지 않은 관심사)',
    '반복해서 나타난 관심사예요.', '출처 {sources}곳, 모두 {i.support_days}일', '근거 {n}개', ', 채널 {ch}곳']) {
    assert.ok(src.includes(piece), `backend no longer writes: ${piece}`)
  }
})
