import assert from 'node:assert/strict'
import { test } from 'node:test'
import { evidenceTurns, pipelineRows, resultStatus, suggestionLayers } from '../src/explore/inspect.ts'
import { REL_W, relationalLayout, wrap, type Shape } from '../src/explore/relationalLayout.ts'
import { IDLE, modelMs, newRunId, nextMove, runReducer, type RunAction, type RunState } from '../src/explore/runner.ts'
import { buildRunExport, type TurnResults } from '../src/explore/runRecord.ts'
import { DESIGNS, DIMENSIONS } from '../src/explore/taxonomy.ts'
import { ANNOTATION_TAGS, FORMATS, type LoadedScript, type RepresentResult, type StrategyResult, type TraceSummary } from '../src/explore/types.ts'

const AT = '2026-10-18T00:00:00.000Z'
const run = (actions: RunAction[], s: RunState = IDLE) => actions.reduce(runReducer, s)

// ---------------------------------------------------------------- Fresh Inference scheduler

test('fresh run reveals exactly one next utterance at a time and never builds a backlog', () => {
  let s = run([{ type: 'start', runId: 'r1', total: 3, at: AT }])
  assert.equal(s.phase, 'waiting')
  s = runReducer(s, { type: 'begin', runId: 'r1', turn: 2, at: AT }) // skipping ahead is ignored
  assert.equal(s.turn, 0)
  s = runReducer(s, { type: 'begin', runId: 'r1', turn: 1, at: AT })
  assert.equal(s.phase, 'processing')
  const again = runReducer(s, { type: 'begin', runId: 'r1', turn: 2, at: AT }) // still processing: ignored, no queue
  assert.equal(again, s)
  s = run([{ type: 'stage', runId: 'r1', turn: 1, stage: { name: '사회적 제안', status: 'ok', ms: 900, cache_status: 'miss' } },
           { type: 'done', runId: 'r1', turn: 1, at: AT, wall_ms: 950 }], s)
  assert.equal(s.phase, 'waiting')
  assert.equal(s.steps[0].status, 'done')
  assert.equal(modelMs(s.steps[0]), 900)
  s = run([{ type: 'begin', runId: 'r1', turn: 2, at: AT }, { type: 'done', runId: 'r1', turn: 2, at: AT, wall_ms: 1 },
           { type: 'begin', runId: 'r1', turn: 3, at: AT }, { type: 'done', runId: 'r1', turn: 3, at: AT, wall_ms: 1 }], s)
  assert.equal(s.phase, 'finished')
  assert.equal(runReducer(s, { type: 'begin', runId: 'r1', turn: 4, at: AT }), s) // never beyond the script
})

test('timed pacing waits for processing; pause during processing applies when the step ends; resume continues', () => {
  let s = run([{ type: 'pacing', pacing: 'timed', gapS: 3 }, { type: 'start', runId: 'r1', total: 5, at: AT }])
  assert.equal(nextMove(s), 'auto')
  s = run([{ type: 'begin', runId: 'r1', turn: 1, at: AT }], s)
  assert.equal(nextMove(s), 'none') // processing: the timer may not reveal the next turn
  s = run([{ type: 'pause' }], s)
  assert.equal(s.phase, 'processing')
  s = run([{ type: 'done', runId: 'r1', turn: 1, at: AT, wall_ms: 1 }], s)
  assert.equal(s.phase, 'paused')
  assert.equal(nextMove(s), 'none')
  s = run([{ type: 'resume' }], s)
  assert.equal(nextMove(s), 'auto')
  assert.equal(run([{ type: 'pacing', pacing: 'manual', gapS: 3 }], s).pacing, 'manual')
  assert.equal(nextMove(run([{ type: 'pacing', pacing: 'manual', gapS: 3 }], s)), 'manual')
})

test('cancel marks the in-flight step and drops stale results; a failed step pauses for inspection', () => {
  let s = run([{ type: 'start', runId: 'r1', total: 3, at: AT }, { type: 'begin', runId: 'r1', turn: 1, at: AT }, { type: 'cancel', at: AT }])
  assert.equal(s.phase, 'cancelled')
  assert.equal(s.steps[0].status, 'cancelled')
  const late = run([{ type: 'stage', runId: 'r1', turn: 1, stage: { name: 'x', status: 'ok', ms: 1 } }, { type: 'done', runId: 'r1', turn: 1, at: AT, wall_ms: 1 }], s)
  assert.deepEqual(late, s)
  // results of an older run never land in a newer one
  s = run([{ type: 'start', runId: 'r2', total: 3, at: AT }, { type: 'begin', runId: 'r2', turn: 1, at: AT }], s)
  assert.equal(run([{ type: 'done', runId: 'r1', turn: 1, at: AT, wall_ms: 1 }], s), s)
  s = run([{ type: 'failed', runId: 'r2', turn: 1, at: AT, error: 'llm_timeout', wall_ms: 1 }], s)
  assert.equal(s.phase, 'paused')
  assert.equal(s.steps[0].error, 'llm_timeout')
})

