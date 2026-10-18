// Fresh Inference / Live Scenario Replay: a prerecorded script is revealed one utterance at a time and every step
// runs NEW model inference in an isolated run namespace (server caches keyed by the run id, evolution state rebuilt
// from the empty state). Pure state machine; the hook (useRunner) owns timers and network calls.
//
// Policies:
// - exactly one step in flight: a reveal while processing is ignored (no backlog, no queue of inference jobs);
// - a step reveals exactly turn+1 (never skips ahead; nothing beyond the revealed turn is ever requested);
// - timed playback waits for processing: the inter-turn interval starts when a step FINISHES (a slow turn delays the
//   next reveal instead of piling up), and a pause requested during processing takes effect when the step ends;
// - cancel stops the run: the in-flight request is aborted in the browser, the server is told not to send further
//   model requests for this run, and any late result is dropped (actions carry the run id and the turn).

export type Pacing = 'manual' | 'timed'
export type RunPhase = 'idle' | 'processing' | 'waiting' | 'paused' | 'finished' | 'cancelled'

export interface StageRecord {
  name: string // e.g. "상태 갱신", "사회적 제안", "표현 7형식", "정보 유형 전략", "렌더링"
  status: 'ok' | 'none' | 'error' | 'cancelled' | 'skipped' | 'insufficient_context'
  ms: number | null // model/server latency reported by the backend, or measured client time for rendering
  wall_ms?: number // browser-measured round trip
  cache_status?: 'hit' | 'miss'
  trace_id?: string
  generated_at?: string
  detail?: string
}

export interface StepRecord {
  turn: number
  status: 'processing' | 'done' | 'failed' | 'cancelled'
  started_at: string
  finished_at?: string
  wall_ms?: number
  stages: StageRecord[]
  error?: string
}

export interface RunState {
  runId: string | null
  phase: RunPhase
  turn: number // last revealed turn
  total: number
  pacing: Pacing
  gapS: number
  pauseAfter: boolean
  steps: StepRecord[]
  started_at?: string
}

export type RunAction =
  | { type: 'start'; runId: string; total: number; at: string }
  | { type: 'begin'; runId: string; turn: number; at: string }
  | { type: 'stage'; runId: string; turn: number; stage: StageRecord }
  | { type: 'done'; runId: string; turn: number; at: string; wall_ms: number }
  | { type: 'failed'; runId: string; turn: number; at: string; error: string; wall_ms: number }
  | { type: 'pause' }
  | { type: 'resume' }
  | { type: 'cancel'; at: string }
  | { type: 'pacing'; pacing: Pacing; gapS: number }
  | { type: 'reset' }

export const IDLE: RunState = { runId: null, phase: 'idle', turn: 0, total: 0, pacing: 'manual', gapS: 4, pauseAfter: false, steps: [] }

function patchStep(s: RunState, turn: number, f: (x: StepRecord) => StepRecord): StepRecord[] {
  return s.steps.map((x) => (x.turn === turn ? f(x) : x))
}

export function runReducer(s: RunState, a: RunAction): RunState {
  switch (a.type) {
    case 'start':
      return { ...IDLE, pacing: s.pacing, gapS: s.gapS, runId: a.runId, total: a.total, phase: 'waiting', started_at: a.at }
    case 'reset':
      return { ...IDLE, pacing: s.pacing, gapS: s.gapS }
    case 'pacing':
      return { ...s, pacing: a.pacing, gapS: Math.max(0, Math.min(120, a.gapS)) }
    case 'begin': {
      // one step at a time, exactly the next utterance, only while the run is active and not paused
      if (a.runId !== s.runId || s.phase !== 'waiting' || a.turn !== s.turn + 1 || a.turn > s.total) return s
      return { ...s, phase: 'processing', turn: a.turn, steps: [...s.steps, { turn: a.turn, status: 'processing', started_at: a.at, stages: [] }] }
    }
    case 'stage': {
      const step = s.steps.find((x) => x.turn === a.turn)
      if (a.runId !== s.runId || !step || step.status !== 'processing') return s // stale: cancelled run or finished step
      return { ...s, steps: patchStep(s, a.turn, (x) => ({ ...x, stages: [...x.stages, a.stage] })) }
    }
    case 'done':
    case 'failed': {
      const step = s.steps.find((x) => x.turn === a.turn)
      if (a.runId !== s.runId || !step || step.status !== 'processing') return s
      const steps = patchStep(s, a.turn, (x) => ({
        ...x, status: a.type === 'done' ? 'done' : 'failed', finished_at: a.at, wall_ms: a.wall_ms, ...(a.type === 'failed' ? { error: a.error } : {}),
      }))
      // a failed step pauses the run so the researcher can inspect it (never silently skipped)
      const phase: RunPhase = s.turn >= s.total ? 'finished' : a.type === 'failed' || s.pauseAfter ? 'paused' : 'waiting'
      return { ...s, steps, phase, pauseAfter: false }
    }
    case 'pause':
      if (s.phase === 'processing') return { ...s, pauseAfter: true }
      return s.phase === 'waiting' ? { ...s, phase: 'paused' } : s
    case 'resume':
      return s.phase === 'paused' || (s.phase === 'processing' && s.pauseAfter) ? { ...s, phase: s.phase === 'paused' ? 'waiting' : s.phase, pauseAfter: false } : s
    case 'cancel':
      if (!s.runId || s.phase === 'finished' || s.phase === 'cancelled' || s.phase === 'idle') return s
      return { ...s, phase: 'cancelled', pauseAfter: false, steps: s.steps.map((x) => (x.status === 'processing' ? { ...x, status: 'cancelled', finished_at: a.at } : x)) }
  }
}

/** What the scheduler may do now: reveal the next utterance automatically (timed), wait for a click, or nothing. */
export function nextMove(s: RunState): 'auto' | 'manual' | 'none' {
  if (s.phase !== 'waiting' || s.turn >= s.total || !s.runId) return 'none'
  return s.pacing === 'timed' ? 'auto' : 'manual'
}

export function newRunId(): string {
  const bytes = new Uint8Array(6)
  crypto.getRandomValues(bytes)
  return `fresh-${[...bytes].map((b) => b.toString(36).padStart(2, '0')).join('').slice(0, 10)}`
}

/** Model-side latency of a step (sum of backend-reported stage latencies; cache hits count 0). */
export function modelMs(step: StepRecord): number {
  return step.stages.reduce((n, x) => n + (x.cache_status === 'hit' ? 0 : x.ms ?? 0), 0)
}

export const PHASE_KO: Record<RunPhase, string> = {
  idle: '시작 전', processing: '처리 중', waiting: '다음 발화 대기', paused: '일시정지', finished: '완료', cancelled: '취소됨',
}
