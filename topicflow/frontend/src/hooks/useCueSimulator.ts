// Text-based research simulator for the Cue Engine: the same engine and utterance schema as live voice, without
// STT or diarization errors. Talks to /api/cue (REST); each step waits for that utterance's evaluation.

import { authHeaders } from '../api/auth'
import { useCallback, useEffect, useRef, useState } from 'react'
import { emptyCueModel, fromSnapshot, type CueConfig, type CueModel, type CueSnapshot } from '../voice/cueModel'

export interface Scenario {
  id: string
  title: string
  language: string
  assisted_speaker: 'A' | 'B'
  expect: { cue: boolean | string; categories?: string[]; note?: string }
  turns: { speaker: 'A' | 'B'; text: string }[]
}

export interface CueStatus {
  available: boolean
  reason?: string
  llm?: string
  model?: string
  endpoint?: string
  allow_force?: boolean
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`/api/cue${path}`, {
    method,
    headers: authHeaders(body !== undefined),
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: 'no-store',
  })
  if (!res.ok) throw new Error(`${res.status}`)
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T)
}

export function useCueSimulator() {
  const [status, setStatus] = useState<CueStatus | null>(null)
  const [scenarios, setScenarios] = useState<Scenario[]>([])
  const [scenarioId, setScenarioId] = useState<string>('')
  const [cursor, setCursor] = useState(0)
  const [model, setModel] = useState<CueModel>(emptyCueModel)
  const [busy, setBusy] = useState(false)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const sid = useRef<string | null>(null)
  const stopRun = useRef(false)

  const apply = useCallback((snap: CueSnapshot) => {
    setModel((prev) => fromSnapshot(snap, performance.now(), prev))
  }, [])

  const refresh = useCallback(async () => {
    if (!sid.current) return
    try {
      apply(await call<CueSnapshot>('GET', `/sessions/${sid.current}`))
    } catch {
      /* transient; the next poll retries */
    }
  }, [apply])

  const ensureSession = useCallback(async (config?: Partial<CueConfig>): Promise<string> => {
    if (sid.current) return sid.current
    const snap = await call<CueSnapshot>('POST', '/sessions', { config: config ?? {} })
    sid.current = snap.session_id
    apply(snap)
    return snap.session_id
  }, [apply])

  useEffect(() => {
    void (async () => {
      try {
        setStatus(await call<CueStatus>('GET', '/status'))
        setScenarios(await call<Scenario[]>('GET', '/scenarios'))
      } catch {
        setStatus({ available: false, reason: 'server' })
      }
    })()
  }, [])

  // poll so expiries and other server-side lifecycle changes show up between steps
  useEffect(() => {
    const t = window.setInterval(() => void refresh(), 1000)
    return () => window.clearInterval(t)
  }, [refresh])

  const guarded = useCallback(async (fn: () => Promise<void>) => {
    setBusy(true)
    setError(null)
    try {
      await fn()
    } catch (e) {
      setError(`요청 실패 (${e instanceof Error ? e.message : 'error'}). 서버와 단서 엔진 설정을 확인해 주세요.`)
    } finally {
      setBusy(false)
    }
  }, [])

  const addUtterance = useCallback(
    (speaker: 'A' | 'B' | 'unknown', text: string, language?: string) =>
      guarded(async () => {
        const id = await ensureSession()
        await call('POST', `/sessions/${id}/utterances`, { speaker, text, language, wait: true })
        await refresh()
      }),
    [guarded, ensureSession, refresh],
  )

  const configure = useCallback(
    (update: Partial<CueConfig>) =>
      guarded(async () => {
        setModel((m) => ({ ...m, config: { ...m.config, ...update } }))
        const id = await ensureSession(update)
        await call('POST', `/sessions/${id}/config`, update)
        await refresh()
      }),
    [guarded, ensureSession, refresh],
  )

  const action = useCallback(
    (kind: 'trigger' | 'force' | 'dismiss' | 'reset') =>
      guarded(async () => {
        const id = await ensureSession()
        if (kind === 'trigger' || kind === 'force') await call('POST', `/sessions/${id}/trigger`, { force: kind === 'force', wait: true })
        else await call('POST', `/sessions/${id}/${kind}`)
        if (kind === 'reset') setCursor(0)
        await refresh()
      }),
    [guarded, ensureSession, refresh],
  )

  const scenario = scenarios.find((s) => s.id === scenarioId) ?? null

  const loadScenario = useCallback(
    (id: string) =>
      guarded(async () => {
        setScenarioId(id)
        setCursor(0)
        const sc = scenarios.find((s) => s.id === id)
        const sessionId = await ensureSession()
        await call('POST', `/sessions/${sessionId}/reset`)
        if (sc) await call('POST', `/sessions/${sessionId}/config`, { assisted_speaker: sc.assisted_speaker })
        await refresh()
      }),
    [guarded, ensureSession, scenarios, refresh],
  )

  const step = useCallback(async (): Promise<boolean> => {
    if (!scenario || cursor >= scenario.turns.length) return false
    const turn = scenario.turns[cursor]
    setCursor((c) => c + 1)
    await addUtterance(turn.speaker, turn.text, scenario.language)
    return cursor + 1 < scenario.turns.length
  }, [scenario, cursor, addUtterance])

  /** Plays the scenario from turn `start`, `gapMs` apart in real time (so cooldown/expiry behave as live). */
  const playFrom = useCallback(
    async (start: number, gapMs: number) => {
      if (!scenario) return
      setRunning(true)
      stopRun.current = false
      try {
        let sessionId = ''
        await guarded(async () => {
          sessionId = await ensureSession()
        })
        if (!sessionId) return // session could not be created: the error is shown, nothing to play
        for (let i = start; i < scenario.turns.length && !stopRun.current; i++) {
          const t = scenario.turns[i]
          setCursor(i + 1)
          await guarded(async () => {
            await call('POST', `/sessions/${sessionId}/utterances`, { speaker: t.speaker, text: t.text, language: scenario.language, wait: true })
            await refresh()
          })
          if (i + 1 < scenario.turns.length) await new Promise((r) => window.setTimeout(r, gapMs))
        }
      } finally {
        setRunning(false)
      }
    },
    [scenario, ensureSession, guarded, refresh],
  )

  const runAll = useCallback((gapMs: number) => playFrom(cursor, gapMs), [playFrom, cursor])

  /** Same conversation again from a fresh cue session state: reset, then play from the first turn. */
  const replay = useCallback(
    async (gapMs: number) => {
      if (!scenario) return
      await loadScenario(scenario.id)
      await playFrom(0, gapMs)
    },
    [scenario, loadScenario, playFrom],
  )

  // close the simulator session when the view goes away (bounded server-side state)
  useEffect(
    () => () => {
      stopRun.current = true // a playing scenario stops instead of posting to the deleted session
      if (sid.current) void fetch(`/api/cue/sessions/${sid.current}`, { method: 'DELETE', headers: authHeaders() }).catch(() => undefined)
    },
    [],
  )

  return {
    status,
    scenarios,
    scenario,
    scenarioId,
    cursor,
    model,
    busy,
    running,
    error,
    dismissError: () => setError(null),
    addUtterance,
    configure,
    action,
    loadScenario,
    step,
    runAll,
    replay,
    stop: () => {
      stopRun.current = true
    },
  }
}
