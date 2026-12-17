import assert from 'node:assert/strict'
import test from 'node:test'
import type { SharedSession, Suggestion } from '../src/api/client.ts'
import { bi, parts } from '../src/i18n.ts'
import { LIVE_STATUS_LABEL, oauthResultMessage, SOURCE_LABEL, sourceLabel, VALIDATION_LABEL } from '../src/term/model.ts'
import { FLOW_LABEL } from '../src/term/presentation.ts'
import { flowRows, HELD_REASON, initialPair, roundPipeline, personNames, personTags, speakerLabel, unassignedVoices } from '../src/term/model.ts'
import { cardView, progressSteps, newer, parseSse, parseTermHash, phoneGuide, reconnectDelay, stableCards, termHash, topicBands } from '../src/term/model.ts'

function session(extra: Partial<SharedSession> = {}): SharedSession {
  return {
    session_id: 'abcdefgh12', created_at: '', updated_at: '', turns: [], current_topic: null, suggestions: [], recommendation: null,
    condition: 'context_youtube', context: null, traces: null, participants: null, pair: [], version: 1, status: 'active',
    live_status: 'created', ended_at: null, active: true, generating: false, display: 'cards', progress: null, voice: null, ...extra,
  }
}

const interest = (participant: 'A' | 'B', name: string | null, extra = {}) => ({
  participant, interest_id: name ? `s_${name}` : null, name, data_source: 'imported' as const, confidence: 0.7, evidence_count: 3,
  evidence_sources: {}, engagement: null, connection: { type: 'exact', matched_terms: [], matched_turns: [5], mentioned_by: ['A'], bridge: null },
  partner_link: null, ...extra,
})

function card(topic: string, it: ReturnType<typeof interest> | null): Suggestion {
  return {
    topic, type: 'bridging', reason: null, basis: 'conversation', interest: null, video_id: null, id: 'aaaaaaaaaa', source: it ? 'youtube' : 'context',
    explanation: 'e', connection_type: null, related_interest_ids: [], context_turns: [], engagement: null, score: null, factors: null,
    provenance: { generated_at: '', model_generated: { topic, type: 'bridging', cited_turns: [5, 9], cited_interest: null },
      verified: { conversation: [{ n: 5, speaker: 'A', text: '러닝해요' }], interest: it }, unverified_claims: ['turn 9'], basis: 'conversation' },
  }
}

test('SSE parser keeps partial events and skips keepalives', () => {
  const { events, rest } = parseSse(': keepalive\n\nevent: session\ndata: {"a":1}\n\nevent: ended\ndata: {}\n\nevent: sess')
  assert.deepEqual(events, [{ event: 'session', data: '{"a":1}' }, { event: 'ended', data: '{}' }])
  assert.equal(rest, 'event: sess')
  assert.equal(reconnectDelay(0), 1000)
  assert.equal(reconnectDelay(10), 10_000)
})

test('newer state wins regardless of arrival order', () => {
  assert.ok(newer(null, session()))
  assert.ok(!newer(session({ version: 5 }), session({ version: 4 })))
  assert.ok(newer(session({ version: 5 }), session({ version: 5 })))
})

test("routes never carry the current session (the server's active session is the truth)", () => {
  assert.deepEqual(parseTermHash('#phone'), { view: 'phone', tab: 'live', id: null })
  assert.deepEqual(parseTermHash('#phone/history/abcdefgh12'), { view: 'phone', tab: 'history', id: 'abcdefgh12' })
  assert.deepEqual(parseTermHash('#phone/abcdefgh12/B'), { view: 'phone', tab: 'live', id: null }) // old per-session link
  assert.deepEqual(parseTermHash(''), { view: 'operator', tab: 'live', id: null })
  assert.deepEqual(parseTermHash('#replay'), { view: 'operator', tab: 'live', id: null }) // removed screens
  assert.deepEqual(parseTermHash('#profile'), { view: 'operator', tab: 'profile', id: null })
  assert.deepEqual(parseTermHash('#operator/explain/0123456789?s=abcdefgh12'), { view: 'operator', tab: 'live', id: '0123456789' }) // removed tab
  assert.deepEqual(parseTermHash('#operator/profile/i_0000002a'), { view: 'operator', tab: 'profile', id: 'i_0000002a' })
  assert.deepEqual(parseTermHash('#operator/history/bad id!'), { view: 'operator', tab: 'history', id: null })
  assert.equal(termHash({ view: 'phone', tab: 'history', id: 'abcdefgh12' }), '#phone/history/abcdefgh12')
  assert.equal(termHash({ view: 'operator', tab: 'profile', id: 'i_0000002a' }), '#operator/profile/i_0000002a')
  assert.equal(termHash({ view: 'phone', tab: 'live', id: 'ignored' }), '#phone')
})