test('run ids match the backend run pattern', () => {
  for (let i = 0; i < 20; i++) assert.match(newRunId(), /^[A-Za-z0-9_-]{1,40}$/)
  assert.notEqual(newRunId(), newRunId())
})

// ---------------------------------------------------------------- status labels and pipeline

const trace = (stages: TraceSummary['stages']): TraceSummary => ({ id: 'abc', kind: 'suggestion', run: null, started_at: AT, total_ms: 1, stages, calls: [], prompts_captured: true })

test('a cache hit is never labelled as a new generation; fresh results name their run', () => {
  assert.equal(resultStatus({ cache_status: 'hit', generated_at: AT }, null)!.kind, 'cached')
  assert.equal(resultStatus({ cache_status: 'hit', generated_at: AT }, 'r1')!.kind, 'cached')
  assert.equal(resultStatus({ cache_status: 'miss', run: 'r1' }, 'r1')!.kind, 'fresh')
  assert.equal(resultStatus({ cache_status: 'hit', run: 'r1' }, 'r1')!.kind, 'fresh_reused')
  assert.equal(resultStatus({ cache_status: 'miss' }, null)!.kind, 'generated')
  assert.equal(resultStatus({ status: 'error', error: 'cancelled' }, 'r1')!.kind, 'cancelled')
  assert.equal(resultStatus({ status: 'error', error: 'llm_timeout' }, null)!.kind, 'failed')
})

test('pipeline rows show executed stages; for a cache hit the lookup first, then the original generation marked', () => {
  const gen = trace([{ stage: 'cache_lookup', status: 'miss', ms: 0 }, { stage: 'llm:suggestion', status: 'ok', ms: 900, attempts: 1 }])
  const hit = { cache_status: 'hit' as const, trace: gen, request_trace: trace([{ stage: 'cache_lookup', status: 'hit', ms: 0 }]) }
  const rows = pipelineRows([{ part: '제안', result: hit }], 2.5)
  assert.deepEqual(rows.map((r) => [r.stage, r.status, !!r.original]), [
    ['cache_lookup', 'hit', false], ['cache_lookup', 'miss', true], ['llm:suggestion', 'ok', true], ['render', 'ok', false],
  ])
  assert.match(rows[2].detail, /attempts=1/)
  assert.deepEqual(pipelineRows([{ part: '제안', result: null }]), [])
})

test('evidence view never includes turns after the selected one and labels epistemic layers', () => {
  const turns = [1, 2, 3, 4].map((i) => ({ index: i, id: `t${i}`, speaker: (i % 2 ? 'A' : 'B') as 'A' | 'B', text: `발화 ${i}` }))
  const v = evidenceTurns(turns, 3, 'A', ['t2', 't3'], ['t2'])
  assert.deepEqual(v.map((t) => [t.id, t.role, t.in_context, t.evidence, t.current]), [
    ['t1', 'user', false, false, false], ['t2', 'partner', true, true, false], ['t3', 'user', true, false, true],
  ])
  assert.deepEqual(suggestionLayers({ action: '묻는다', rationale: '이유', key_terms: ['러닝'] }).map((l) => l.epistemic), ['observed', 'inferred', 'proposed'])
})

// ---------------------------------------------------------------- relational structures

const REL = { left: '상대의 어려움', right: '나의 비슷한 경험', center: '혼밥', relation: '공감', options: [] as string[] }
const kinds = (shapes: Shape[]) => shapes.map((s) => s.kind).sort().join(',')
const texts = (shapes: Shape[]) => shapes.flatMap((s) => ('lines' in s ? s.lines : [])).join(' ')

test('each relational structure has its own spatial form, draws only its slots and never cuts text', () => {
  const link = relationalLayout({ ...REL, structure: 'concept_link' })
  const overlap = relationalLayout({ ...REL, structure: 'shared_overlap' })
  const question = relationalLayout({ ...REL, structure: 'question_direction' })
  const choice = relationalLayout({ ...REL, structure: 'action_choice', options: ['더 묻기', '경험 나누기', '화제 바꾸기'] })
  assert.ok(overlap.some((s) => s.kind === 'circle'))
  assert.ok(!link.some((s) => s.kind === 'circle'))
  assert.equal(new Set([kinds(link), kinds(overlap), kinds(question), kinds(choice)]).size, 4)
  assert.ok(!texts(link).includes('혼밥')) // concept_link does not use `center`
  assert.ok(texts(question).includes('혼밥 ?') && texts(question).includes('나') && texts(question).includes('상대'))
  assert.equal(choice.filter((s) => s.kind === 'box' && s.tone === 'action').length, 3)
  for (const st of ['concept_link', 'shared_overlap', 'question_direction', 'perspective_contrast', 'action_choice', 'topic_bridge', 'context_reference'] as const) {
    const shapes = relationalLayout({ ...REL, structure: st, options: ['a', 'b'] })
    assert.deepEqual(shapes, relationalLayout({ ...REL, structure: st, options: ['a', 'b'] })) // deterministic
    for (const s of shapes) if (s.kind === 'box') assert.ok(s.x >= 0 && s.x + s.w <= REL_W, `${st} box inside the view`)
  }
  assert.equal(wrap('아주 긴 개념 이름 하나').join(' '), '아주 긴 개념 이름 하나')
  assert.deepEqual(wrap('짧음'), ['짧음'])
})

