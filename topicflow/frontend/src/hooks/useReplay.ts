// Scenario Replay state: library, chosen scenario, one run at a time, step / play-all (sequential, cancellable).

import { useCallback, useEffect, useRef, useState } from 'react'
import { api, errorMessage, type ReplayRun, type ReplayScenario, type ReplayScenarioMeta } from '../api/client'

export function useReplay() {
  const [library, setLibrary] = useState<ReplayScenarioMeta[]>([])
  const [profileAvailable, setProfileAvailable] = useState(false)
  const [scenario, setScenario] = useState<ReplayScenario | null>(null)
  const [model, setModel] = useState<'sample' | 'profile'>('sample')
  const [run, setRunState] = useState<ReplayRun | null>(null)
  const [busy, setBusy] = useState(false)
  const [playing, setPlaying] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const stopRef = useRef(false)
  const runRef = useRef<ReplayRun | null>(null)
  const setRun = useCallback((r: ReplayRun | null) => {
    runRef.current = r
    setRunState(r)
  }, [])

  useEffect(() => {
    api.replayLibrary().then(
      (r) => {
        setLibrary(r.scenarios)
        setProfileAvailable(r.profile_available)
      },
      (e) => setError(errorMessage(e)),
    )
  }, [])

  const drop = useCallback(async () => {
    const old = runRef.current
    setRun(null)
    if (old) await api.replayDelete(old.run_id).catch(() => undefined)
  }, [setRun])

  const select = useCallback(
    async (id: string) => {
      stopRef.current = true
      setError(null)
      await drop()
      try {
        setScenario(await api.replayScenario(id))
      } catch (e) {
        setError(errorMessage(e))
      }
    },
    [drop],
  )

  const start = useCallback(async () => {
    if (!scenario) return null
    setError(null)
    await drop()
    try {
      const r = await api.replayCreate(scenario.id, model)
      setRun(r)
      return r
    } catch (e) {
      setError(errorMessage(e))
      return null
    }
  }, [scenario, model, drop, setRun])

  const stepOnce = useCallback(async (r: ReplayRun): Promise<ReplayRun | null> => {
    setBusy(true)
    try {
      const next = await api.replayStep(r.run_id)
      setRun(next)
      return next
    } catch (e) {
      setError(errorMessage(e))
      return null
    } finally {
      setBusy(false)
    }
  }, [setRun])

  const step = useCallback(async () => {
    const r = runRef.current ?? (await start())
    if (r && !r.finished) await stepOnce(r)
  }, [start, stepOnce])

  const playAll = useCallback(async () => {
    let r = runRef.current ?? (await start())
    stopRef.current = false
    setPlaying(true)
    while (r && !r.finished && !stopRef.current) r = await stepOnce(r)
    setPlaying(false)
  }, [start, stepOnce])

  useEffect(() => () => void drop(), [drop])

  return {
    library, profileAvailable, scenario, model, setModel, run, busy, playing, error,
    select, start, step, playAll, stop: () => (stopRef.current = true), dismissError: () => setError(null),
  }
}
