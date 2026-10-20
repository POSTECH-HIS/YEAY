// Representation Design Lab state for ONE selected suggestion. Locking = the server's decomposition id: every design /
// verification request names it, so regenerating representations (a new Fresh run id) never changes the suggestion or
// its semantic reference. Responses are applied only if they belong to the locked decomposition and the newest request
// (no stale overwrites). Generation-to-display latency is measured in the browser (request sent -> response -> layout).
// Researcher corrections and notes live only in this tab and leave it only through an explicit local export.

import { useCallback, useRef, useState } from 'react'
import { call } from '../explore/api'
import {
  acceptDesign, buildDesignExport, type Component, type Corrections, type DecomposeResult, type DesignResult, type DeviceId,
  type FamilyId, type PreservationStatus, type VerifyResult,
} from '../explore/design'
import { acceptDensity, type DensityResult } from '../explore/density'
import { download } from '../explore/exportRecord'
import type { Candidate, Speaker } from '../explore/types'

export interface DesignTarget {
  script: string
  turn: number
  assisted: Speaker
  suggestion: Candidate
}

const newRun = () => `regen-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`

export function useDesignLab() {
  const [target, setTarget] = useState<DesignTarget | null>(null)
  const [decomp, setDecomp] = useState<DecomposeResult | null>(null)
  const [design, setDesign] = useState<DesignResult | null>(null)
  const [history, setHistory] = useState<DesignResult[]>([]) // earlier designs of this session (contextual-update preview, export)
  const [verifications, setVerifications] = useState<VerifyResult[]>([])
  const [rules, setRules] = useState<Record<string, boolean>>({})
  const [device, setDevice] = useState<DeviceId>('phone_overlay')
  const [corrections, setCorrections] = useState<Corrections>({})
  const [notes, setNotes] = useState<Partial<Record<FamilyId | 'general', string>>>({})
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const token = useRef(0)
  const lockedId = useRef<string | null>(null)
  const runRef = useRef<string | null>(null)
  const [run, setRun] = useState<string | null>(null)
  const designRef = useRef<DesignResult | null>(null)
  const [previous, setPrevious] = useState<DesignResult | null>(null) // last design of the previously locked suggestion
  // Encoding-density matrix: generated on request only (never automatically, never during a live session); its own
  // token so it cannot overwrite or be overwritten by a design request.
  const [density, setDensity] = useState<DensityResult | null>(null)
  const [densityBusy, setDensityBusy] = useState(false)
  const densityToken = useRef(0)

  const body = (t: DesignTarget) => ({ script: t.script, turn: t.turn, assisted_speaker: t.assisted })

  const runDesign = useCallback(async (t: DesignTarget, did: string, opts: { rules: Record<string, boolean>; device: DeviceId; run: string | null }) => {
    const my = ++token.current
    setBusy('표현 계획·부호화 중')
    const requested = performance.now()
    try {
      const r = await call<DesignResult>('POST', '/api/explore/design/representations',
        { ...body(t), decomposition_id: did, rules: opts.rules, device: opts.device, ...(opts.run ? { run: opts.run } : {}) })
      if (!acceptDesign(r, lockedId.current, my, token.current)) return // a newer request or another suggestion won
      const stamped = { ...r, requested_at: requested, received_at: performance.now() }
      const prev = designRef.current
      if (prev && prev.trace_id !== stamped.trace_id) setHistory((h) => [...h.slice(-9), prev])
      designRef.current = stamped
      setDesign(stamped)
    } catch (e) {
      if (my === token.current) setError((e as Error).message)
    } finally {
      if (my === token.current) setBusy(null)
    }
  }, [])

  /** Lock a suggestion: decompose it once (cached per suggestion on the server), then plan + encode. */
  const lock = useCallback(async (t: DesignTarget) => {
    const my = ++token.current
    setTarget(t)
    if (designRef.current) setPrevious(designRef.current)
    setDecomp(null)
    setDesign(null)
    designRef.current = null
    setHistory([])
    setVerifications([])
    setCorrections({})
    densityToken.current++
    setDensity(null)
    setDensityBusy(false)
    lockedId.current = null
    runRef.current = null
    setRun(null)
    setError(null)
    setBusy('의미 분해 중')
    try {
      const d = await call<DecomposeResult>('POST', '/api/explore/design/decompose', { ...body(t), suggestion: t.suggestion })
      if (my !== token.current) return
      setDecomp({ ...d, received_at: performance.now() })
      setBusy(null)
      if (d.status !== 'ok') return
      lockedId.current = d.decomposition_id
      await runDesign(t, d.decomposition_id, { rules, device, run: null })
    } catch (e) {
      if (my === token.current) {
        setError((e as Error).message)
        setBusy(null)
      }
    }
  }, [runDesign, rules, device])

  /** Same locked suggestion and decomposition, new encoding (an isolated server cache namespace). */
  const regenerate = useCallback(() => {
    if (!target || !lockedId.current) return
    runRef.current = newRun()
    setRun(runRef.current)
    void runDesign(target, lockedId.current, { rules, device, run: runRef.current })
  }, [target, runDesign, rules, device])

  /** Rule toggles and device profile re-plan deterministically (the encoding is cached, no new model call). */
  const replan = useCallback((next: { rules?: Record<string, boolean>; device?: DeviceId }) => {
    const r = next.rules ?? rules
    const dv = next.device ?? device
    if (next.rules) setRules(r)
    if (next.device) setDevice(dv)
    if (target && lockedId.current) void runDesign(target, lockedId.current, { rules: r, device: dv, run: runRef.current })
  }, [target, runDesign, rules, device])

  const verify = useCallback(async (family: FamilyId) => {
    if (!target || !lockedId.current) return
    const did = lockedId.current
    setBusy(`모델 검토 중 (${family})`)
    try {
      const v = await call<VerifyResult>('POST', '/api/explore/design/verify',
        { ...body(target), decomposition_id: did, family, ...(runRef.current ? { run: runRef.current } : {}) })
      if (lockedId.current === did) setVerifications((vs) => [...vs.filter((x) => x.family !== family || x.run !== v.run), v])
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(null)
    }
  }, [target])

  /** Density × modality × granularity of the locked decomposition (one model call for the medium/high texts). */
  const densify = useCallback(async (limits?: Record<string, number>) => {
    if (!target || !lockedId.current) return
    const did = lockedId.current
    const my = ++densityToken.current
    setDensityBusy(true)
    const requested = performance.now()
    try {
      const r = await call<DensityResult>('POST', '/api/explore/design/density',
        { ...body(target), decomposition_id: did, ...(limits ? { limits } : {}), ...(runRef.current ? { run: runRef.current } : {}) })
      if (!acceptDensity(r, lockedId.current, my, densityToken.current)) return // another suggestion or a newer request won
      setDensity({ ...r, requested_at: requested, received_at: performance.now() })
    } catch (e) {
      if (my === densityToken.current) setError((e as Error).message)
    } finally {
      if (my === densityToken.current) setDensityBusy(false)
    }
  }, [target])

  const correct = useCallback((family: FamilyId, component: Component, status: PreservationStatus | null) => {
    setCorrections((c) => {
      const f = { ...(c[family] ?? {}) }
      if (status === null) delete f[component]
      else f[component] = status
      return { ...c, [family]: f }
    })
  }, [])

  const exportJson = useCallback((rendering: { family: FamilyId; device: DeviceId; area_px: number | null; area_pct: number | null }[]) => {
    if (!target || !decomp) return
    const e = buildDesignExport({ script_id: target.script, turn: target.turn, assisted_speaker: target.assisted, decomposition: decomp,
                                  designs: [...history, ...(design ? [design] : [])], verifications, corrections, notes, rendering,
                                  ...(density ? { density } : {}) })
    download(JSON.stringify(e, null, 2), `topicflow-design-t${target.turn}-${decomp.decomposition_id.slice(0, 8)}.json`, 'application/json')
  }, [target, decomp, history, design, verifications, corrections, notes, density])

  const clear = useCallback(() => {
    token.current++
    lockedId.current = null
    setTarget(null)
    setDecomp(null)
    setDesign(null)
    designRef.current = null
    setVerifications([])
    densityToken.current++
    setDensity(null)
    setBusy(null)
  }, [])

  return {
    target, decomp, design, history, previous, verifications, rules, device, corrections, notes, busy, error, run, density, densityBusy,
    lock, regenerate, replan, verify, densify, correct, setNotes, exportJson, clear, dismissError: () => setError(null),
  }
}

export type DesignLab = ReturnType<typeof useDesignLab>
