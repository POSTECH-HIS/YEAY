import assert from 'node:assert/strict'
import test from 'node:test'
import type { SharedSession, Suggestion } from '../src/api/client.ts'
import { cardView, demoSteps, newer, parseSse, parseTermHash, reconnectDelay, termHash, topicBands, universe } from '../src/term/model.ts'

function session(extra: Partial<SharedSession> = {}): SharedSession {
  return {
    session_id: 'abcdefgh12', created_at: '', updated_at: '', turns: [], current_topic: null, suggestions: [], recommendation: null,
    mode: 'personalized', profile_speaker: 'A', search: null, condition: 'context_youtube', profile_name: null, context: null,
    traces: null, feedback: null, participants: null, pair: [], join_code: '123456', version: 1, ...extra,
  }
}

const interest = (participant: 'A' | 'B', name: string | null, extra = {}) => ({
  participant, interest_id: name ? `s_${name}` : null, name, data_source: 'demo' as const, confidence: 0.7, evidence_count: 3,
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

test('term routes round-trip and reject bad ids', () => {
  assert.deepEqual(parseTermHash('#phone/abcdefgh12/B'), { view: 'phone', sessionId: 'abcdefgh12', speaker: 'B' })
  assert.deepEqual(parseTermHash('#operator/x'), { view: 'operator', sessionId: null, speaker: null })
  assert.equal(parseTermHash('#replay'), null) // removed screens fall back to the operator view (App)
  assert.deepEqual(parseTermHash('#profile'), { view: 'profile', sessionId: null, speaker: null })
  assert.equal(termHash({ view: 'phone', sessionId: 'abcdefgh12', speaker: 'A' }), '#phone/abcdefgh12/A')
})

test('card view says whose interest, keeps redaction and unverified claims', () => {
  const own = cardView(card('여행지 러닝', interest('A', '러닝')), 'A')
  assert.equal(own.ownerLabel, '내 관심사')
  assert.equal(own.sourceKind, 'demo')
  assert.deepEqual(own.unverified, ['turn 9'])
  const partner = cardView(card('사진 명소', interest('B', null, { redacted: true })), 'A')
  assert.equal(partner.ownerLabel, 'B의 관심사(비공개)')
  assert.ok(partner.redacted)
  const conv = cardView(card('방학 계획', null), 'operator')
  assert.equal(conv.ownerLabel, '대화')
  assert.equal(conv.owner, null)
  const both = cardView(card('여행', interest('A', '여행', { partner_link: { kind: 'same', bridge: null, partner_interest: '여행' } })), 'operator')
  assert.equal(both.partner, "두 사람 모두 '여행'")
})

test('demo steps reflect real state only', () => {
  const empty = demoSteps(session())
  assert.ok(empty.every((s) => !s.done || s.key === 'sources') && !empty.find((s) => s.key === 'profiles')!.done)
  const p = { speaker: 'A' as const, kind: 'demo' as const, ref: 'demo_a', label: 'DEMO A', interest_count: 1, has_model: true, note: '',
    interests: [{ id: 'A:s_1', name: '러닝', categories: ['hobbies_activities'], confidence: 0.7, evidence_count: 4, engagement: 'x', related_topics: [], confirmed: false, visibility: 'private' as const }] }
  const s = session({
    participants: { A: p, B: { ...p, speaker: 'B', kind: 'none', interests: [] } },
    turns: [{ speaker: 'A', text: 't', timestamp: '', source: 'text' }],
    suggestions: [card('여행지 러닝', interest('A', 's_1'.slice(2)))],
  })
  const done = Object.fromEntries(demoSteps(s).map((x) => [x.key, x.done]))
  assert.deepEqual(done, { profiles: true, sources: true, transcript: true, topic: false, connections: false, suggestions: true, evidence: true })
  const bubbles = universe(s, 600, 300)
  assert.equal(bubbles.length, 1)
  assert.equal(bubbles[0].owner, 'A')
  assert.ok(bubbles[0].active) // linked by the shown card (A:s_1)
  assert.deepEqual(topicBands(session({ context: { current_topic: 'b', recent_topics: [], topic_history: [{ topic: 'a', from_turn: 1, to_turn: 2 }, { topic: 'b', from_turn: 3, to_turn: 5 }],
    topic_transition: 'shift', mentioned_entities: [], expressed_interests: [], recent_questions: [], conversation_direction: null, opportunities: [], based_on_turn_count: 5 } })),
  [{ topic: 'a', from: 1, to: 2, current: false }, { topic: 'b', from: 3, to: 5, current: true }])
})

test('speaker labels never invent a participant; oauth redirect results are read from the hash', async () => {
  const { speakerLabel, oauthResultMessage, parseTermHash: parse } = await import('../src/term/model.ts')
  const base = { text: 't', timestamp: '', source: 'asr' as const }
  assert.deepEqual(speakerLabel({ ...base, speaker: 'A', speaker_status: 'confirmed', speaker_confidence: 0.92 }), { text: 'A', tone: 'A', detail: '자동 · 92%' })
  assert.equal(speakerLabel({ ...base, speaker: 'U', voice: '1', speaker_reason: 'not_enrolled' }).text, '화자 1')
  assert.equal(speakerLabel({ ...base, speaker: 'U', voice: null, speaker_reason: 'multiple_speakers' }).detail, '동시 발화')
  assert.equal(speakerLabel({ ...base, speaker: 'B', source: 'text' }).detail, '입력')
  assert.match(oauthResultMessage('#operator/abcdefgh12?oauth=connected') ?? '', /연결했어요/)
  assert.equal(oauthResultMessage('#operator'), null)
  assert.deepEqual(parse('#operator/abcdefgh12?oauth=denied'), { view: 'operator', sessionId: 'abcdefgh12', speaker: null })
})
