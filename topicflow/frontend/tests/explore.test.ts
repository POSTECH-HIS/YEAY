import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { DIAGRAM_H, DIAGRAM_W, layoutDiagram } from '../src/explore/diagramLayout.ts'
import { buildRecord, exportFileName } from '../src/explore/exportRecord.ts'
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
  const script: LoadedScript = { id: 'abc', name: 'date.txt', errors: [], turns: [1, 2, 3].map((i) => ({ index: i, id: `t${i}`, speaker: i % 2 ? 'A' : 'B', text: `발화 ${i}` })) as LoadedScript['turns'] }
  const cand: Candidate = { id: 's1', action: '상대 경험을 더 묻는다', category: 'follow_up_question', category_ko: '후속 질문 방향', key_terms: ['경험'], evidence_utterance_ids: ['t2'], rationale: 'r' }
  const suggest = { status: 'ok', candidates: [cand], latency_ms: 900, model: 'm', prompt_version: 'v', context_ids: ['t1', 't2'], cached: false } as unknown as SuggestResult
  const rep = { status: 'ok', latency_ms: 2000, model: 'm', prompt_version: 'v', representations: {
    keyword: { status: 'ok', error: null }, diagram: { status: 'not_applicable', model_limitation: '관계도로 어려움' },
  } } as unknown as RepresentResult
  const r = buildRecord({ script, turn: 2, assisted: 'A', suggest, suggestion: cand, represent: rep,
    annotations: { keyword: { tags: ['faithful'], note: ' 좋음 ' }, short_text: { tags: [], note: '' } }, note: '메모', now: new Date('2026-10-15T10:00:00Z') })
  assert.deepEqual(r.context.map((c) => c.id), ['t1', 't2']) // no future turn in the export
  assert.deepEqual(r.annotations, { keyword: { tags: ['faithful'], note: '좋음' } })
  assert.equal(r.limitations.diagram, 'not_applicable · 관계도로 어려움')
  assert.equal(r.generation.represent_latency_ms, 2000)
  assert.equal(exportFileName([r], new Date('2026-10-15T10:00:00Z')), 'cue-explorer_date_txt_2026-10-15T10-00-00.json')
})