// ---------------------------------------------------------------- taxonomy

test('taxonomy covers the original gallery and the new strategies with descriptions only (no scores)', () => {
  const keys = new Set(DESIGNS.map((d) => d.key))
  for (const f of FORMATS) assert.ok(keys.has(f.key), f.key)
  for (const k of ['semantic_anchor', 'social_action', 'relational', 'scaffold', 'ready_response', 'progressive', 'adaptive']) assert.ok(keys.has(k as never), k)
  for (const d of DESIGNS) for (const dim of DIMENSIONS) assert.equal(typeof d[dim.key], 'string')
  assert.equal(DESIGNS.filter((d) => d.original).length, FORMATS.length)
  const tags = ANNOTATION_TAGS.map(([k]) => k as string)
  for (const old of ['faithful', 'ambiguous', 'verbose', 'confusing', 'disruptive', 'promising']) assert.ok(tags.includes(old)) // older exports keep their keys
  assert.ok(tags.includes('too_directive') && tags.includes('useful_connection'))
})

// ---------------------------------------------------------------- run export

test('run export has reproducibility fields, only revealed turns, and checks the suggestion is shared across formats', () => {
  const script: LoadedScript = { id: 'abc123', name: 'x.txt', errors: [], source: 'library', scenario_id: 'blind_date', turns: [1, 2, 3, 4].map((i) => ({ index: i, id: `t${i}`, speaker: (i % 2 ? 'A' : 'B') as 'A' | 'B', text: `발화 ${i}` })) }
  const sug = { action: '묻는다', category: 'follow_up_question', key_terms: ['러닝'], evidence_utterance_ids: ['t2'], rationale: '' }
  const prov = { cache_status: 'miss' as const, run: 'r1', generated_at: AT, trace_id: 'tid', trace: trace([{ stage: 'llm:representation', status: 'ok', ms: 2000 }]) }
  const results = new Map<number, TurnResults>([[2, {
    suggest: { status: 'ok', candidates: [{ id: 's1', category_ko: '', ...sug }], context_ids: ['t1', 't2'], latency_ms: 900, model: 'qwen', ...prov },
    selected: { id: 's1', category_ko: '', ...sug },
    represent: { status: 'ok', suggestion: sug, representations: { keyword: { status: 'ok', warnings: [] } }, latency_ms: 2000, ...prov } as unknown as RepresentResult,
    strategies: { status: 'ok', suggestion: sug, strategies: { scaffold: { status: 'invalid', error: 'scaffold_too_long', warnings: [] } }, ...prov } as unknown as StrategyResult,
  }]])
  let rs = run([{ type: 'start', runId: 'r1', total: 4, at: AT }, { type: 'begin', runId: 'r1', turn: 1, at: AT }, { type: 'done', runId: 'r1', turn: 1, at: AT, wall_ms: 1 },
                { type: 'begin', runId: 'r1', turn: 2, at: AT }, { type: 'done', runId: 'r1', turn: 2, at: AT, wall_ms: 3000 }])
  const e = buildRunExport({ explorer: 'cue', script, assisted: 'A', run: rs, mode: 'fresh', results, exportedAt: AT })
  assert.equal(e.run_id, 'r1')
  assert.equal(e.script_checksum, 'abc123')
  assert.equal(e.scenario_id, 'blind_date')
  assert.deepEqual(e.conversation.map((t) => t.id), ['t1', 't2']) // nothing after the last revealed turn
  const t = e.turns[0] as Record<string, any>
  assert.deepEqual(t.input_range, ['t1', 't2'])
  assert.equal(t.same_suggestion_across_formats, true)
  assert.equal(t.strategy_validation.scaffold.error, 'scaffold_too_long')
  assert.equal(t.representation_generation.cache_status, 'miss')
  assert.equal(t.step.wall_ms, 3000)
  assert.equal(e.traces, undefined) // prompts only when explicitly requested
  rs = runReducer(rs, { type: 'reset' })
  assert.equal(rs.runId, null)
})
