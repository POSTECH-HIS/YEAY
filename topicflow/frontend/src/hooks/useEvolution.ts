// Conversation Evolution state for one loaded script. Snapshots (state after turn N) are fetched one turn at a time
// (the server computes turn N from its cached N-1), kept in a per-script map and never refetched: moving backward,
// switching the assisted speaker or switching / comparing views reuses the same objects (no model call). Building ahead
// is sequential, cancellable and shows progress, so a long script never blocks the page.

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { call } from '../explore/api'
import type { Condition, ConditionResult, Snapshot } from '../explore/evolution'
import type { LoadedScript, Speaker } from '../explore/types'

export interface BuildProgress {
  done: number
  target: number
}

export function useEvolution(script: LoadedScript | null, turn: number, assisted: Speaker) {
  const snaps = useRef(new Map<number, Snapshot>()) // working copy for the build loop
  const [snapState, setSnapState] = useState<ReadonlyMap<number, Snapshot>>(() => new Map()) // immutable copy for rendering
  const [conditions, setConditions] = useState<ReadonlyMap<string, ConditionResult>>(() => new Map())
  const [progress, setProgress] = useState<BuildProgress | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [follow, setFollow] = useState(true) // build the state automatically up to the replay cursor
  const [pending, setPending] = useState<Condition | null>(null)
  const [arrivedAt, setArrivedAt] = useState(0) // performance.now() when the latest snapshot arrived (render timing)
  const run = useRef(0)
  const scriptId = script?.id ?? null
  const [stateFor, setStateFor] = useState<string | null>(scriptId)
  const latest = useRef(scriptId)
  if (stateFor !== scriptId) {
    // another script: its snapshots start empty (state adjusted during render; the build loop checks `latest`)
    setStateFor(scriptId)
    setSnapState(new Map())
    setConditions(new Map())
    setProgress(null)
    setError(null)
  }
  useEffect(() => {
    if (latest.current !== scriptId) {
      latest.current = scriptId
      snaps.current = new Map()
      run.current++
    }
  }, [scriptId])

  /** Highest N such that snapshots 1..N are all known. */
  const contiguous = useCallback(() => {
    let n = 0
    while (snaps.current.has(n + 1)) n++
    return n
  }, [])

  const build = useCallback(
    async (target: number) => {
      if (!scriptId || target < 1) return
      const my = ++run.current
      setError(null)
      const start = contiguous()
      for (let t = start + 1; t <= target; t++) {
        if (my !== run.current || latest.current !== scriptId) return // cancelled or superseded
        setProgress({ done: t - 1, target })
        try {
          const s = await call<Snapshot>('POST', '/api/explore/evolution', { script: scriptId, turn: t })
          if (my !== run.current || latest.current !== scriptId) return
          if (s.status === 'error') {
            setError(`턴 ${s.turn}의 상태를 만들지 못했어요 (${s.update.error ?? 'error'}). 다시 시도할 수 있어요.`)
            break
          }
          snaps.current.set(t, s)
          setSnapState(new Map(snaps.current))
          setArrivedAt(performance.now())
        } catch (e) {
          if (my === run.current) setError(`대화 상태 생성 실패: ${(e as Error).message}`)
          break
        }
      }
      if (my === run.current) setProgress(null)
    },
    [scriptId, contiguous],
  )

  const cancel = useCallback(() => {
    run.current++
    setProgress(null)
  }, [])

  useEffect(() => {
    if (!follow || turn <= contiguous()) return
    // debounced: scrubbing the turn slider starts one build for where it stops, not one per position
    const timer = window.setTimeout(() => void build(turn), 150)
    return () => window.clearTimeout(timer)
  }, [follow, turn, build, contiguous, scriptId])

  const suggest = useCallback(
    async (condition: Condition) => {
      if (!scriptId || turn < 1) return
      const key = `${turn}:${assisted}:${condition}`
      if (conditions.has(key)) return
      setPending(condition)
      setError(null)
      try {
        const r = await call<ConditionResult>('POST', '/api/explore/evolution/suggestions', { script: scriptId, turn, assisted_speaker: assisted, condition })
        setConditions((m) => new Map(m).set(key, r))
      } catch (e) {
        setError(`제안 생성 실패 (${condition}): ${(e as Error).message}`)
      } finally {
        setPending(null)
      }
    },
    [scriptId, turn, assisted, conditions],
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
    () => (['current_turn', 'window', 'evolution'] as Condition[]).map((c) => conditions.get(`${turn}:${assisted}:${c}`)).filter((r): r is ConditionResult => !!r),
    [conditions, turn, assisted],
  )

  return {
    current, previous, history, known, progress, error, arrivedAt,
    follow, setFollow, build, cancel, suggest, pending, conditionResults,
    dismissError: () => setError(null),
  }
}
