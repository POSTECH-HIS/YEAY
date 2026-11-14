// The session a phone shows: the one it joined by scanning the dashboard's QR code (GET /api/mobile/me). A phone never
// asks for the active session or the session list, and nothing here creates a session. Re-checked when the page
// comes back to the foreground. On the laptop (operator previewing #phone) it falls back to the active session.

import { useCallback, useEffect, useState } from 'react'
import { api, ApiError, errorMessage, type MobileMe } from '../api/client'

export type MobileState = 'loading' | 'ready' | 'none' | 'error'

export function useMobileSession() {
  const [state, setState] = useState<MobileState>('loading')
  const [me, setMe] = useState<MobileMe | null>(null)
  const [sessionId, setSessionId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const check = useCallback(async () => {
    try {
      const who = await api.mobileMe()
      let sid = who.session_id
      if (who.role === 'operator') sid = (await api.sharedActive()).session_id
      setMe(who)
      setSessionId(sid)
      setState(sid && who.session_status !== 'gone' ? 'ready' : 'none')
      setError(null)
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) return // revoked / expired: the QR screen takes over
      setState((s) => (s === 'ready' ? s : 'error'))
      setError(errorMessage(err))
    }
  }, [])

  useEffect(() => {
    void check() // eslint-disable-line react-hooks/set-state-in-effect -- fetch result, not derived state
    const onBack = () => {
      if (document.visibilityState === 'visible') void check()
    }
    document.addEventListener('visibilitychange', onBack)
    window.addEventListener('online', onBack)
    return () => {
      document.removeEventListener('visibilitychange', onBack)
      window.removeEventListener('online', onBack)
    }
  }, [check])

  return { state, me, sessionId, error, check }
}