test('stable cards: kept cards keep their place, new ones are appended and marked, at most three', () => {
  const sug = (id: string) => ({ id, topic: id }) as Suggestion
  let r = stableCards([], [sug('a'), sug('b')])
  assert.deepEqual(r.ids, ['a', 'b'])
  assert.deepEqual([...r.fresh], ['a', 'b'])
  r = stableCards(r.ids, [sug('c'), sug('b'), sug('a')]) // the model reordered and added one
  assert.deepEqual(r.ids, ['a', 'b', 'c'])
  assert.deepEqual([...r.fresh], ['c'])
  r = stableCards(r.ids, [sug('d'), sug('e'), sug('c'), sug('f')])
  assert.deepEqual(r.ids, ['c', 'd', 'e'])
})

test('the phone guide line follows real state, honestly', () => {
  const base = { live: 'ready' as const, mic: 'off' as const, connection: 'live', voiceAvailable: true, enrolled: 0, diarization: null, generating: false, bound: 2 }
  assert.match(phoneGuide(base), /대화 시작/)
  assert.match(phoneGuide({ ...base, live: 'paused' }), /일시정지/)
  assert.match(phoneGuide({ ...base, connection: 'reconnecting' }), /다시 연결/)
  assert.match(phoneGuide({ ...base, live: 'ended' }), /끝난 세션/)
  assert.match(phoneGuide({ ...base, voiceAvailable: false }), /음성 인식/)
  // enrollment is optional: listening without it says "talk now", and only offers enrollment
  const unenrolled = phoneGuide({ ...base, mic: 'on', live: 'recording', diarization: true })
  assert.match(unenrolled, /편하게 대화하세요/)
  assert.match(unenrolled, /선택/)
  assert.match(phoneGuide({ ...base, mic: 'on', live: 'recording', diarization: true, generating: true }), /고르는 중/)
  assert.match(phoneGuide({ ...base, mic: 'on', live: 'recording', diarization: true, enrolled: 2, generating: true }), /고르는 중/)
  assert.match(phoneGuide({ ...base, mic: 'on', live: 'recording', diarization: false }), /확인 불가/)
  assert.match(phoneGuide({ ...base, bound: 0 }), /연결되지 않았어요/)
})

test('card view says whose interest, keeps redaction and unverified claims', () => {
  const own = cardView(card('여행지 러닝', interest('A', '러닝')))
  assert.equal(own.ownerLabel, bi('A의 관심사', "A's interest")) // one shared phone: whose interest, never "mine"
  assert.equal(own.sourceKind, 'imported')
  assert.deepEqual(own.unverified, ['turn 9'])
  const partner = cardView(card('사진 명소', interest('B', null, { redacted: true })))
  assert.equal(partner.ownerLabel, bi('B의 관심사 (비공개)', "B's interest (private)"))
  assert.ok(partner.redacted)
  const conv = cardView(card('방학 계획', null))
  assert.equal(conv.ownerLabel, bi('대화에서', 'From the conversation'))
  assert.equal(conv.owner, null)
  const both = cardView(card('여행', interest('A', '여행', { partner_link: { kind: 'same', bridge: null, partner_interest: '여행' } })))
  assert.equal(both.partner, bi("B도 '여행'에 관심이 있어요", "B is also into '여행'"))
  const near = cardView(card('캠핑 준비물', interest('A', '캠핑', { partner_link: { kind: 'related', bridge: null, partner_interest: '등산' } })))
  assert.equal(near.partner, bi("B의 '등산'와 비슷한 관심사예요", "Close to B's '등산'"))
  const priv = cardView(card('여행지 러닝', interest('A', '러닝', { partner_link: null })))
  assert.equal(priv.partner, null) // a link to the partner's private interest is not sent to the phone: nothing is said about it
})

