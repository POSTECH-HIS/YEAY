// Keeps one shared session in sync on this device: an event stream (fetch + text/event-stream, so the bearer token is
// sent as a header) with automatic reconnect, plus the responses of this device's own actions (newer version wins).

import { useCallback, useEffect, useRef, useState } from 'react'
import { api, ApiError, errorMessage, type SharedSession, type Speaker, type TurnSource, type Viewer } from '../api/client'
import { authHeaders, reportUnauthorized } from '../api/auth'
import { newer, parseSse, reconnectDelay } from '../term/model'

export type Connection = 'idle' | 'connecting' | 'live' | 'reconnecting' | 'ended'

export function useSharedSession(sessionId: string | null, viewer: Viewer) {
  const [session, setSessionState] = useState<SharedSession | null>(null)
  const [connection, setConnection] = useState<Connection>('idle')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const current = useRef<SharedSession | null>(null)

  const accept = useCallback((next: SharedSession) => {
    if (!newer(current.current, next)) return
    current.current = next
    setSessionState(next)
  }, [])

  useEffect(() => {
    current.current = null
    if (!sessionId) return
    const ctrl = new AbortController()
    let attempt = 0
    let stopped = false
    const run = async () => {
      while (!stopped) {
        setConnection(attempt === 0 ? 'connecting' : 'reconnecting')
        try {
          const res = await fetch(`/api/shared/${encodeURIComponent(sessionId)}/events?viewer=${viewer}`, {
            headers: authHeaders(), signal: ctrl.signal, cache: 'no-store',
          })
          if (res.status === 401 || res.status === 403) {
            reportUnauthorized()
            setConnection('idle')
            setError('접근 토큰이 필요하거나 올바르지 않아요.')
            return
          }
          if (res.status === 404) {
            setConnection('ended')
            setError('세션이 끝났거나 만료되었어요.')
            return
          }
          if (!res.ok || !res.body) throw new Error(String(res.status))
          setConnection('live')
          setError(null)
          attempt = 0
          const reader = res.body.getReader()
          const decoder = new TextDecoder()
          let buf = ''
          for (;;) {
            const { value, done } = await reader.read()
            if (done) break
            buf += decoder.decode(value, { stream: true })
            const { events, rest } = parseSse(buf)
            buf = rest
            for (const e of events) {
              if (e.event === 'ended') {
                setConnection('ended')
                setError('세션이 끝났어요.')
                return
              }
              if (e.event === 'session') accept(JSON.parse(e.data) as SharedSession)
            }
          }
        } catch {
          if (stopped) return
        }
        if (stopped) return
        attempt += 1
        setConnection('reconnecting')
        await new Promise((r) => window.setTimeout(r, reconnectDelay(attempt - 1)))
      }
    }
    void run()
    return () => {
      stopped = true
      ctrl.abort()
    }
  }, [sessionId, viewer, accept])

  const act = useCallback(
    async (fn: () => Promise<SharedSession>): Promise<boolean> => {
      setBusy(true)
      try {
        accept(await fn())
        setError(null)
        return true
      } catch (err) {
        setError(errorMessage(err))
        if (err instanceof ApiError && err.detail === 'session_not_found') setConnection('ended')
        return false
      } finally {
        setBusy(false)
      }
    },
    [accept],
  )

  const id = sessionId ?? ''
  return {
    session: session && session.session_id === sessionId ? session : null, // never show another session's state
    connection: sessionId ? connection : ('idle' as Connection),
    error,
    busy,
    dismissError: () => setError(null),
    addTurn: (speaker: Speaker, text: string, source: TurnSource = 'text') => act(() => api.sharedTurn(id, speaker, text, source, viewer)),
    bind: (speaker: Speaker, kind: 'none' | 'imported' | 'demo', ref: string | null) => act(() => api.sharedBind(id, speaker, kind, ref, viewer)),
    attachVoice: (voiceSessionId: string) => act(() => api.sharedAttachVoice(id, voiceSessionId, viewer)),
    enroll: (participant: Speaker) => act(() => api.sharedEnroll(id, participant, viewer)),
    resetEnroll: () => act(() => api.sharedResetEnroll(id, viewer)),
    setPersonalization: (on: boolean) => act(() => api.sharedPersonalization(id, on, viewer)),
    refresh: () => act(() => api.sharedRefresh(id, viewer)),
    reset: () => act(() => api.sharedReset(id, viewer)),
  }
}
