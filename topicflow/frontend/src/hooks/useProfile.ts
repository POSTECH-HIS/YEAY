// YouTube interest profiles: several stored (one per person), one active. Import, job polling, edit, delete, switch.

import { useCallback, useEffect, useState } from 'react'
import { api, errorMessage, type InterestUpdate, type ProfileState } from '../api/client'

const MAX_UPLOAD_BYTES = 5 * 1024 * 1024

export function useProfile(active: boolean) {
  const [state, setState] = useState<ProfileState | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      setState(await api.getProfile())
    } catch (err) {
      setError(errorMessage(err))
    }
  }, [])

  useEffect(() => {
    if (active) void load()
  }, [active, load])

  // Poll while the server builds a profile (possibly one that is not active).
  const running = state?.job.status === 'running' || (state?.profiles.some((p) => p.building) ?? false)
  useEffect(() => {
    if (!active || !running) return
    const timer = window.setInterval(() => void load(), 2000)
    return () => window.clearInterval(timer)
  }, [active, running, load])

  const act = useCallback(async (action: () => Promise<ProfileState>) => {
    setBusy(true)
    setError(null)
    try {
      setState(await action())
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }, [])

  const importFile = useCallback(
    async (file: File) => {
      if (file.size > MAX_UPLOAD_BYTES) {
        setError('파일이 너무 커요(최대 5MB). takeout_extract.py의 --since-days 또는 --max-watch 옵션으로 줄여 주세요.')
        return
      }
      const text = await file.text()
      await act(() => api.importProfile(text))
    },
    [act],
  )

  return {
    state,
    busy,
    error,
    importFile,
    refresh: () => act(api.refreshProfile),
    updateInterest: (id: string, update: InterestUpdate) => act(() => api.updateInterest(id, update)),
    deleteInterest: (id: string) => act(() => api.deleteInterest(id)),
    deleteProfile: () => act(api.deleteProfile),
    createSlot: (name: string) => act(() => api.createProfileSlot(name)),
    activateSlot: (id: string) => act(() => api.activateProfileSlot(id)),
    renameSlot: (id: string, name: string) => act(() => api.renameProfileSlot(id, name)),
    dismissError: () => setError(null),
  }
}
