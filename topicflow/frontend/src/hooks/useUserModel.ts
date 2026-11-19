// The active profile slot's User Model: Takeout upload, build-job polling, interest edits, evidence, versions, slots,
// deletion.

import { useCallback, useEffect, useState } from 'react'
import { api, errorMessage, type Evidence, type InterestCreate, type InterestPatch, type ModelVersion, type UserModelState } from '../api/client'
import { revocationNotice } from '../api/revocation'

const MAX_UPLOAD_BYTES = 256 * 1024 * 1024 // server default TAKEOUT_MAX_UPLOAD_BYTES

export function useUserModel(active: boolean) {
  const [state, setState] = useState<UserModelState | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [evidence, setEvidence] = useState<Record<string, Evidence[]>>({})
  const [versions, setVersions] = useState<ModelVersion[] | null>(null)
  const [notice, setNotice] = useState<{ text: string; warn: boolean } | null>(null) // e.g. the Google side of a deletion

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

  const uploadTakeout = useCallback(
    async (file: File) => {
      if (file.size > MAX_UPLOAD_BYTES) {
        setError('파일이 너무 커요. Takeout에서 YouTube의 "기록"만 골라 다시 내보내 주세요.')
        return
      }
      await act(() => api.uploadTakeout(file), true)
    },
    [act],
  )

  const loadVersions = useCallback(async () => {
    try {
      setVersions((await api.modelVersions()).versions)
    } catch (err) {
      setError(errorMessage(err))
    }
  }, [])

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
    versions,
    uploadTakeout,
    loadEvidence,
    loadVersions,
    deleteTakeout: () => act(api.deleteTakeout),
    rebuild: () => act(api.rebuildUserModel),
    cancelBuild: () => act(api.cancelUserModelBuild),
    patch: (id: string, patch: InterestPatch) => act(() => api.patchInterest(id, patch)),
    add: (body: InterestCreate) => act(() => api.addInterest(body)),
    remove: (id: string) => act(() => api.removeInterest(id)),
    deleteData: () => act(api.deleteUserData),
    createSlot: (name: string) => act(() => api.createProfileSlot(name), true),
    activateSlot: (id: string) => act(() => api.activateProfileSlot(id), true),
    renameSlot: (id: string, name: string) => act(() => api.renameProfileSlot(id, name), true),
    deleteSlot: (id: string) =>
      act(async () => {
        const r = await api.deleteProfileSlot(id)
        setNotice(revocationNotice(r.google_revocation))
        return r
      }, true),
    notice,
    dismissNotice: () => setNotice(null),
    dismissError: () => setError(null),
  }
}
