import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  actionOptions, branches, cueTimeline, diffSnapshots, interestMap, river, sameSuggestion, suggestionTopics, trail,
  type Direction, type Interest, type Snapshot, type Topic,
} from '../src/explore/evolution.ts'

function topic(id: string, label: string, status: Topic['status'], first: number, last: number, parent: string | null = null): Topic {
  return { id, label, parent, support: 'observed', status, first_turn: first, last_turn: last, mentions: [first], returns: [], evidence: [`t${first}`] }
}

function dir(id: string, label: string, kind: Direction['kind'], topics: string[], strength: Direction['strength'], streak = 1, status: Direction['status'] = 'suggested'): Direction {
  return { id, label, kind, topics, status, strength, first_turn: 1, last_turn: 1, streak, misses: 0, history: [] }
}

function snap(turn: number, over: Partial<Snapshot> = {}): Snapshot {
  return {
    status: 'ok', turn, script_id: 's', topics: [], active_topic: null, transitions: [], connections: [], interests: [], threads: [],
    directions: [], shared_interests: [], events: [], update: { source: 'model' }, cached: true, computed_steps: 0, ...over,
  }
}

// A small trajectory: running (t2-3) -> deeper: travel running (t4) -> busan trip (t6) -> back to running (t7)
const T1 = (status: Topic['status'], last: number) => topic('T1', '러닝', status, 2, last)
const H: Snapshot[] = [
  snap(1),
  snap(2, { topics: [T1('active', 2)], active_topic: 'T1' }),
  snap(3, { topics: [T1('active', 3)], active_topic: 'T1', directions: [dir('D1', '러닝 시작 계기', 'deepen', ['T1'], 'steady', 2)] }),
  snap(4, {
    topics: [T1('context', 3), topic('T2', '여행지 러닝', 'active', 4, 4, 'T1')], active_topic: 'T2',
    transitions: [{ id: 'X1', from: 'T1', to: 'T2', turn: 4, kind: 'deepen' }],
    directions: [dir('D1', '여행지에서 러닝 시작한 계기', 'deepen', ['T1'], 'steady', 3)],
  }),
  snap(5, {
    topics: [T1('context', 3), topic('T2', '여행지 러닝', 'active', 4, 5, 'T1')], active_topic: 'T2',
    transitions: [{ id: 'X1', from: 'T1', to: 'T2', turn: 4, kind: 'deepen' }],
    directions: [dir('D1', '여행지에서 러닝 시작한 계기', 'deepen', ['T1'], 'weak')],
  }),
  snap(6, {
    topics: [T1('dormant', 3), topic('T2', '여행지 러닝', 'recent', 4, 5, 'T1'), topic('T3', '부산 여행', 'active', 6, 6)], active_topic: 'T3',
    transitions: [{ id: 'X1', from: 'T1', to: 'T2', turn: 4, kind: 'deepen' }, { id: 'X2', from: 'T2', to: 'T3', turn: 6, kind: 'shift' }],
    directions: [dir('D1', '여행지에서 러닝 시작한 계기', 'deepen', ['T1'], 'gone', 0, 'removed')],
  }),
  snap(7, {
    topics: [{ ...T1('active', 7), returns: [7] }, topic('T2', '여행지 러닝', 'recent', 4, 5, 'T1'), topic('T3', '부산 여행', 'recent', 6, 6)], active_topic: 'T1',
    transitions: [{ id: 'X1', from: 'T1', to: 'T2', turn: 4, kind: 'deepen' }, { id: 'X2', from: 'T2', to: 'T3', turn: 6, kind: 'shift' }, { id: 'X3', from: 'T3', to: 'T1', turn: 7, kind: 'return' }],
  }),
]
H[5].directions[0].removed_turn = 6

test('trail: start, deepening, transition and return in order', () => {
  assert.deepEqual(trail(H[6]).map((e) => [e.topic, e.turn, e.kind]), [['T1', 2, 'start'], ['T2', 4, 'deepen'], ['T3', 6, 'shift'], ['T1', 7, 'return']])
  assert.deepEqual(trail(H[1]).map((e) => e.topic), ['T1'])
  assert.deepEqual(trail(H[0]), [])
})

