// Conversation state and actions, independent of any UI.
// Future voice input (Qwen3-ASR) should call `submitTurn(speaker, text, 'asr')`.

import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, api, errorMessage, type Health, type Session, type Speaker, type Turn, type TurnSource } from '../api/client'

const STORAGE_KEY = 'topicflow.session_id'

function readStoredId(): string | null {
  try {
    return sessionStorage.getItem(STORAGE_KEY)
  } catch {
    return null
  }
}

function storeId(id: string | null) {
  try {
    if (id) sessionStorage.setItem(STORAGE_KEY, id)
    else sessionStorage.removeItem(STORAGE_KEY)
  } catch {
    /* storage unavailable: session just won't survive a reload */
  }
}

export function useConversation() {
  const [session, setSession] = useState<Session | null>(null)
  const [health, setHealth] = useState<Health | null>(null)
  const [pendingTurn, setPendingTurn] = useState<Turn | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const inFlight = useRef(false) // guards double submission even before React re-renders

  const refreshHealth = useCallback(async () => {
    try {
      setHealth(await api.health())
    } catch {
      setHealth(null)
    }
  }, [])

  const startNewSession = useCallback(async () => {
    if (inFlight.current) return
    inFlight.current = true
    setBusy(true)
    setError(null)
    try {
      const old = readStoredId()
      if (old) await api.deleteSession(old).catch(() => undefined)
      const created = await api.createSession()
      storeId(created.session_id)
      setSession(created)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      inFlight.current = false
      setBusy(false)
    }
  }, [])

  // Initial load: resume the tab's session if the server still has it.
  useEffect(() => {
    let cancelled = false
    void (async () => {
      await refreshHealth()
      const id = readStoredId()
      if (id) {
        try {
          const existing = await api.getSession(id)
          if (!cancelled) setSession(existing)
          return
        } catch {
          storeId(null)
        }
      }
      if (!cancelled) await startNewSession()
    })()
    return () => {
      cancelled = true
    }
  }, [refreshHealth, startNewSession])

  const submitTurn = useCallback(
    async (speaker: Speaker, text: string, source: TurnSource = 'text'): Promise<boolean> => {
      const trimmed = text.trim()
      if (!session || !trimmed || inFlight.current) return false
      inFlight.current = true
      setBusy(true)
      setError(null)
      setPendingTurn({ speaker, text: trimmed, timestamp: new Date().toISOString(), source })
      try {
        setSession(await api.addTurn(session.session_id, speaker, trimmed, source))
        return true
      } catch (err) {
        setError(errorMessage(err))
        if (err instanceof ApiError && err.status === 404) {
          storeId(null)
          setSession(null)
        }
        return false
      } finally {
        setPendingTurn(null)
        inFlight.current = false
        setBusy(false)
        void refreshHealth()
      }
    },
    [session, refreshHealth],
  )

  /** True when submitTurn would accept a turn right now (a session exists and no turn is in flight). */
  const canSubmit = useCallback(() => session !== null && !inFlight.current, [session])

  return {
    session,
    health,
    pendingTurn,
    busy,
    error,
    submitTurn,
    canSubmit,
    startNewSession,
    dismissError: () => setError(null),
  }
}
