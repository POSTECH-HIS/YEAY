import assert from 'node:assert/strict'
import test from 'node:test'
import { appRole, countdown, deviceLabel, joinUrl, micAllowedAt, parseJoinHash, parseTermHash } from '../src/term/model.ts'
import { qrMatrix, qrPath } from '../src/term/qr.ts'

const TOKEN = 'Abc_DEF-ghi0123456789xyzXYZ0123456789abcdE'

test('QR link: the join token comes only from #join=<token>', () => {
  assert.equal(parseJoinHash(`#join=${TOKEN}`), TOKEN)
  assert.equal(parseJoinHash('#join=short'), null)
  assert.equal(parseJoinHash(`#join=${TOKEN}&x=1`), null)
  assert.equal(parseJoinHash(`#phone/join=${TOKEN}`), null)
  assert.equal(parseJoinHash('#phone'), null)
})

test('QR address: MOBILE_BASE_URL when configured, else the dashboard origin', () => {
  const j = { join_path: `/#join=${TOKEN}`, base_url: null }
  assert.equal(joinUrl(j, 'http://localhost:8000'), `http://localhost:8000/#join=${TOKEN}`)
  assert.equal(joinUrl({ ...j, base_url: 'https://yeay.example:8443/' }, 'http://localhost:8000'), `https://yeay.example:8443/#join=${TOKEN}`)
})

test('microphone needs a secure context: https or loopback http', () => {
  assert.equal(micAllowedAt('http://localhost:8000/#join=x'), true)
  assert.equal(micAllowedAt('http://127.0.0.1:8000/'), true)
  assert.equal(micAllowedAt('https://192.168.0.10:8443/'), true)
  assert.equal(micAllowedAt('http://192.168.0.10:8000/'), false)
  assert.equal(micAllowedAt('not a url'), false)
})

test('roles: the access token is the operator; a device token alone is a phone', () => {
  assert.equal(appRole('access', null), 'operator')
  assert.equal(appRole('access', 'device'), 'operator')
  assert.equal(appRole(null, 'device'), 'mobile')
  assert.equal(appRole(null, null), 'none')
})

test('phone routes: only 대화 and 기록 (no profile screen on a phone)', () => {
  assert.equal(parseTermHash('#phone/profile').tab, 'live')
  assert.equal(parseTermHash('#phone/history').tab, 'history')
})

test('countdown and device label', () => {
  assert.equal(countdown(300_000), '5:00')
  assert.equal(countdown(61_500), '1:02')
  assert.equal(countdown(-5), '0:00')
  assert.equal(deviceLabel('Mozilla/5.0 (Linux; Android 14; Pixel 8)'), 'Android 휴대폰')
  assert.equal(deviceLabel('Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)'), 'iPhone')
})

test('QR matrix: a valid symbol size with the three finder patterns', () => {
  const m = qrMatrix(`http://localhost:8000/#join=${TOKEN}`)
  const n = m.length
  assert.ok(n >= 21 && (n - 17) % 4 === 0, `size ${n}`)
  const finder = (r: number, c: number) =>
    [0, 6].every((i) => m[r + i].slice(c, c + 7).every(Boolean)) && m[r + 2][c + 2] && m[r + 3][c + 3] && !m[r + 1][c + 1]
  assert.ok(finder(0, 0) && finder(0, n - 7) && finder(n - 7, 0))
  const { d, size } = qrPath(m)
  assert.equal(size, n + 8)
  assert.equal(d.split('M').length - 1, m.flat().filter(Boolean).length)
})