test('river: lanes keep first-appearance order; runs merge equal statuses; reappearance starts a new active run', () => {
  const r = river(H.slice(1))
  assert.deepEqual(r.lanes, ['T1', 'T2', 'T3'])
  const t1 = r.runs.filter((x) => x.topic === 'T1').map((x) => [x.from, x.to, x.status])
  assert.deepEqual(t1, [[2, 3, 'active'], [4, 5, 'context'], [6, 6, 'dormant'], [7, 7, 'active']])
  // forward history is append-only: lanes of a prefix are a prefix of the lanes
  assert.deepEqual(river(H.slice(1, 4)).lanes, ['T1', 'T2'])
})

test('branches: active centre, parent chain above, directions right; a direction removed this turn is shown leaving', () => {
  const b4 = branches(H[3])
  const at = (id: string) => b4.nodes.find((n) => n.id === id)!
  assert.equal(at('T2').role, 'active')
  assert.equal(at('T1').role, 'context')
  assert.ok(at('T1').y < at('T2').y)
  assert.equal(at('D1').role, 'direction')
  assert.equal(branches(H[5]).nodes.find((n) => n.id === 'D1')!.role, 'leaving')
  assert.equal(branches(H[6]).nodes.find((n) => n.id === 'D1'), undefined)
  // positions are a function of the snapshot only (same input -> same layout)
  assert.deepEqual(branches(structuredClone(H[3])), b4)
})

test('interest map: switching the assisted speaker swaps sides without recomputing interests; possible links are suggestions', () => {
  const interests: Interest[] = [
    { id: 'I1', speaker: 'B', label: '러닝', kind: 'stated', topic: 'T1', evidence: ['t2'], first_turn: 2, last_turn: 2 },
    { id: 'I2', speaker: 'A', label: '바깥 구경', kind: 'inferred', topic: 'T1', evidence: ['t3'], first_turn: 3, last_turn: 3 },
    { id: 'I3', speaker: 'A', label: '혼자 여행', kind: 'stated', topic: 'T3', evidence: ['t7'], first_turn: 7, last_turn: 7 },
    { id: 'I4', speaker: 'B', label: '바다', kind: 'stated', topic: 'T2', evidence: ['t6'], first_turn: 6, last_turn: 6 },
  ]
  const s = snap(7, {
    topics: H[6].topics, interests, directions: [dir('D2', '혼자 여행과 바다', 'connect', ['T3', 'T2'], 'new')],
    shared_interests: [{ basis: 'same_topic', topic: 'T1', a: ['I2'], b: ['I1'], kind: 'inferred' }],
  })
  const a = interestMap(s, 'A')
  const b = interestMap(s, 'B')
  assert.deepEqual(a.mine.map((i) => i.id), ['I3'])
  assert.deepEqual(a.theirs.map((i) => i.id), ['I4'])
  assert.deepEqual(b.mine.map((i) => i.id), ['I4'])
  assert.deepEqual(a.shared[0].mine.map((i) => i.id), ['I2'])
  assert.deepEqual(b.shared[0].mine.map((i) => i.id), ['I1'])
  assert.equal(a.shared[0].label, '러닝')
  assert.deepEqual(a.possible.map((d) => d.id), ['D2'])
})

test('action options: alternatives from state rules plus labelled model candidates; partner questions only', () => {
  const s = snap(5, {
    topics: H[4].topics, active_topic: 'T2', directions: H[4].directions,
    threads: [
      { id: 'Q1', speaker: 'B', label: '혼자 여행 좋아하세요', status: 'open', opened_turn: 5, topic: 'T2', evidence: ['t5'] },
      { id: 'Q2', speaker: 'A', label: '내 질문', status: 'open', opened_turn: 4, topic: 'T2', evidence: ['t4'] },
    ],
  })
  const opts = actionOptions(s, 'A', [{ id: 's1', action: '부산 러닝 경험을 묻는다', category: 'follow_up_question', category_ko: '후속 질문 방향', key_terms: ['부산'], evidence_utterance_ids: ['t5'], rationale: '', condition: 'evolution', state_refs: ['T2'] }])
  assert.deepEqual(opts.map((o) => [o.kind, o.source]), [['answer', 'state_rule'], ['follow_up', 'state_rule'], ['model', 'model']])
  assert.ok(opts[2].refs.includes('T2'))
})

