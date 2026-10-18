// Conversation Evolution state for one loaded script. Snapshots (state after turn N) are fetched one turn at a time
// (the server computes turn N from its cached N-1), kept in a per-script map and never refetched: moving backward,
// switching the assisted speaker or switching / comparing views reuses the same objects (no model call). Building ahead
// is sequential, cancellable and shows progress, so a long script never blocks the page.
// Fresh Inference: with a run id every request carries `run` (the server rebuilds the state from the empty state in
// an isolated namespace); a new run starts with empty client maps, and the runner (not the cursor) drives building.

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { call } from '../explore/api'
import type { Condition, ConditionWithProvenance, Snapshot } from '../explore/evolution'
import type { LoadedScript, Speaker } from '../explore/types'

export interface EvoCallOpts {
  signal?: AbortSignal
  turn?: number
}

export interface BuildProgress {
  done: number
  target: number
}

export function useEvolution(script: LoadedScript | null, turn: number, assisted: Speaker, run: string | null = null) {
  const snaps = useRef(new Map<number, Snapshot>()) // working copy for the build loop
  const [snapState, setSnapState] = useState<ReadonlyMap<number, Snapshot>>(() => new Map()) // immutable copy for rendering
  const [conditions, setConditions] = useState<ReadonlyMap<string, ConditionWithProvenance>>(() => new Map())
  const [progress, setProgress] = useState<BuildProgress | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [follow, setFollow] = useState(true) // build the state automatically up to the replay cursor
  const [pending, setPending] = useState<Condition | null>(null)
  const [arrivedAt, setArrivedAt] = useState(0) // performance.now() when the latest snapshot arrived (render timing)
  const gen = useRef(0) // build generation (cancel / supersede)
  const scriptId = script?.id ?? null
  const ns = scriptId ? `${scriptId}:${run ?? ''}` : null // snapshots belong to one script AND one run namespace
  const [stateFor, setStateFor] = useState<string | null>(ns)
  const latest = useRef(ns)
  if (stateFor !== ns) {
    // another script: its snapshots start empty (state adjusted during render; the build loop checks `latest`)
    setStateFor(ns)
    setSnapState(new Map())
    setConditions(new Map())
    setProgress(null)
    setError(null)
  }
  useEffect(() => {
    if (latest.current !== ns) {
      latest.current = ns
      snaps.current = new Map()
      gen.current++
    }
  }, [ns])

  /** Highest N such that snapshots 1..N are all known. */
  const contiguous = useCallback(() => {
    let n = 0
    while (snaps.current.has(n + 1)) n++
    return n
  }, [])

  /** Builds snapshots up to `target` in order; resolves with the last one built (or the error snapshot), null when
   *  cancelled or superseded. With a signal (Fresh Inference), transport errors are rethrown to the runner. */
  const build = useCallback(
    async (target: number, opts: EvoCallOpts = {}): Promise<Snapshot | null> => {
      if (!scriptId || target < 1) return null
      const my = ++gen.current
      const key = ns
      setError(null)
      const start = contiguous()
      let last: Snapshot | null = snaps.current.get(target) ?? null
      for (let t = start + 1; t <= target; t++) {
        if (my !== gen.current || latest.current !== key) return null // cancelled or superseded
        setProgress({ done: t - 1, target })
        try {
          const s = await call<Snapshot>('POST', '/api/explore/evolution', { script: scriptId, turn: t, ...(run ? { run } : {}) }, opts.signal)
          if (my !== gen.current || latest.current !== key) return null
          last = s
          if (s.status === 'error') {
            setError(`턴 ${s.turn}의 상태를 만들지 못했어요 (${s.update.error ?? 'error'}). 다시 시도할 수 있어요.`)
            break
          }
          snaps.current.set(t, s)
          setSnapState(new Map(snaps.current))
          setArrivedAt(performance.now())
        } catch (e) {
          if (my === gen.current && (e as Error).name !== 'AbortError') setError(`대화 상태 생성 실패: ${(e as Error).message}`)
          if (my === gen.current) setProgress(null)
          if (opts.signal) throw e
          return null
        }
      }
      if (my === gen.current) setProgress(null)
      return last
    },
    [scriptId, ns, run, contiguous],
  )

  const cancel = useCallback(() => {
    gen.current++
    setProgress(null)
  }, [])

  useEffect(() => {
    if (!follow || run || turn <= contiguous()) return // a Fresh Inference run builds through its runner
    // debounced: scrubbing the turn slider starts one build for where it stops, not one per position
    const timer = window.setTimeout(() => void build(turn), 150)
    return () => window.clearTimeout(timer)
  }, [follow, run, turn, build, contiguous, scriptId])

  const suggest = useCallback(
    async (condition: Condition, opts: EvoCallOpts = {}): Promise<ConditionWithProvenance | null> => {
      const t = opts.turn ?? turn
      if (!scriptId || t < 1) return null
      const key = `${t}:${assisted}:${condition}`
      const known = conditions.get(key)
      if (known) return known
      const at = ns
      setPending(condition)
      setError(null)
      try {
        const r = await call<ConditionWithProvenance>('POST', '/api/explore/evolution/suggestions', { script: scriptId, turn: t, assisted_speaker: assisted, condition, ...(run ? { run } : {}) }, opts.signal)
        if (latest.current !== at) return null // another script or run meanwhile
        setConditions((m) => new Map(m).set(key, r))
        return r
      } catch (e) {
        if ((e as Error).name !== 'AbortError') setError(`제안 생성 실패 (${condition}): ${(e as Error).message}`)
        if (opts.signal) throw e
        return null
      } finally {
        setPending(null)
      }
    },
    [scriptId, ns, run, turn, assisted, conditions],
  )

  const current = turn > 0 ? snapState.get(turn) ?? null : null
  const previous = turn > 1 ? snapState.get(turn - 1) ?? null : null
  const known = useMemo(() => {
    let n = 0
    while (snapState.has(n + 1)) n++
    return n
  }, [snapState])
  // history 1..turn: a new array only when the snapshots or the cursor change (memoized views compare by identity)
  const history = useMemo(() => {
    const out: Snapshot[] = []
    for (let t = 1; t <= Math.min(turn, known); t++) out.push(snapState.get(t)!)
    return out
  }, [snapState, turn, known])
  const conditionResults = useMemo(
    () => (['current_turn', 'window', 'evolution'] as Condition[]).map((c) => conditions.get(`${turn}:${assisted}:${c}`)).filter((r): r is ConditionWithProvenance => !!r),
    [conditions, turn, assisted],
  )

  return {
    current, previous, history, known, progress, error, arrivedAt, snapshots: snapState, conditions,
    follow, setFollow, build, cancel, suggest, pending, conditionResults,
    dismissError: () => setError(null),
  }
}