test('progress steps reflect real state only', () => {
  const empty = progressSteps(session())
  assert.ok(empty.every((s) => !s.done || s.key === 'sources') && !empty.find((s) => s.key === 'profiles')!.done)
  const p = { speaker: 'A' as const, kind: 'imported' as const, ref: 'abcdef12', label: 'A', interest_count: 1, has_model: true, note: '',
    interests: [{ id: 'A:s_1', name: '러닝', categories: ['hobbies_activities'], confidence: 0.7, evidence_count: 4, engagement: 'x', related_topics: [], confirmed: false, validation: null, visibility: 'private' as const }] }
  const s = session({
    participants: { A: p, B: { ...p, speaker: 'B', kind: 'none', interests: [] } },
    turns: [{ speaker: 'A', text: 't', timestamp: '', source: 'text' }],
    suggestions: [card('여행지 러닝', interest('A', 's_1'.slice(2)))],
  })
  const done = Object.fromEntries(progressSteps(s).map((x) => [x.key, x.done]))
  assert.deepEqual(done, { profiles: true, sources: true, transcript: true, topic: false, connections: false, suggestions: true, evidence: true })
  assert.deepEqual(topicBands(session({ context: { current_topic: 'b', recent_topics: [], topic_history: [{ topic: 'a', from_turn: 1, to_turn: 2 }, { topic: 'b', from_turn: 3, to_turn: 5 }],
    topic_transition: 'shift', mentioned_entities: [], expressed_interests: [], recent_questions: [], conversation_direction: null, opportunities: [], based_on_turn_count: 5 } })),
  [{ topic: 'a', from: 1, to: 2, current: false }, { topic: 'b', from: 3, to: 5, current: true }])
})

test('speaker labels never invent a participant; oauth redirect results are read from the hash', async () => {
  const { speakerLabel, oauthResultMessage, parseTermHash: parse } = await import('../src/term/model.ts')
  const base = { text: 't', timestamp: '', source: 'asr' as const }
  assert.deepEqual(speakerLabel({ ...base, speaker: 'A', speaker_status: 'confirmed', speaker_confidence: 0.92 }), { text: 'A', tone: 'A', detail: bi('자동 · 92%', 'Auto · 92%') })
  assert.equal(speakerLabel({ ...base, speaker: 'U', voice: '1', speaker_reason: 'not_enrolled' }).text, bi('화자 1', 'Voice 1'))
  assert.equal(speakerLabel({ ...base, speaker: 'U', voice: null, speaker_reason: 'multiple_speakers' }).detail, bi('동시 발화', 'Overlapping speech'))
  assert.equal(speakerLabel({ ...base, speaker: 'B', source: 'text' }).detail, bi('입력', 'Typed'))
  assert.match(oauthResultMessage('#operator/abcdefgh12?oauth=connected') ?? '', /연결했어요/)
  assert.equal(oauthResultMessage('#operator'), null)
  assert.deepEqual(parse('#operator?oauth=denied'), { view: 'operator', tab: 'live', id: null })
})

test('UI labels and guide lines carry both Korean and English', () => {
  const both = (x: string) => { const { ko, en } = parts(x); assert.ok(/[가-힣]/.test(ko) && /[A-Za-z]/.test(en), x) }
  for (const table of [LIVE_STATUS_LABEL, SOURCE_LABEL, VALIDATION_LABEL, FLOW_LABEL]) Object.values(table).forEach(both)
  const base = { live: 'ready' as const, mic: 'off' as const, connection: 'live', voiceAvailable: true, enrolled: 0, diarization: null, generating: false, bound: 2 }
  both(phoneGuide(base))
  both(phoneGuide({ ...base, mic: 'on', live: 'recording', diarization: true, enrolled: 2 }))
  both(oauthResultMessage('#operator?oauth=denied')!)
  both(oauthResultMessage('#operator?oauth=weird')!)
  progressSteps(session()).forEach((st) => both(st.label))
  assert.equal(parts(LIVE_STATUS_LABEL.paused).en, 'Paused')
})