test('adaptive cue: appears on a steady direction, becomes specific, expires when its topic fades, can be dismissed or replaced', () => {
  const steps = cueTimeline(H, [], new Set())
  const phases = steps.map((s) => [s.turn, s.phase])
  assert.deepEqual(phases, [[1, 'none'], [2, 'none'], [3, 'appear'], [4, 'specific'], [5, 'remain'], [6, 'remain'], [7, 'remain']])
  assert.equal(steps[3].cue!.specific, '여행지에서 러닝 시작한 계기')
  assert.equal(steps[3].level, 'specific')
  // the cue's topic T1 is "context" at 4-5, dormant at 6; it stays one more turn (2-turn grace), then expires
  const longer = [...H.slice(0, 6), snap(7, { topics: [T1('dormant', 3), topic('T3', '부산 여행', 'active', 6, 7)], active_topic: 'T3' }), snap(8, { topics: [T1('dormant', 3), topic('T3', '부산 여행', 'active', 6, 8)], active_topic: 'T3' })]
  const exp = cueTimeline(longer, [], new Set())
  assert.equal(exp[6].phase, 'expired')
  assert.equal(exp[6].cue, null)
  // dismissed
  const dis = cueTimeline(H, [], new Set([4]))
  assert.equal(dis[3].phase, 'dismissed')
  // a researcher pin replaces the current cue
  const pin = { turn: 5, key: 'p1', short: '부산 러닝', specific: '부산 러닝 경험 묻기', topicText: '러닝', actionText: '경험 묻기', refs: ['T2'] }
  const rep = cueTimeline(H, [pin], new Set())
  assert.equal(rep[4].phase, 'replaced')
  assert.equal(rep[4].cue!.key, 'p1')
  // static presentation: no escalation, no topic-based expiry
  const st = cueTimeline(longer, [], new Set(), { dynamic: false, maxAge: 6, autoDirections: true })
  assert.ok(!st.some((s) => s.phase === 'specific' || s.phase === 'expired'))
  // the timeline at turn N only depends on snapshots 1..N
  assert.deepEqual(cueTimeline(H.slice(0, 4), [], new Set()), steps.slice(0, 4))
})

test('diff explains why a view changed; suggestion topics come from cited state refs', () => {
  const d = diffSnapshots(H[4], H[5])
  assert.deepEqual(d.added, ['T3'])
  assert.ok(d.changed.some((c) => c.id === 'T1' && c.field === 'status' && c.to === 'dormant'))
  assert.ok(d.changed.some((c) => c.id === 'D1' && c.field === 'status' && c.to === 'removed'))
  const c = { id: 's1', action: 'x', category: 'follow_up_question', category_ko: '', key_terms: [], evidence_utterance_ids: ['t6'], rationale: '' }
  assert.deepEqual(suggestionTopics(H[5], { ...c, state_refs: ['D1', 'T3'] }), ['T1', 'T3'])
  assert.deepEqual(suggestionTopics(H[5], { ...c, key_terms: ['부산'] }), ['T3'])
})

test('representation comparisons keep the suggestion constant', () => {
  const a = { action: '부산 러닝 경험을 묻는다', category: 'follow_up_question', key_terms: ['부산', '러닝'] }
  assert.ok(sameSuggestion(a, { ...a }))
  assert.ok(!sameSuggestion(a, { ...a, action: '다른 행동' }))
  assert.ok(!sameSuggestion(a, null))
})

test('adaptive cue: each transition carries the evidence that caused it; a new action on the same topic is a redirect', () => {
  const steps = cueTimeline(H, [], new Set())
  assert.deepEqual(steps[2].evidence, ['D1', 'T1', 't3']) // appears: steady direction D1 about T1, at t3
  assert.deepEqual(steps[3].evidence, ['D1', 't4']) // more specific: D1 was refined at t4
  assert.ok(steps.filter((s) => s.phase === 'none').every((s) => s.evidence.length === 0))
  const R = [
    snap(1, { topics: [T1('active', 1)], active_topic: 'T1', directions: [dir('D1', '러닝 계기', 'deepen', ['T1'], 'steady', 2)] }),
    snap(2, { topics: [T1('active', 2)], active_topic: 'T1', directions: [dir('D1', '러닝 계기', 'deepen', ['T1'], 'gone', 0, 'removed'), dir('D2', '러닝과 여행 잇기', 'connect', ['T1', 'T3'], 'steady', 2)] }),
    snap(3, { topics: [T1('active', 3), topic('T4', '음악', 'active', 3, 3)], active_topic: 'T4', directions: [dir('D3', '좋아하는 음악', 'new', ['T4'], 'steady', 2)] }),
  ]
  const r = cueTimeline(R, [], new Set())
  assert.deepEqual(r.map((s) => s.phase), ['appear', 'redirect', 'replaced'])
  assert.deepEqual(r[1].evidence, ['D2', 'T1', 'T3', 't2'])
  assert.match(r[1].reason, /더 깊이 → 잇기/)
})
