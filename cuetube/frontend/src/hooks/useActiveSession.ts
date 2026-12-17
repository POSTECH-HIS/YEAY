// Which session every device should show: the server's active session (GET /api/shared/active). Nothing here creates
// a session — only the explicit "새 세션" button does (createNew). Re-checked when the page comes back to the foreground
// and whenever the shown session stops being the active one (another device started a new session).

import { useCallback, useState } from 'react'
import { api, ApiError, errorMessage, type NewSessionSetup } from '../api/client'
import { useCheckOnReturn } from './useCheckOnReturn'

export type ActiveState = 'loading' | 'none' | 'ready' | 'error'

export function useActiveSession() {
  const [state, setState] = useState<ActiveState>('loading')
  const [sessionId, setSessionId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)

  const check = useCallback(async () => {
    try {
      const { session_id } = await api.sharedActive()
      setSessionId(session_id)
      setState(session_id ? 'ready' : 'none')
      setError(null)
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) return // the token gate / pairing screen takes over
      setState((s) => (s === 'ready' ? s : 'error')) // keep showing the session we have; say the check failed
      setError(errorMessage(err))
    }
  }, [])

  useCheckOnReturn(check)

  /** The explicit "새 세션": the server ends (keeps) the previous active session and activates a new one, with the two
   *  people's profiles bound (the pair chosen in the same step; without one, the pair used last). */
  const createNew = useCallback(async (pair?: NewSessionSetup): Promise<boolean> => {
    setCreating(true)
    try {
      const s = await api.sharedCreate(pair)
      setSessionId(s.session_id)
      setState('ready')
      return true
    } catch (err) {
      setError(errorMessage(err))
      return false
    } finally {
      setCreating(false)
    }
  }, [])

  const resume = useCallback(async (id: string): Promise<boolean> => {
    try {
      await api.sharedResume(id)
      setSessionId(id)
      setState('ready')
      return true
    } catch (err) {
      setError(errorMessage(err))
      return false
    }
  }, [])

  return { state, sessionId, error, creating, check, createNew, resume, dismissError: () => setError(null) }
}
