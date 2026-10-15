// Social Cue Representation Explorer state: script (built-in scenario, server folder, uploaded file or pasted
// text — all parsed by the same server-side parser, and identical once loaded), replay cursor, Natural Mode (the
// unchanged Cue Engine via its simulator API) and Exploration Mode (/api/explore: candidate social actions -> one
// selected action in every format). Only turns up to the cursor are ever sent anywhere. Every request carries a token; a response is applied
// only if it still matches the newest request for the current selection (no stale overwrites).

import { useCallback, useEffect, useRef, useState } from 'react'
import { call } from '../explore/api'
import { buildRecord, download, exportFileName, type ExampleRecord } from '../explore/exportRecord'
import { naturalPlan } from '../explore/replay'
import type { Candidate, FormatAnnotation, FormatKey, LoadedScript, RepresentResult, ScenarioMeta, ScriptFormat, Speaker, SuggestResult } from '../explore/types'
import type { DecisionRecord } from '../voice/cueModel'

export type Mode = 'natural' | 'explore'

export interface NaturalTurn {
  turn: number
  decision: DecisionRecord | null // null: nothing evaluated (e.g. engine waiting) — shown as "no decision"
  cue: { keyword: string; brief_text: string; category: string } | null
}

export function useExplorer() {
  const [scripts, setScripts] = useState<{ name: string }[]>([])
  const [library, setLibrary] = useState<ScenarioMeta[]>([])
  const [script, setScript] = useState<LoadedScript | null>(null)
  const [preview, setPreview] = useState<LoadedScript | null>(null) // parsed upload/paste awaiting confirmation
  const [turn, setTurnState] = useState(0) // 0 = nothing revealed yet
  const [assisted, setAssistedState] = useState<Speaker>('A')
  const [mode, setMode] = useState<Mode>('explore')
  const [playing, setPlaying] = useState(false)
  const [gapS, setGapS] = useState(4)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [status, setStatus] = useState<{ available: boolean; model?: string; endpoint?: string; prompt_version?: string } | null>(null)

  // exploration
  const [suggest, setSuggest] = useState<SuggestResult | null>(null)
  const [selected, setSelected] = useState<Candidate | null>(null)
  const [represent, setRepresent] = useState<RepresentResult | null>(null)
  const [annotations, setAnnotations] = useState<Partial<Record<FormatKey, FormatAnnotation>>>({})
  const [collection, setCollection] = useState<ExampleRecord[]>([])
  const token = useRef(0)

  // natural mode (Cue Engine unchanged, through the cue simulator API)
  const [natural, setNatural] = useState<NaturalTurn[]>([])
  const cueSession = useRef<string | null>(null)
  const fed = useRef(0)
  const naturalChain = useRef<Promise<void>>(Promise.resolve())

  useEffect(() => {
    void (async () => {
      try {
        setStatus(await call('GET', '/api/explore/status'))
        setLibrary(await call('GET', '/api/explore/library'))
        setScripts(await call('GET', '/api/explore/scripts'))
      } catch (e) {
        setError(`탐색기 서버에 연결하지 못했어요 (${(e as Error).message})`)
      }
    })()
  }, [])

  const clearExploration = useCallback(() => {
    token.current++ // invalidates in-flight requests
    setSuggest(null)
    setSelected(null)
    setRepresent(null)
    setAnnotations({})
  }, [])

  // ---- script ----

  const resetNatural = useCallback(async () => {
    fed.current = 0
    setNatural([])
    if (cueSession.current) {
      try {
        await call('POST', `/api/cue/sessions/${cueSession.current}/reset`)
      } catch {
        cueSession.current = null
      }
    }
  }, [])

  useEffect(
    () => () => {
      // leaving the Explorer: end the Natural Mode simulator session (best effort)
      if (cueSession.current) void fetch(`/api/cue/sessions/${cueSession.current}`, { method: 'DELETE' }).catch(() => undefined)
    },
    [],
  )

  const adopt = useCallback(
    (s: LoadedScript) => {
      setPreview(null)
      setScript(s)
      setTurnState(0)
      setPlaying(false)
      clearExploration()
      void resetNatural()
    },
    [clearExploration, resetNatural],
  )

  /** A script with unreadable lines is never loaded (a missing line would shift every later turn): preview it. */
  const receive = useCallback((s: LoadedScript) => (s.errors.length ? setPreview(s) : adopt(s)), [adopt])

  const loadScenario = useCallback(
    async (id: string) => {
      setError(null)
      try {
        receive(await call<LoadedScript>('GET', `/api/explore/library/${encodeURIComponent(id)}`))
      } catch (e) {
        setError(`시나리오를 불러오지 못했어요: ${(e as Error).message}`)
      }
    },
    [receive],
  )

  const loadScript = useCallback(
    async (name: string) => {
      setError(null)
      try {
        receive(await call<LoadedScript>('GET', `/api/explore/scripts/${encodeURIComponent(name)}`))
      } catch (e) {
        setError(`스크립트를 불러오지 못했어요: ${(e as Error).message}`)
      }
    },
    [receive],
  )

  /** Upload or paste: parse and show a preview; loading is a separate, explicit step (confirmPreview). */
  const parsePreview = useCallback(async (text: string, name: string, format: ScriptFormat | 'auto', source: 'upload' | 'paste') => {
    setError(null)
    setPreview(null)
    try {
      setPreview(await call<LoadedScript>('POST', '/api/explore/parse', { text, name: name || source, format, source }))
    } catch (e) {
      setError(`스크립트를 해석하지 못했어요: ${(e as Error).message}`)
    }
  }, [])

  const confirmPreview = useCallback(() => {
    if (preview && !preview.errors.length) adopt(preview)
  }, [preview, adopt])

  // ---- replay cursor ----

  const total = script?.turns.length ?? 0
  const setTurn = useCallback(
    (t: number) => {
      const next = Math.max(0, Math.min(total, t))
      if (next !== turn) clearExploration() // candidates belong to one turn; a newer selection invalidates them
      setTurnState(next)
    },
    [total, turn, clearExploration],
  )

  useEffect(() => {
    if (!playing || turn >= total) return
    const timer = window.setTimeout(() => {
      setTurn(turn + 1)
      if (turn + 1 >= total) setPlaying(false) // reached the last turn
    }, gapS * 1000)
    return () => window.clearTimeout(timer)
  }, [playing, turn, total, gapS, setTurn])

  const setAssisted = useCallback(
    (s: Speaker) => {
      setAssistedState(s)
      clearExploration()
      void resetNatural()
    },
    [clearExploration, resetNatural],
  )

  // ---- natural mode: feed the unchanged Cue Engine turn by turn up to the cursor ----

  useEffect(() => {
    if (mode !== 'natural' || !script) return
    const target = turn
    const run = async () => {
      if (!cueSession.current) {
        const s = await call<{ session_id: string }>('POST', '/api/cue/sessions', { config: { assisted_speaker: assisted, mode: 'auto' } })
        cueSession.current = s.session_id
      }
      // going back: reset and replay from turn 1, so the engine state at turn N comes from turns 1..N only
      if (naturalPlan(fed.current, target).reset) await resetNatural()
      while (fed.current < target) {
        const t = script.turns[fed.current]
        setBusy(`Natural Mode: ${t.index}/${target} 턴 판단 중`)
        const r = await call<{ decision: DecisionRecord | null; current_cue: { keyword: string; brief_text: string; category: string; decision_id: string } | null }>(
          'POST', `/api/cue/sessions/${cueSession.current}/utterances`, { speaker: t.speaker, text: t.text, wait: true },
        )
        fed.current += 1
        const cue = r.decision?.outcome === 'displayed' && r.current_cue ? { keyword: r.current_cue.keyword, brief_text: r.current_cue.brief_text, category: r.current_cue.category } : null
        setNatural((prev) => [...prev.filter((x) => x.turn !== t.index), { turn: t.index, decision: r.decision, cue }])
      }
      setBusy(null)
    }
    naturalChain.current = naturalChain.current.then(run).catch((e: Error) => {
      setBusy(null)
      setError(`Natural Mode 오류: ${e.message} (단서 엔진/LLM 상태 확인)`)
    })
  }, [mode, script, turn, assisted, resetNatural])

  // ---- exploration mode ----

  const generate = useCallback(async () => {
    if (!script || turn < 1) return
    const my = ++token.current
    setBusy('후보 사회적 제안 생성 중')
    setError(null)
    setSelected(null)
    setRepresent(null)
    try {
      const r = await call<SuggestResult>('POST', '/api/explore/suggestions', { script: script.id, turn, assisted_speaker: assisted })
      if (my === token.current) setSuggest(r)
    } catch (e) {
      if (my === token.current) setError(`후보 생성 실패: ${(e as Error).message}`)
    } finally {
      if (my === token.current) setBusy(null)
    }
  }, [script, turn, assisted])

  const select = useCallback(
    async (c: Candidate) => {
      if (!script) return
      const my = ++token.current
      setSelected(c)
      setRepresent(null)
      setAnnotations({})
      setBusy('선택한 제안을 여러 형식으로 표현하는 중')
      try {
        const r = await call<RepresentResult>('POST', '/api/explore/representations', { script: script.id, turn, assisted_speaker: assisted, suggestion: c })
        if (my === token.current) setRepresent({ ...r, received_at: performance.now() })
      } catch (e) {
        if (my === token.current) setError(`표현 생성 실패: ${(e as Error).message}`)
      } finally {
        if (my === token.current) setBusy(null)
      }
    },
    [script, turn, assisted],
  )

  const annotate = useCallback((key: FormatKey, update: FormatAnnotation) => {
    setAnnotations((a) => ({ ...a, [key]: update }))
  }, [])

  const saveExample = useCallback(
    (note: string) => {
      if (!script || !suggest || !selected) return
      setCollection((c) => [...c, buildRecord({ script, turn, assisted, suggest, suggestion: selected, represent, annotations, note })])
    },
    [script, turn, assisted, suggest, selected, represent, annotations],
  )

  const exportJson = useCallback((records: ExampleRecord[]) => {
    if (records.length) download(JSON.stringify(records, null, 2), exportFileName(records), 'application/json')
  }, [])

  /** Reset: back to before turn 1 (Natural Mode engine state is reset too). */
  const reset = useCallback(() => {
    setPlaying(false)
    clearExploration()
    setTurnState(0)
    void resetNatural()
  }, [clearExploration, resetNatural])

  /** Show a batch result in the main view: jump to its turn and reuse its candidates (no new LLM call). */
  const inspect = useCallback(
    (t: number, s: SuggestResult | null) => {
      setPlaying(false)
      clearExploration()
      setTurnState(Math.max(0, Math.min(total, t)))
      if (s) {
        setMode('explore')
        setSuggest(s)
      }
    },
    [clearExploration, total],
  )

  return {
    status, scripts, library, script, preview, turn, total, assisted, mode, playing, gapS, error, busy,
    suggest, selected, represent, annotations, collection, natural,
    loadScenario, loadScript, parsePreview, confirmPreview, discardPreview: () => setPreview(null), reset, inspect,
    setTurn, setAssisted, setMode, setPlaying, setGapS,
    generate, select, annotate, saveExample, exportJson,
    removeExample: (i: number) => setCollection((c) => c.filter((_, j) => j !== i)),
    dismissError: () => setError(null),
    showError: (msg: string) => setError(msg),
  }
}