test('cards carry the detailed reason as the server rendered it (pending until the second call returns)', () => {
  const base = { topic: '여행지 러닝', type: 'bridging', reason: null, basis: 'conversation', interest: null, id: 's1', source: 'context',
    explanation: null, connection_type: null, related_interest_ids: [], context_turns: [], engagement: null, score: null, factors: null } as const
  assert.equal(cardView({ ...base } as never).why, null)
  assert.deepEqual(cardView({ ...base, rationale: { status: 'pending' } } as never).why, { status: 'pending' })
  const ready = cardView({ ...base, rationale: { status: 'ready', conversation: 'B의 2번 발화', interests: '', why_now: '지금' } } as never)
  assert.equal(ready.why?.status, 'ready')
  assert.equal(ready.why?.conversation, 'B의 2번 발화')
})

test('stored sessions with a source kind this screen does not know (retired demo personas) still get a label', () => {
  // the history page crashed (blank screen) on parts(undefined) for sessions bound to the retired 'demo' kind
  assert.equal(sourceLabel('imported'), SOURCE_LABEL.imported)
  assert.equal(sourceLabel(undefined), SOURCE_LABEL.none)
  assert.equal(parts(sourceLabel('demo')).en, 'Retired demo')
  assert.ok(parts(sourceLabel('something-new')).ko)
})

test('no common ground is said on the dashboard; a card carries the pair’s answer', () => {
  const rec = { status: 'ok', based_on_turn_count: 4, error_type: null, message: null, request_id: null, model: null, latency_ms: null,
    context_turn_count: null, personalization: 'used', used_interests: null, condition: 'context_youtube', trigger: null, held: false } as const
  const none = progressSteps(session({ recommendation: { ...rec, pair_state: 'none' } })).find((x) => x.key === 'connections')!
  assert.match(parts(none.detail).ko, /공통 관심사 없음/)
  assert.match(parts(none.detail).en, /None in common/)
  const shared = progressSteps(session({ recommendation: { ...rec, pair_state: 'shared' } })).find((x) => x.key === 'connections')!
  assert.equal(shared.detail, bi('없음', 'None'))
  assert.equal(cardView({ ...card('여행지 아침 러닝', null), feedback: 'talked' }).feedback, 'talked')
  assert.equal(cardView(card('여행지 아침 러닝', null)).feedback, null)
})

test('profile first: the new-session step starts from the pair used last, else the first two analysed profiles', () => {
  const prof = (id: string, has_model = true) => ({ id, name: id.toUpperCase(), kind: 'imported' as const, has_model, interest_count: 3, validated_count: 0, revision: 1 })
  const opts = { kinds: {} as never, imported_disabled_reason: null, profiles: [prof('x', false), prof('ay'), prof('ye')] }
  assert.deepEqual(initialPair({ ...opts, last_pair: { A: 'ye', B: 'ay' } }), { A: 'ye', B: 'ay' })
  assert.deepEqual(initialPair({ ...opts, last_pair: { A: null, B: null } }), { A: 'ay', B: 'ye' }) // not analysed: skipped
  assert.deepEqual(initialPair({ ...opts, profiles: [prof('ay')] }), { A: 'ay', B: null }) // one profile: B talk only
  assert.deepEqual(initialPair(null), { A: null, B: null })
})

