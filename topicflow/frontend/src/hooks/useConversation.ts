// Conversation state and actions, independent of any UI.
// Future voice input (Qwen3-ASR) should call `submitTurn(speaker, text, 'asr')`.

import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError,
  api,
  errorMessage,
  type CompareResult,
  type Condition,
  type FeedbackAction,
  type Health,
  type RecommendationMode,
  type Session,
  type Speaker,
  type Turn,
  type TurnSource,
} from '../api/client'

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
  const [searching, setSearching] = useState(false)
  const [comparison, setComparison] = useState<CompareResult | null>(null)
  const [comparing, setComparing] = useState(false)
  const [needsToken, setNeedsToken] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const inFlight = useRef(false) // guards double submission even before React re-renders

  const fail = useCallback((err: unknown) => {
    if (err instanceof ApiError && err.status === 401) setNeedsToken(true)
    setError(errorMessage(err))
  }, [])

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
    setComparison(null)
    try {
      const old = readStoredId()
      if (old) await api.deleteSession(old).catch(() => undefined)
      const created = await api.createSession()
      storeId(created.session_id)
      setSession(created)
      setNeedsToken(false)
    } catch (err) {
      fail(err)
    } finally {
      inFlight.current = false
      setBusy(false)
    }
  }, [fail])

  const load = useCallback(async () => {
    await refreshHealth()
    const id = readStoredId()
    if (id) {
      try {
        setSession(await api.getSession(id))
        setNeedsToken(false)
        return
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) return fail(err)
        storeId(null)
      }
    }
    await startNewSession()
  }, [refreshHealth, startNewSession, fail])

  // Initial load: resume the tab's session if the server still has it.
  useEffect(() => {
    void load()
  }, [load])

  // Sends one request that returns an updated session, with shared busy/error handling.
  const run = useCallback(
    async (action: () => Promise<Session>, optimistic?: Turn): Promise<boolean> => {
      if (inFlight.current) return false
      inFlight.current = true
      setBusy(true)
      setError(null)
      if (optimistic) setPendingTurn(optimistic)
      try {
        setSession(await action())
        return true
      } catch (err) {
        fail(err)
        if (err instanceof ApiError && err.status === 404) {
          storeId(null)
          setSession(null)
        }
        return false
      } finally {
        setPendingTurn(null)
        inFlight.current = false
        setBusy(false)
      }
    },
    [fail],
  )

  /** True when submitTurn would accept a turn right now (a session exists and no turn is in flight). */
  const canSubmit = useCallback(() => session !== null && !inFlight.current, [session])

  const submitTurn = useCallback(
    async (speaker: Speaker, text: string, source: TurnSource = 'text'): Promise<boolean> => {
      const trimmed = text.trim()
      if (!session || !trimmed) return false
      setComparison(null)
      const ok = await run(() => api.addTurn(session.session_id, speaker, trimmed, source), {
        speaker,
        text: trimmed,
        timestamp: new Date().toISOString(),
        source,
      })
      void refreshHealth()
      return ok
    },
    [session, run, refreshHealth],
  )

  const setMode = useCallback(
    async (mode: RecommendationMode, profileSpeaker: Speaker) => {
      if (!session) return
      setComparison(null)
      await run(() => api.setMode(session.session_id, mode, profileSpeaker))
    },
    [session, run],
  )

  const setCondition = useCallback(
    async (condition: Condition, profileSpeaker: Speaker) => {
      if (!session) return
      setComparison(null)
      await run(() => api.setCondition(session.session_id, condition, profileSpeaker))
    },
    [session, run],
  )

  const refresh = useCallback(async () => {
    if (!session) return
    await run(() => api.refresh(session.session_id))
  }, [session, run])

  // Research signal; does not block the UI (no busy state) and failures are not shown as errors.
  const feedback = useCallback(
    async (suggestionId: string, action: FeedbackAction) => {
      if (!session) return
      try {
        const updated = await api.feedback(session.session_id, suggestionId, action)
        setSession((cur) => (cur && cur.session_id === updated.session_id ? { ...cur, feedback: updated.feedback } : cur))
      } catch {
        /* an old suggestion or a reset session: ignore */
      }
    },
    [session],
  )

  const compare = useCallback(async () => {
    if (!session || comparing) return
    setComparing(true)
    setError(null)
    try {
      setComparison(await api.compare(session.session_id))
    } catch (err) {
      fail(err)
    } finally {
      setComparing(false)
    }
  }, [session, comparing, fail])

  // The server only *plans* a search; it is executed here, once, when it appears.
  const plannedKey =
    session?.search?.status === 'planned' ? `${session.session_id}:${session.search.based_on_turn_count}:${session.search.query}` : null
  const lastSearchKey = useRef<string | null>(null)
  useEffect(() => {
    if (!plannedKey || !session || plannedKey === lastSearchKey.current) return
    lastSearchKey.current = plannedKey
    const id = session.session_id
    setSearching(true)
    api
      .runSearch(id)
      .then((updated) => setSession((cur) => (cur && cur.session_id === id ? updated : cur)))
      .catch((err) => {
        if (err instanceof ApiError && err.status === 409) return
        // The request itself failed: show the search as failed instead of leaving it "planned".
        setSession((cur) =>
          cur && cur.session_id === id && cur.search?.status === 'planned'
            ? { ...cur, search: { ...cur.search, status: 'error', message: 'YouTube 검색 요청에 실패했어요. 추천은 계속 동작합니다.' } }
            : cur,
        )
        if (err instanceof ApiError && err.status === 401) fail(err)
      })
      .finally(() => setSearching(false))
  }, [plannedKey, session, fail])

  return {
    session,
    health,
    pendingTurn,
    busy,
    searching,
    comparison,
    comparing,
    needsToken,
    error,
    submitTurn,
    canSubmit,
    setMode,
    setCondition,
    refresh,
    feedback,
    compare,
    closeComparison: () => setComparison(null),
    startNewSession,
    reload: load,
    dismissError: () => setError(null),
  }
}
