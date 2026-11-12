// The active profile slot's User Model: import, build-job polling, interest edits, evidence, slots, deletion.

import { useCallback, useEffect, useState } from 'react'
import { api, errorMessage, type Evidence, type InterestCreate, type InterestPatch, type UserModelState } from '../api/client'

const MAX_UPLOAD_BYTES = 5 * 1024 * 1024

export function useUserModel(active: boolean) {
  const [state, setState] = useState<UserModelState | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [evidence, setEvidence] = useState<Record<string, Evidence[]>>({})

  const load = useCallback(async () => {
    try {
      setState(await api.getUserModel())
    } catch (err) {
      setError(errorMessage(err))
    }
  }, [])

  useEffect(() => {
    if (active) void load()
  }, [active, load])

  // Poll while a build runs (possibly for a slot that is not active).
  const running = state?.job.status === 'running' || (state?.profiles.some((p) => p.building) ?? false)
  useEffect(() => {
    if (!active || !running) return
    const timer = window.setInterval(() => void load(), 2000)
    return () => window.clearInterval(timer)
  }, [active, running, load])

  const act = useCallback(
    async (action: () => Promise<unknown>, reload = false) => {
      setBusy(true)
      setError(null)
      try {
        const result = await action()
        if (reload || !result || typeof result !== 'object' || !('model' in result)) await load()
        else setState(result as UserModelState)
        setEvidence({})
      } catch (err) {
        setError(errorMessage(err))
      } finally {
        setBusy(false)
      }
    },
    [load],
  )

  const importFile = useCallback(
    async (file: File) => {
      if (file.size > MAX_UPLOAD_BYTES) {
        setError('파일이 너무 커요(최대 5MB). takeout_extract.py의 --since-days 또는 --max-watch 옵션으로 줄여 주세요.')
        return
      }
      const text = await file.text()
      await act(() => api.importUserData(text))
    },
    [act],
  )

  const loadEvidence = useCallback(async (id: string) => {
    try {
      const r = await api.interestEvidence(id)
      setEvidence((cur) => ({ ...cur, [id]: r.evidence }))
    } catch (err) {
      setError(errorMessage(err))
    }
  }, [])

  return {
    state,
    busy,
    error,
    evidence,
    importFile,
    loadEvidence,
    rebuild: () => act(api.rebuildUserModel),
    patch: (id: string, patch: InterestPatch) => act(() => api.patchInterest(id, patch)),
    add: (body: InterestCreate) => act(() => api.addInterest(body)),
    remove: (id: string) => act(() => api.removeInterest(id)),
    deleteData: () => act(api.deleteUserData),
    createSlot: (name: string) => act(() => api.createProfileSlot(name), true),
    activateSlot: (id: string) => act(() => api.activateProfileSlot(id), true),
    renameSlot: (id: string, name: string) => act(() => api.renameProfileSlot(id, name), true),
    deleteSlot: (id: string) => act(() => api.deleteProfileSlot(id), true),
    dismissError: () => setError(null),
  }
}