test('people are called by their profile names; voices nobody was assigned to are offered for naming', () => {
  const participants = {
    A: { speaker: 'A', kind: 'imported', ref: 'a', label: 'AY', interest_count: 3, has_model: true, note: '' },
    B: { speaker: 'B', kind: 'none', ref: null, label: null, interest_count: 0, has_model: false, note: '' },
  } as unknown as SharedSession['participants']
  const names = personNames(participants)
  assert.deepEqual(names, { A: 'AY', B: 'B' }) // nobody bound: the letter
  const turn = (speaker: 'A' | 'B' | 'U', voice: string | null = null) => ({ speaker, text: 'x', source: 'asr', voice, speaker_reason: speaker === 'U' ? 'not_enrolled' : null }) as never
  assert.equal(speakerLabel(turn('A'), names).text, 'AY')
  assert.deepEqual(personTags(participants), { A: 'A·AY', B: 'B' }) // the model's text says A / B: keep the link visible
  assert.equal(speakerLabel(turn('A'), personTags(participants)).text, 'A·AY')
  assert.equal(cardView(card('여행지 러닝', interest('A', '러닝')), personTags(participants)).ownerLabel, bi('A·AY의 관심사', "A·AY's interest"))
  assert.equal(speakerLabel(turn('A')).text, 'A')
  assert.match(speakerLabel(turn('U', '2'), names).text, /화자 2/) // an unassigned voice is never shown as a person
  const v = { attached: true, enrollment: { mapping: { 1: 'A' }, enrolling: null, status: 'done', message: null, heard: {} }, voices: ['1', '2'] } as never
  assert.deepEqual(unassignedVoices(v), ['2'])
  assert.deepEqual(unassignedVoices(null), [])
})

test('flowRows: one readable row per stretch of a topic, the last one current, interest links on their own row', () => {
  const ctx = (h: [string, number, number][]) => ({ current_topic: h[h.length - 1][0], recent_topics: [], topic_transition: 'shift' as const,
    mentioned_entities: [], expressed_interests: [], topic_history: h.map(([topic, from_turn, to_turn]) => ({ topic, from_turn, to_turn })) })
  const s = session({ context: ctx([['숫자 덧셈', 1, 3], ['숫자 덧셈', 4, 4], ['알파벳 모양', 5, 6]]) } as never)
  const rows = flowRows(s)
  assert.deepEqual(rows.map((r) => [r.topic, r.from, r.to, r.current]), [['숫자 덧셈', 1, 4, false], ['알파벳 모양', 5, 6, true]])
  assert.deepEqual(flowRows(null), [])
})

test('the diarizer\'s own reasons get a readable label, not the code', () => {
  const t = { speaker: 'U', speaker_reason: 'no_speaker_activity', speaker_confidence: null, voice: null } as unknown as Parameters<typeof speakerLabel>[0]
  assert.ok(!JSON.stringify(speakerLabel(t)).includes('no_speaker_activity'))
})

test('card source label: the talk, one person, an interest both share, or a lull topic (midterm feedback)', () => {
  const same = cardView(card('여행 사진', interest('A', '여행', { partner_link: { kind: 'same', bridge: null, partner_interest: '여행' } })))
  assert.equal(same.ownerLabel, bi('두 사람 공통 관심사', 'Interest you both share'))
  assert.ok(same.common && !same.fallback)
  const near = cardView(card('캠핑 준비물', interest('A', '캠핑', { partner_link: { kind: 'related', bridge: null, partner_interest: '등산' } })))
  assert.equal(near.ownerLabel, bi('두 사람이 이어지는 관심사', 'Interests of both that connect'))
  assert.ok(!cardView(card('여행지 러닝', interest('A', '러닝'))).common)
  const lull = cardView({ ...card('어릴 때 꿈', null), source: 'fallback' })
  assert.equal(lull.ownerLabel, bi('대화가 멈췄을 때 가벼운 주제', 'Light topic for a lull'))
  assert.ok(lull.fallback && !lull.common)
  const lullOwn = cardView({ ...card('사진의 매력', interest('B', '사진')), source: 'fallback' })
  assert.equal(lullOwn.ownerLabel, bi('대화가 멈췄을 때 · B의 관심사', "For a lull · B's interest"))
})

