// Generation Inspector: pure derivations for the research panels. Everything shown comes from what the backend
// returned (results + trace summaries) or what this browser measured (render time); nothing is reconstructed.

import type { Provenance, ScriptTurn, Speaker, TraceStage } from './types.ts'

export type ResultKind = 'fresh' | 'fresh_reused' | 'generated' | 'cached' | 'failed' | 'cancelled' | 'deterministic'

export interface ResultStatus {
  kind: ResultKind
  label: string
  detail: string
}

const TIME = (iso?: string) => (iso ? iso.replace('T', ' ').replace(/\.\d+.*$/, '') + ' UTC' : '시각 미기록')

/**
 * Truthful label of one result: a cache hit is never called new, and a result generated inside a Fresh Inference run
 * is distinguished from one produced in the shared (cached replay) namespace.
 */
export function resultStatus(r: (Provenance & { status?: string; error?: string }) | null | undefined, activeRun: string | null): ResultStatus | null {
  if (!r) return null
  if (r.status === 'error') {
    const cancelled = r.error === 'cancelled'
    return { kind: cancelled ? 'cancelled' : 'failed', label: cancelled ? '취소됨' : '실패', detail: r.error ?? 'error' }
  }
  const hit = r.cache_status === 'hit'
  if (r.run) {
    const ours = r.run === activeRun
    if (hit) return { kind: 'fresh_reused', label: ours ? '이 실행에서 생성 · 재사용' : '다른 실행의 결과', detail: `${r.run} · 생성 ${TIME(r.generated_at)}` }
    return { kind: 'fresh', label: 'Fresh Inference (새로 추론)', detail: `${r.run} · ${TIME(r.generated_at)}` }
  }
  if (hit) return { kind: 'cached', label: '캐시된 결과', detail: `처음 생성 ${TIME(r.generated_at)}` }
  return { kind: 'generated', label: '새로 생성 (공유 캐시에 저장)', detail: TIME(r.generated_at) }
}

export const DETERMINISTIC: ResultStatus = { kind: 'deterministic', label: '결정적 렌더링', detail: '구조화된 출력 → 고정 규칙으로 그림 (모델 호출 없음)' }

export interface PipelineRow {
  part: string // which result the stage belongs to
  stage: string
  status: TraceStage['status']
  ms: number | null
  detail: string
  original?: boolean // a stage of the ORIGINAL generation shown for a cache hit (not executed by this request)
}

const STAGE_KO: Record<string, string> = {
  cache_lookup: '캐시 조회', context: '대화 입력 선택', input_check: '입력 확인 (미래 발화 없음)', state: '대화 상태 사용',
  'llm:suggestion': '모델: 사회적 제안', 'llm:representation': '모델: 표현 7형식', 'llm:strategies': '모델: 정보 유형 전략',
  'llm:explanation': '모델: 설명', 'llm:state_update': '모델: 대화 상태 갱신', 'validation:grounding': '검증: 근거·개념',
  'validation:formats': '검증: 형식 규칙', 'validation:strategies': '검증: 전략 규칙', 'compose:progressive': '결정적 구성: 단계적 펼침',
  reduce: '결정적 병합 (상태)', 'skip:carry_forward': '건너뜀: 맞장구 (모델 호출 없음)', 'gate:insufficient_context': '건너뜀: 맥락 부족',
  render: '브라우저 렌더링',
}

export function stageLabel(stage: string): string {
  return STAGE_KO[stage] ?? stage
}

function detailOf(st: TraceStage): string {
  const skip = new Set(['stage', 'status', 'ms'])
  return Object.entries(st)
    .filter(([k, v]) => !skip.has(k) && v !== null && v !== undefined && !(Array.isArray(v) && v.length === 0))
    .map(([k, v]) => `${k}=${Array.isArray(v) ? v.join(',') : typeof v === 'object' ? JSON.stringify(v) : String(v)}`)
    .join(' · ')
}

/** Executed stages of several results in order. For a cache hit: the lookup this request did, then (marked) the stages
 *  of the original generation that produced the cached result. */
export function pipelineRows(parts: { part: string; result: Provenance | null | undefined }[], renderMs?: number | null): PipelineRow[] {
  const rows: PipelineRow[] = []
  for (const { part, result } of parts) {
    if (!result?.trace) continue
    if (result.cache_status === 'hit' && result.request_trace) {
      for (const st of result.request_trace.stages) rows.push({ part, stage: st.stage, status: st.status, ms: st.ms, detail: detailOf(st) })
      for (const st of result.trace.stages) rows.push({ part, stage: st.stage, status: st.status, ms: st.ms, detail: detailOf(st), original: true })
    } else {
      for (const st of result.trace.stages) rows.push({ part, stage: st.stage, status: st.status, ms: st.ms, detail: detailOf(st) })
    }
  }
  if (renderMs !== undefined && renderMs !== null && rows.length) rows.push({ part: '화면', stage: 'render', status: 'ok', ms: Math.round(renderMs * 10) / 10, detail: '응답 도착 → 레이아웃 (이 브라우저에서 측정)' })
  return rows
}

export type Epistemic = 'observed' | 'inferred' | 'proposed'

export const EPISTEMIC_KO: Record<Epistemic, string> = { observed: '관찰됨 (발화에 있음)', inferred: '추정 (모델 해석)', proposed: '제안 (가능한 행동)' }

export interface EvidenceTurn extends ScriptTurn {
  role: 'user' | 'partner'
  in_context: boolean // sent to the model for this generation
  evidence: boolean // cited by the suggestion
  current: boolean
}

/** Turns 1..turn with what the model saw and what the suggestion cites. Never includes later turns. */
export function evidenceTurns(turns: ScriptTurn[], turn: number, assisted: Speaker, contextIds: string[] = [], evidenceIds: string[] = []): EvidenceTurn[] {
  const ctx = new Set(contextIds)
  const ev = new Set(evidenceIds)
  return turns.slice(0, Math.max(0, turn)).map((t) => ({
    ...t, role: t.speaker === assisted ? 'user' : 'partner', in_context: ctx.has(t.id), evidence: ev.has(t.id), current: t.index === turn,
  }))
}

/** Key terms are checked server-side to occur in the conversation (observed); the action and rationale are the
 *  model's (proposed / inferred). */
export function suggestionLayers(c: { action: string; rationale: string; key_terms: string[] }): { label: string; text: string; epistemic: Epistemic }[] {
  return [
    ...c.key_terms.map((k) => ({ label: '개념', text: k, epistemic: 'observed' as const })),
    { label: '이유', text: c.rationale || '—', epistemic: 'inferred' },
    { label: '제안 행동', text: c.action, epistemic: 'proposed' },
  ]
}
