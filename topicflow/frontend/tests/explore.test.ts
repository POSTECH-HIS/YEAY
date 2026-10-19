import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { DIAGRAM_H, DIAGRAM_W, layoutDiagram } from '../src/explore/diagramLayout.ts'
import { buildBatch, buildRecord, batchToCsv, csvCell, exportFileName } from '../src/explore/exportRecord.ts'
import { candidatesToRepresent, runSequential } from '../src/explore/batch.ts'
import { eligibleTurns, naturalCueOf, naturalPlan, visibleTurns } from '../src/explore/replay.ts'
import type { DecisionRecord } from '../src/voice/cueModel.ts'
import { readScriptFile } from '../src/explore/upload.ts'
import type { Candidate, LoadedScript, RepresentResult, SuggestResult } from '../src/explore/types.ts'

test('frontend icon map and backend vocabulary list exactly the same ids', () => {
  const backend = readFileSync(new URL('../../backend/app/explore/schemas.py', import.meta.url), 'utf8')
  const block = backend.slice(backend.indexOf('ICONS: dict'), backend.indexOf('IconId = '))
  const backendIds = [...block.matchAll(/^\s+"([a-z_]+)": \(/gm)].map((m) => m[1]).sort()
  const frontend = readFileSync(new URL('../src/explore/icons.ts', import.meta.url), 'utf8')
  const map = frontend.slice(frontend.indexOf('ICON_COMPONENTS'), frontend.indexOf('// Icon used for a pictorial'))
  const frontendIds = [...map.matchAll(/^\s+([a-z_]+): [A-Z]/gm)].map((m) => m[1]).sort()
  assert.ok(backendIds.length > 30)
  assert.deepEqual(frontendIds, backendIds)
})

test('diagram layout: user left, partner right, concepts centre, action bottom; deterministic; invalid edges skipped', () => {
  const nodes = [
    { id: 'u', label: '나', role: 'user' as const }, { id: 'p', label: '상대', role: 'partner' as const },
    { id: 'c', label: '부산 러닝', role: 'concept' as const }, { id: 'a', label: '더 물어보기', role: 'action' as const },
  ]
  const edges = [{ source: 'u', target: 'c', label: '질문' }, { source: 'p', target: 'c', label: '경험' }, { source: 'c', target: 'zz', label: '' }]
  const a = layoutDiagram(nodes, edges)
  assert.deepEqual(a, layoutDiagram(structuredClone(nodes), structuredClone(edges)))
  const at = (id: string) => a.nodes.find((n) => n.id === id)!
  assert.ok(at('u').x < at('c').x && at('c').x < at('p').x && at('a').y > at('c').y)
  for (const n of a.nodes) assert.ok(n.x - n.w / 2 >= 0 && n.x + n.w / 2 <= DIAGRAM_W && n.y + n.h / 2 <= DIAGRAM_H)
  assert.equal(a.edges.length, 2)
})

test('export record keeps only the context the model saw and the researcher annotations', () => {
  const script: LoadedScript = { id: 'abc', name: 'date.txt', errors: [], source: 'library', scenario_id: 'blind_date', format: 'txt', turns: [1, 2, 3].map((i) => ({ index: i, id: `t${i}`, speaker: i % 2 ? 'A' : 'B', text: `발화 ${i}` })) as LoadedScript['turns'] }
  const cand: Candidate = { id: 's1', action: '상대 경험을 더 묻는다', category: 'follow_up_question', category_ko: '후속 질문 방향', key_terms: ['경험'], evidence_utterance_ids: ['t2'], rationale: 'r' }
  const suggest = { status: 'ok', candidates: [cand], latency_ms: 900, model: 'm', prompt_version: 'v', context_ids: ['t1', 't2'], context_hash: 'h2', cached: false } as unknown as SuggestResult
  const rep = { status: 'ok', latency_ms: 2000, model: 'm', prompt_version: 'v', representations: {
    keyword: { status: 'ok', error: null }, diagram: { status: 'not_applicable', model_limitation: '관계도로 어려움' },
  } } as unknown as RepresentResult
  const r = buildRecord({ script, turn: 2, assisted: 'A', suggest, suggestion: cand, represent: rep,
    annotations: { keyword: { tags: ['faithful'], note: ' 좋음 ' }, short_text: { tags: [], note: '' } }, note: '메모', now: new Date('2026-10-15T10:00:00Z') })
  assert.deepEqual(r.context.map((c) => c.id), ['t1', 't2']) // no future turn in the export
  assert.deepEqual(r.annotations, { keyword: { tags: ['faithful'], note: '좋음' } })
  assert.equal(r.limitations.diagram, 'not_applicable · 관계도로 어려움')
  assert.equal(r.generation.represent_latency_ms, 2000)
  assert.equal(r.schema, 'topicflow.explore.example/2')
  assert.equal(r.scenario_id, 'blind_date')
  assert.equal(r.conversation_id, 'abc')
  assert.equal(r.generation_mode, 'exploration')
  assert.equal(r.context_hash, 'h2')
  assert.match(r.note_on_labels, /not ground-truth/)
  assert.equal(exportFileName([r], new Date('2026-10-15T10:00:00Z')), 'cue-explorer_blind_date_2026-10-15T10-00-00.json')
})

const turns = (spk: string) => [...spk].map((c, i) => ({ index: i + 1, id: `t${i + 1}`, speaker: c as 'A' | 'B', text: `발화 ${i + 1}` }))

test('natural replay: forward feeds only new turns; going back resets and replays from turn 1', () => {
  assert.deepEqual(naturalPlan(0, 3), { reset: false, feed: [1, 2, 3] })
  assert.deepEqual(naturalPlan(3, 5), { reset: false, feed: [4, 5] })
  assert.deepEqual(naturalPlan(5, 2), { reset: true, feed: [1, 2] }) // never reuses state built from turns 3..5
  assert.deepEqual(naturalPlan(4, 4), { reset: false, feed: [] })
  assert.deepEqual(naturalPlan(4, 0), { reset: true, feed: [] }) // reset button
  assert.deepEqual(visibleTurns(turns('ABAB'), 2).map((t) => t.id), ['t1', 't2'])
  assert.deepEqual(visibleTurns(turns('ABAB'), 9).length, 4)
})

test('batch eligibility follows the speakers (no alternation assumed)', () => {
  const t = turns('ABBAAB')
  assert.deepEqual(eligibleTurns(t, 'A', 'partner_turns'), [2, 3, 6])
  assert.deepEqual(eligibleTurns(t, 'B', 'partner_turns'), [4, 5])
  assert.deepEqual(eligibleTurns(t, 'A', 'all_turns'), [2, 3, 4, 5, 6])
})

test('batch runner is strictly sequential and stops when cancelled', async () => {
  let active = 0
  let maxActive = 0
  const seen: number[] = []
  const ctrl = new AbortController()
  const out = await runSequential([1, 2, 3, 4, 5], async (n) => {
    active++
    maxActive = Math.max(maxActive, active)
    await new Promise((r) => setTimeout(r, 2))
    seen.push(n)
    if (n === 2) ctrl.abort()
    active--
    return n * 10
  }, { signal: ctrl.signal })
  assert.equal(maxActive, 1)
  assert.deepEqual(seen, [1, 2])
  assert.deepEqual(out, { results: [10, 20], cancelled: true })
  const aborted = await runSequential([1, 2], async (_n, signal) => {
    await new Promise((_r, reject) => signal.addEventListener('abort', () => reject(new DOMException('x', 'AbortError'))))
    return 0
  }, { signal: (() => { const c = new AbortController(); setTimeout(() => c.abort(), 5); return c.signal })() })
  assert.deepEqual(aborted, { results: [], cancelled: true }) // cancelled during a step
  const full = await runSequential([1, 2], async (n) => n, { signal: new AbortController().signal })
  assert.deepEqual(full, { results: [1, 2], cancelled: false })
})

test('representation requests per batch option all refer to existing candidates', () => {
  const c = (id: string) => ({ id }) as Candidate
  const s = { status: 'ok', candidates: [c('s1'), c('s2')] } as SuggestResult
  assert.deepEqual(candidatesToRepresent(s, 'none'), [])
  assert.deepEqual(candidatesToRepresent(s, 'first').map((x) => x.id), ['s1'])
  assert.deepEqual(candidatesToRepresent(s, 'all').map((x) => x.id), ['s1', 's2'])
  assert.deepEqual(candidatesToRepresent({ ...s, status: 'none' }, 'all'), [])
})

test('batch export: JSON structure and CSV rows, with spreadsheet formulas neutralized', () => {
  const script: LoadedScript = { id: 'chk', name: 'up.json', title: '업로드', source: 'upload', format: 'json', scenario_id: null, errors: [], turns: turns('ABAB') }
  const cand: Candidate = { id: 's1', action: '=HYPERLINK("x") 관심 보이기', category: 'show_interest', category_ko: '관심', key_terms: ['여행'], evidence_utterance_ids: ['t2'], rationale: 'r, "q"' }
  const suggest = { status: 'ok', candidates: [cand], latency_ms: 800, model: 'm', prompt_version: 'v5', context_ids: ['t1', 't2'], context_hash: 'h', cached: false,
    config: { model: 'm', prompt_version: 'v5', num_ctx: 4096, context_window_turns: 16, suggest: { temperature: 0.5, num_predict: 420 }, represent: { temperature: 0.2, num_predict: 520 }, retries: 1, retry_temperature_step: 0.2 } } as unknown as SuggestResult
  const b = buildBatch({ script, assisted: 'A', mode: 'explore', eligible: 'partner_turns', reps: 'none', completed: false,
    explore: [{ turn: 2, suggest, representations: [] }, { turn: 4, suggest: null, representations: [], error: 'timeout' }], now: new Date('2026-10-15T00:00:00Z') })
  assert.equal(b.schema, 'topicflow.explore.batch/1')
  assert.equal(b.completed, false)
  assert.equal(b.turns_analyzed, 2)
  assert.equal(b.scenario_id, null)
  assert.equal(b.conversation_id, 'chk')
  assert.equal(b.config?.suggest.temperature, 0.5)
  assert.equal(b.natural, undefined)
  const csv = batchToCsv(b)
  const lines = csv.replace('\ufeff', '').trim().split('\r\n')
  assert.equal(lines.length, 3) // header + one candidate row + one error row
  assert.ok(lines[0].startsWith('"scenario_id","conversation_id"'))
  assert.ok(lines[1].includes(`"'=HYPERLINK(""x"") 관심 보이기"`))
  assert.ok(lines[1].includes('"r, ""q"""'))
  assert.ok(lines[2].includes('"timeout"'))
  assert.equal(csvCell(['a', 'b']), '"a | b"')
  assert.equal(csvCell('-1'), `"'-1"`)
  const nat = buildBatch({ script, assisted: 'B', mode: 'natural', eligible: 'all_turns', reps: 'none', gapS: 2, completed: true,
    natural: [{ turn: 1, speaker: 'A', decision: null, cue: null }] })
  assert.equal(nat.generation_mode, 'natural')
  assert.equal(nat.settings.turn_gap_s, 2)
  assert.ok(batchToCsv(nat).includes('"decision","stage","outcome"'))
})

test('uploaded files: type, size and UTF-8 are checked before anything is sent', async () => {
  const ok = await readScriptFile(new File(['A: 안녕\nB: 반가워요\n'], 'C:\\fake\\대화.TXT'))
  assert.deepEqual(ok, { ok: true, text: 'A: 안녕\nB: 반가워요\n', format: 'txt', name: '대화.TXT' })
  assert.equal((await readScriptFile(new File(['{}'], 'a.json'))).ok, true)
  assert.match((await readScriptFile(new File(['x'], 'run.sh')) as { error: string }).error, /지원하지 않는/)
  assert.match((await readScriptFile(new File(['x'], 'noext')) as { error: string }).error, /지원하지 않는/)
  assert.match((await readScriptFile(new File([new Uint8Array(70 * 1024).fill(65)], 'big.txt')) as { error: string }).error, /너무 큽니다/)
  assert.match((await readScriptFile(new File([new Uint8Array([0x41, 0x3a, 0xff, 0xfe])], 'cp949.txt')) as { error: string }).error, /UTF-8/)
  assert.match((await readScriptFile(new File([''], 'empty.csv')) as { error: string }).error, /빈 파일/)
})

test('natural cue: only a displayed decision with a current cue yields the participant-facing cue fields', () => {
  const current_cue = { keyword: '러닝', brief_text: '러닝 이야기를 이어가 보세요', category: 'follow_up_question', decision_id: 'd1' }
  const displayed = { outcome: 'displayed' } as unknown as DecisionRecord
  assert.deepEqual(naturalCueOf({ decision: displayed, current_cue }), { keyword: '러닝', brief_text: '러닝 이야기를 이어가 보세요', category: 'follow_up_question' })
  assert.equal(naturalCueOf({ decision: { outcome: 'gated' } as unknown as DecisionRecord, current_cue }), null) // an older cue is still visible
  assert.equal(naturalCueOf({ decision: displayed, current_cue: null }), null)
  assert.equal(naturalCueOf({ decision: null, current_cue }), null)
})
