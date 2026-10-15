// "Analyze Scenario": offline batch exploration over a whole loaded script, started and cancelled by the
// researcher. One request at a time; each turn's request carries only turns 1..N (the server slices the script).
// Exploration batches use /api/explore (cached per turn, so the main view can reuse a result); Natural batches
// replay the script through a fresh, separate Cue Engine simulator session that is deleted afterwards.

import { useCallback, useRef, useState } from 'react'
import { call } from '../explore/api'
import { candidatesToRepresent, runSequential, type BatchExploreEntry, type BatchMode, type BatchNaturalEntry, type BatchProgress, type RepsOption } from '../explore/batch'
import { buildBatch, type BatchAnalysis } from '../explore/exportRecord'
import { eligibleTurns, type EligibleRule } from '../explore/replay'
import type { LoadedScript, RepresentResult, Speaker, SuggestResult } from '../explore/types'
import type { DecisionRecord } from '../voice/cueModel'

export interface BatchSettings {
  mode: BatchMode
  eligible: EligibleRule
  reps: RepsOption
  gapS: number // Natural Mode only: real seconds between turns (the engine's cooldown/display timers are wall-clock)
}

function pause(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (ms <= 0 || signal.aborted) return resolve()
    const t = window.setTimeout(resolve, ms)
    signal.addEventListener('abort', () => { window.clearTimeout(t); resolve() }, { once: true })
  })
}

export function useScenarioBatch(script: LoadedScript | null, assisted: Speaker) {
  const [running, setRunning] = useState(false)
  const [progress, setProgress] = useState<BatchProgress | null>(null)
  const [result, setResult] = useState<BatchAnalysis | null>(null)
  const [error, setError] = useState<string | null>(null)
  const abort = useRef<AbortController | null>(null)

  const start = useCallback(
    async (settings: BatchSettings) => {
      if (!script || abort.current) return
      const ctrl = new AbortController()
      abort.current = ctrl
      setRunning(true)
      setError(null)
      setResult(null)
      const base = { script, assisted, mode: settings.mode, eligible: settings.eligible, reps: settings.reps, gapS: settings.gapS }
      try {
        if (settings.mode === 'explore') {
          const turns = eligibleTurns(script.turns, assisted, settings.eligible)
          const done: BatchExploreEntry[] = []
          const { cancelled } = await runSequential(
            turns,
            async (turn, signal): Promise<BatchExploreEntry> => {
              let suggest: SuggestResult
              try {
                suggest = await call<SuggestResult>('POST', '/api/explore/suggestions', { script: script.id, turn, assisted_speaker: assisted }, signal)
              } catch (e) {
                if (signal.aborted) throw e
                return { turn, suggest: null, representations: [], error: (e as Error).message }
              }
              const representations: BatchExploreEntry['representations'] = []
              for (const c of candidatesToRepresent(suggest, settings.reps)) {
                if (signal.aborted) break
                try {
                  const r = await call<RepresentResult>('POST', '/api/explore/representations', { script: script.id, turn, assisted_speaker: assisted, suggestion: c }, signal)
                  representations.push({ candidate_id: c.id, result: r })
                } catch (e) {
                  if (signal.aborted) throw e
                  representations.push({ candidate_id: c.id, result: null, error: (e as Error).message })
                }
              }
              return { turn, suggest, representations }
            },
            {
              signal: ctrl.signal,
              onStart: (turn, p) => setProgress({ ...p, current: turn }),
              onResult: (r, p) => {
                done.push(r)
                setProgress(p)
                setResult(buildBatch({ ...base, completed: false, explore: [...done] }))
              },
            },
          )
          setResult(buildBatch({ ...base, completed: !cancelled, explore: done }))
        } else {
          const session = await call<{ session_id: string }>('POST', '/api/cue/sessions', { config: { assisted_speaker: assisted, mode: 'auto' } })
          const done: BatchNaturalEntry[] = []
          try {
            const { cancelled } = await runSequential(
              script.turns,
              async (t, signal): Promise<BatchNaturalEntry> => {
                if (t.index > 1) await pause(settings.gapS * 1000, signal)
                if (signal.aborted) throw new DOMException('aborted', 'AbortError')
                try {
                  const r = await call<{ decision: DecisionRecord | null; current_cue: { keyword: string; brief_text: string; category: string } | null }>(
                    'POST', `/api/cue/sessions/${session.session_id}/utterances`, { speaker: t.speaker, text: t.text, wait: true }, signal,
                  )
                  const cue = r.decision?.outcome === 'displayed' && r.current_cue ? { keyword: r.current_cue.keyword, brief_text: r.current_cue.brief_text, category: r.current_cue.category } : null
                  return { turn: t.index, speaker: t.speaker, decision: r.decision, cue }
                } catch (e) {
                  if (signal.aborted) throw e
                  return { turn: t.index, speaker: t.speaker, decision: null, cue: null, error: (e as Error).message }
                }
              },
              {
                signal: ctrl.signal,
                onStart: (t, p) => setProgress({ ...p, current: t.index }),
                onResult: (r, p) => {
                  done.push(r)
                  setProgress(p)
                  setResult(buildBatch({ ...base, completed: false, natural: [...done] }))
                },
              },
            )
            setResult(buildBatch({ ...base, completed: !cancelled, natural: done }))
          } finally {
            await call('DELETE', `/api/cue/sessions/${session.session_id}`).catch(() => undefined)
          }
        }
      } catch (e) {
        setError(`일괄 분석 오류: ${(e as Error).message}`)
      } finally {
        abort.current = null
        setRunning(false)
      }
    },
    [script, assisted],
  )

  const cancel = useCallback(() => abort.current?.abort(), [])
  const clear = useCallback(() => {
    if (!abort.current) {
      setResult(null)
      setProgress(null)
    }
  }, [])

  return { running, progress, result, error, start, cancel, clear }
}
