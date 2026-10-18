// Fresh Inference / Live Scenario Replay driver (state machine in explore/runner.ts). The page supplies the per-turn
// pipeline (reveal one utterance, then the model calls of that page); this hook enforces one step at a time, manual
// or timed pacing (the interval starts after a step finishes), pause/resume, and cancellation: the in-flight request
// is aborted in the browser, the server is told to send no further model requests for the run, and late results are
// dropped by the reducer.

import { useCallback, useEffect, useLayoutEffect, useReducer, useRef } from 'react'
import { call } from '../explore/api'
import { IDLE, newRunId, nextMove, runReducer, type Pacing, type StageRecord } from '../explore/runner'

export interface StepContext {
  runId: string
  signal: AbortSignal
  stage: (s: StageRecord) => void
}

export function useRunner(total: number, pipeline: (turn: number, ctx: StepContext) => Promise<void>, onStart?: (runId: string) => void) {
  const [state, dispatch] = useReducer(runReducer, IDLE)
  const stateRef = useRef(state) // latest committed state for event handlers and the running step
  const abort = useRef<AbortController | null>(null)
  const pipelineRef = useRef(pipeline)
  useLayoutEffect(() => {
    stateRef.current = state
    pipelineRef.current = pipeline
  })

  const now = () => new Date().toISOString()

  const begin = useCallback(async () => {
    const s = stateRef.current
    if (nextMove(s) === 'none' || !s.runId) return // processing, paused, finished or cancelled: never queued
    const runId = s.runId
    const turn = s.turn + 1
    dispatch({ type: 'begin', runId, turn, at: now() })
    stateRef.current = { ...s, phase: 'processing', turn } // guard against a second click before React re-renders
    const ctrl = new AbortController()
    abort.current = ctrl
    const t0 = performance.now()
    try {
      await pipelineRef.current(turn, { runId, signal: ctrl.signal, stage: (stage) => dispatch({ type: 'stage', runId, turn, stage }) })
      dispatch({ type: 'done', runId, turn, at: now(), wall_ms: Math.round(performance.now() - t0) })
    } catch (e) {
      if (ctrl.signal.aborted) return // cancelled: the reducer already marked the step
      dispatch({ type: 'failed', runId, turn, at: now(), error: (e as Error).message || 'error', wall_ms: Math.round(performance.now() - t0) })
    } finally {
      if (abort.current === ctrl) abort.current = null
    }
  }, [])

  // timed playback: the next reveal is scheduled only while waiting (after the previous step finished)
  useEffect(() => {
    if (nextMove(state) !== 'auto') return
    const first = state.turn === 0
    const timer = window.setTimeout(() => void begin(), first ? 0 : state.gapS * 1000)
    return () => window.clearTimeout(timer)
  }, [state, begin])

  const cancelServer = (runId: string | null) => {
    if (runId) void call('POST', `/api/explore/runs/${encodeURIComponent(runId)}/cancel`).catch(() => undefined)
  }

  const start = useCallback(() => {
    const prev = stateRef.current
    if (prev.phase === 'processing') {
      abort.current?.abort()
      cancelServer(prev.runId)
    }
    const runId = newRunId()
    onStart?.(runId)
    dispatch({ type: 'start', runId, total, at: now() })
  }, [total, onStart])

  const cancel = useCallback(() => {
    const s = stateRef.current
    dispatch({ type: 'cancel', at: now() })
    abort.current?.abort()
    cancelServer(s.runId)
  }, [])

  const reset = useCallback(() => {
    const s = stateRef.current
    if (s.phase === 'processing') {
      abort.current?.abort()
      cancelServer(s.runId)
    }
    dispatch({ type: 'reset' })
  }, [])

  // leaving the page or switching script: stop the run (no orphaned inference on the server)
  useEffect(() => () => {
    abort.current?.abort()
    const s = stateRef.current
    if (s.phase === 'processing' || s.phase === 'waiting') cancelServer(s.runId)
  }, [])

  return {
    state,
    start,
    step: () => void begin(),
    pause: () => dispatch({ type: 'pause' }),
    resume: () => dispatch({ type: 'resume' }),
    cancel,
    reset,
    setPacing: (pacing: Pacing, gapS: number) => dispatch({ type: 'pacing', pacing, gapS }),
  }
}
