// The active profile slot's User Model: Takeout upload, build-job polling, interest edits, evidence, versions, slots,
// deletion.

import { useCallback, useEffect, useState } from 'react'
import { api, errorMessage, FILE_TOO_LARGE, type Evidence, type InterestCreate, type InterestPatch, type JobState, type ModelVersion, type UserModelState } from '../api/client'
import { revocationNotice } from '../api/revocation'
import { jobExplaining } from '../usermodel/job'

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

  // While an analysis runs (possibly for a slot that is not active), poll the small job endpoint: the server's job is
  // the truth (a reload, another browser or a server restart all read the same record). A failed poll means the
  // browser lost the server, not that the analysis failed: it is shown as such and polling continues.
  const [job, setJob] = useState<JobState | null>(null)
  const [link, setLink] = useState<{ ok: boolean; at: number }>(() => ({ ok: true, at: Date.now() }))
  const status = job?.job.status ?? state?.job.status
  const running = status === 'running' || status === 'cancelling' || !!job?.building_slot || (state?.profiles.some((p) => p.building) ?? false)
  useEffect(() => {
    if (!active || !running) return
    let alive = true
    let wasRunning = true
    let sawSaved = false
    const tick = async () => {
      try {
        const j = await api.userModelJob()
        if (!alive) return
        setJob(j)
        setLink({ ok: true, at: Date.now() })
        const now = j.job.status === 'running' || j.job.status === 'cancelling' || !!j.building_slot
        if (wasRunning && !now) void load() // finished / failed / cancelled: read the new profile and versions
        else if (!sawSaved && jobExplaining(j.job)) {
          sawSaved = true
          void load() // the profile is saved and usable; only its descriptions are still being written
        }
        wasRunning = now
      } catch {
        if (alive) setLink((l) => ({ ok: false, at: l.at }))
      }
    }
    void tick()
    const timer = window.setInterval(() => void tick(), 1500)
    return () => { alive = false; window.clearInterval(timer) }
  }, [active, running, load])
  // the job shown: the polled one when it belongs to the active slot, else the one in the full state
  const shownJob = job && job.active_id === state?.active_id ? job.job : state?.job

  const act = useCallback(
    async (action: () => Promise<unknown>, reload = false) => {
      setBusy(true)
      setError(null)
      try {
        const result = await action()
        if (reload || !result || typeof result !== 'object' || !('model' in result)) await load()
        else setState(result as UserModelState)
        setJob(null) // the next poll (or the state just read) is the truth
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
        setError(FILE_TOO_LARGE)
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
    job: shownJob,
    jobState: job,
    link,
    busy,
    error,
    evidence,
    versions,
    uploadTakeout,
    loadEvidence,
    loadVersions,
    deleteTakeout: () => act(api.deleteTakeout),
    rebuild: () => act(api.rebuildUserModel),
    refresh: () => load(),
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