test('round pipeline: running timers, measured times, held turns and the lull fallback', () => {
  const t0 = Date.parse('2026-12-14T10:00:00Z')
  const iso = (ms: number) => new Date(t0 + ms).toISOString()
  const none = roundPipeline(null, t0)
  assert.deepEqual(none.steps.map((x) => x.state), ['waiting', 'waiting', 'waiting', 'waiting'])
  const running = roundPipeline({ stage: 'generating', turn_count: 4, started_at: iso(0), turn_at: iso(-300) }, t0 + 2500)
  assert.deepEqual(running.steps.map((x) => x.state), ['done', 'active', 'waiting', 'waiting'])
  assert.equal(running.steps[1].detail, bi('2.5초 경과', '2.5 s so far'))
  const explaining = roundPipeline({ stage: 'explaining', turn_count: 4, started_at: iso(0), turn_at: iso(-500), shown_at: iso(4000),
    generation_ms: 4000, status: 'ok', cards: 3 }, t0 + 5000)
  assert.deepEqual(explaining.steps.map((x) => x.state), ['done', 'done', 'done', 'active'])
  assert.equal(explaining.totalMs, 4500)
  assert.equal(explaining.steps[2].detail, bi('카드 3장', '3 cards'))
  const done = roundPipeline({ stage: 'done', turn_count: 4, started_at: iso(0), turn_at: iso(0), shown_at: iso(31000),
    generation_ms: 31000, explain_ms: 14000, status: 'ok', cards: 2 }, t0)
  assert.equal(done.steps[3].detail, bi('14초', '14 s'))
  assert.equal(done.totalMs, 31000)
  const held = roundPipeline({ stage: 'held', turn_count: 5, reason: 'no_new_content', fallback: true }, t0)
  assert.deepEqual(held.steps.map((x) => x.state), ['done', 'skipped', 'done', 'skipped'])
  assert.equal(held.steps[1].detail, HELD_REASON.no_new_content)
  assert.match(held.steps[2].detail, /모델 호출 없음/)
  const failed = roundPipeline({ stage: 'done', turn_count: 5, generation_ms: 900, status: 'error', cards: 2 }, t0)
  assert.equal(failed.steps[2].state, 'skipped')
  const dropped = roundPipeline({ stage: 'done', turn_count: 5, generation_ms: 900, status: 'dropped' }, t0)
  assert.equal(dropped.steps[2].state, 'skipped')
  assert.match(dropped.steps[2].detail, /대화가 바뀌어/)
})

test('every card gets one short reason line, from verified data only (midterm feedback 2026-12-17)', () => {
  const conv = cardView({ ...card('러닝 코스', null), type: 'deepening' })
  assert.equal(conv.brief, bi('방금 나온 "러닝해요" 이야기를 더 깊게', 'Going deeper into "러닝해요"'))
  const long = cardView({ ...card('x', null), provenance: { ...card('x', null).provenance!, verified: { conversation: [{ n: 2, speaker: 'B', text: '주말마다 사진 동아리에서 출사를 나가요.' }], interest: null } } })
  assert.match(parts(long.brief).ko, /"주말마다 사진 동아리에서 출사…" 이야기에서 이어져요/)
  const same = cardView(card('여행 사진', interest('A', '여행', { partner_link: { kind: 'same', bridge: null, partner_interest: '여행' } })))
  assert.equal(same.brief, bi("두 사람 모두 '여행'에 관심이 있어요", "You both like '여행'"))
  const bridge = cardView(card('캠핑 준비물', interest('A', '캠핑', { partner_link: { kind: 'related', bridge: null, partner_interest: '등산' } })))
  assert.match(parts(bridge.brief).ko, /A의 '캠핑', B의 '등산'/)
  const own = cardView(card('여행지 러닝', interest('A', '러닝', { connection: { type: 'exact', matched_terms: ['러닝'], matched_turns: [5], mentioned_by: ['A'], bridge: null } })))
  assert.equal(own.brief, bi("방금 나온 '러닝' · A의 관심사 '러닝'", "'러닝' just came up · A's interest '러닝'"))
  const priv = cardView(card('사진 명소', interest('B', null, { redacted: true })))
  assert.ok(!/사진/.test(priv.brief) && /비공개/.test(priv.brief)) // a private interest is never named
  assert.match(parts(cardView({ ...card('어릴 때 꿈', null), source: 'fallback' }).brief).ko, /대화가 잠시 멈춰서/)
})
