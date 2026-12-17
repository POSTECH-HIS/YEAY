// Keeps one session in sync on this device. The server is the source of truth; this hook only mirrors it:
// - an event stream (fetch + text/event-stream, so the bearer token is sent as a header) with automatic reconnect;
//   a reconnect sends the last version it saw (`since`), so nothing is re-sent and nothing is missed;
// - a watchdog: the server sends a keepalive every 15 s, so 45 s of silence means a dead connection -> reconnect;
// - coming back to the page (screen unlocked, tab shown) or back online reconnects at once instead of waiting;
// - responses of this device's own actions are applied too (the newer version wins, whichever arrives first).
// A dropped connection never ends or replaces the session: only "gone" (erased on the server) does; "revoked"
// (a phone disconnected on the dashboard) sends the phone back to the QR screen.

import { useCallback, useEffect, useRef, useState } from 'react'
import { api, ApiError, errorMessage, type CardFeedback, type SharedSession, type Speaker, type TurnSource, type Viewer } from '../api/client'
import { authHeaders, reportUnauthorized } from '../api/auth'
import { newer, parseSse, reconnectDelay } from '../term/model'
import { bi } from '../i18n.ts'

export type Connection = 'idle' | 'connecting' | 'live' | 'reconnecting' | 'gone'
const SILENCE_MS = 45_000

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
    let attempt = 0
    let stopped = false
    let ctrl = new AbortController()
    let wake: (() => void) | null = null
    let watchdog = 0
    const pet = () => {
      window.clearTimeout(watchdog)
      watchdog = window.setTimeout(() => ctrl.abort(), SILENCE_MS)
    }
    const run = async () => {
      while (!stopped) {
        setConnection(attempt === 0 ? 'connecting' : 'reconnecting')
        ctrl = new AbortController()
        try {
          const since = current.current?.session_id === sessionId ? current.current.version : -1
          const res = await fetch(`/api/shared/${encodeURIComponent(sessionId)}/events?viewer=${viewer}&since=${since}`, {
            headers: authHeaders(), signal: ctrl.signal, cache: 'no-store',
          })
          if (res.status === 401) {
            reportUnauthorized()
            setConnection('idle')
            setError(bi('접근이 거부되었어요. 이 기기를 다시 연결해 주세요.', 'Access was denied. Please reconnect this device.'))
            return
          }
          if (res.status === 404 || res.status === 403) { // erased, or not this phone's session
            setConnection('gone')
            return
          }
          if (!res.ok || !res.body) throw new Error(String(res.status))
          setConnection('live')
          setError(null)
          attempt = 0
          pet()
          const reader = res.body.getReader()
          const decoder = new TextDecoder()
          let buf = ''
          for (;;) {
            const { value, done } = await reader.read()
            if (done) break
            pet()
            buf += decoder.decode(value, { stream: true })
            const { events, rest } = parseSse(buf)
            buf = rest
            for (const e of events) {
              if (e.event === 'gone') {
                setConnection('gone')
                return
              }
              if (e.event === 'revoked') { // this phone was disconnected on the dashboard (or its access expired)
                reportUnauthorized()
                setConnection('idle')
                return
              }
              if (e.event === 'session') accept(JSON.parse(e.data) as SharedSession)
            }
          }
        } catch {
          if (stopped) return
        } finally {
          window.clearTimeout(watchdog)
        }
        if (stopped) return
        attempt += 1
        setConnection('reconnecting')
        await new Promise<void>((r) => {
          const t = window.setTimeout(r, reconnectDelay(attempt - 1))
          wake = () => { window.clearTimeout(t); r() }
        })
        wake = null
      }
    }
    const onBack = () => {
      if (document.visibilityState !== 'visible') return
      if (wake) wake() // waiting to reconnect: go now
    }
    document.addEventListener('visibilitychange', onBack)
    window.addEventListener('online', onBack)
    window.addEventListener('focus', onBack)
    void run()
    return () => {
      stopped = true
      ctrl.abort()
      wake?.()
      window.clearTimeout(watchdog)
      document.removeEventListener('visibilitychange', onBack)
      window.removeEventListener('online', onBack)
      window.removeEventListener('focus', onBack)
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
        if (err instanceof ApiError && err.detail === 'session_not_found') setConnection('gone')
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
    bind: (speaker: Speaker, kind: 'none' | 'imported', ref: string | null) => act(() => api.sharedBind(id, speaker, kind, ref, viewer)),
    attachVoice: (voiceSessionId: string) => act(() => api.sharedAttachVoice(id, voiceSessionId, viewer)),
    enroll: (participant: Speaker) => act(() => api.sharedEnroll(id, participant, viewer)),
    resetEnroll: () => act(() => api.sharedResetEnroll(id, viewer)),
    assignVoice: (voice: string, participant: Speaker) => act(() => api.sharedAssignVoice(id, voice, participant, viewer)),
    setPersonalization: (on: boolean) => act(() => api.sharedPersonalization(id, on, viewer)),
    refresh: () => act(() => api.sharedRefresh(id, viewer)),
    feedback: (suggestionId: string, value: CardFeedback | null) => act(() => api.sharedFeedback(id, suggestionId, value, viewer)),
  }
}
