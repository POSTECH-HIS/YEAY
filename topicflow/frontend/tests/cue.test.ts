import assert from 'node:assert/strict'
import { test } from 'node:test'
import { layoutVisual, VIEW_H, VIEW_W } from '../src/voice/cueLayout.ts'
import { applyCueEvent, emptyCueModel, fromSnapshot, median, type CueEvent, type CueRecord, type CueSnapshot } from '../src/voice/cueModel.ts'

const visual = {
  nodes: [
    { id: 's1', label: 'HCI', role: 'source' as const, speaker: 'A' as const },
    { id: 's2', label: '자연어처리', role: 'source' as const, speaker: 'B' as const },
    { id: 'cue', label: 'Human-AI Interaction', role: 'cue' as const },
  ],
  edges: [
    { source: 's1', target: 'cue', label: '연결' },
    { source: 's2', target: 'cue', label: '연결' },
  ],
}

const cue = (id: string, state: CueRecord['state']): CueRecord => ({
  id, state, category: 'concept_connection', keyword: 'Human-AI Interaction', brief_text: '두 분야를 연결해 보세요.', visual,
  evidence_utterance_ids: ['u1', 'u2'], decision_id: 'd1', context_version: 3, forced: false, created_at: 't', displayed_at: 't',
  ended_at: null, display_s: null, end_reason: null, representation: 'keyword', assisted_speaker: 'A',
})

test('visual layout is deterministic, inside the view, and edges end at the cue node', () => {
  const a = layoutVisual(visual)
  const b = layoutVisual(structuredClone(visual))
  assert.deepEqual(a, b)
  const cueNode = a.nodes.find((n) => n.role === 'cue')!
  assert.equal(cueNode.label, 'Human-AI Interaction') // the visual shows the same concept as the keyword
  assert.deepEqual([cueNode.x, cueNode.y], [VIEW_W / 2, VIEW_H / 2])
  for (const n of a.nodes) {
    assert.ok(n.x - n.w / 2 >= 0 && n.x + n.w / 2 <= VIEW_W && n.y - n.h / 2 >= 0 && n.y + n.h / 2 <= VIEW_H, `${n.label} inside`)
  }
  assert.equal(a.edges.length, 2)
  for (const e of a.edges) assert.ok(Math.abs(e.y2 - cueNode.y) <= cueNode.h / 2 + 0.01) // arrow touches the cue box
})

test('long labels shrink instead of overflowing; malformed edges are skipped', () => {
  const long = { nodes: [{ id: 'cue', label: '아주 긴 대화 단서 라벨이 들어간 경우의 렌더링 확인', role: 'cue' as const }], edges: [{ source: 'x', target: 'cue', label: '' }] }
  const out = layoutVisual(long)
  assert.ok(out.nodes[0].w <= 260 && out.nodes[0].fontSize < 17)
  assert.equal(out.edges.length, 0)
})

test('cue events: displayed -> replaced -> dismissed, decisions and config, duplicates by seq ignored', () => {
  let m = emptyCueModel()
  const ev = (e: CueEvent) => (m = applyCueEvent(m, e, 100))
  ev({ type: 'cue.context', cue_seq: 1, context_version: 1, utterance: { id: 'u1', source_id: 'utt_0001', speaker: 'A', speaker_status: 'confirmed', text: '저는 HCI를 연구해요.', source: 'asr', is_question: false } })
  ev({ type: 'cue.update', cue_seq: 2, ...cue('c1', 'displayed') })
  assert.equal(m.current?.id, 'c1')
  assert.equal(m.shownAt, 100)
  ev({ type: 'cue.update', cue_seq: 3, ...cue('c1', 'replaced') })
  ev({ type: 'cue.update', cue_seq: 4, ...cue('c2', 'displayed') })
  assert.equal(m.current?.id, 'c2')
  assert.deepEqual(m.cues.map((c) => [c.id, c.state]), [['c1', 'replaced'], ['c2', 'displayed']])
  ev({ type: 'cue.update', cue_seq: 5, ...cue('c2', 'dismissed') })
  assert.equal(m.current, null)
  const before = m
  ev({ type: 'cue.update', cue_seq: 5, ...cue('c9', 'displayed') }) // already seen sequence number
  assert.equal(m, before)
  ev({ type: 'cue.config', cue_seq: 6, enabled: true, assisted_speaker: 'B', mode: 'manual', representation: 'visual' })
  assert.equal(m.config.assisted_speaker, 'B')
  ev({ type: 'cue.context', cue_seq: 7, context_version: 2, revised: { id: 'u1', speaker: 'B' } })
  assert.equal(m.utterances[0].speaker, 'B')
  ev({ type: 'cue.reset', cue_seq: 8, context_version: 3 })
  assert.deepEqual([m.utterances.length, m.cues.length, m.current], [0, 0, null])
})

test('snapshot keeps the display time of a cue that is still the same', () => {
  const snap = (current: CueRecord | null): CueSnapshot => ({
    session_id: 'sim_1', source: 'text', config: { enabled: true, assisted_speaker: 'A', mode: 'auto', representation: 'keyword' }, context_version: 4,
    utterances: [], state: { current_topic: null, previous_topics: [], interests: [], concepts: [], questions: [], shown_cues: 1 },
    current_cue: current, cues: current ? [current] : [], decisions: [], metrics: {}, event_seq: 9,
    timing: { min_utterances: 3, cooldown_s: 20, display_s: 20, duplicate_window_s: 600, categories: [], allow_force: true },
  })
  const m1 = fromSnapshot(snap(cue('c1', 'displayed')), 50)
  const m2 = fromSnapshot(snap(cue('c1', 'displayed')), 900, m1)
  assert.equal(m2.shownAt, 50)
  assert.equal(fromSnapshot(snap(null), 900, m2).shownAt, null)
  assert.equal(median([3, null, 1, 2]), 2)
  assert.equal(median([]), null)
})
