// Interest Universe: the operator's map of one profile. Fixed categories are the coloured regions; inside a region,
// related interests sit close together; every small dot is one day on which a stored evidence record was watched or
// played (a real observation, never generated). Geometry comes precomputed from the server (cached per revision);
// this component owns the data, view state and input; painting is usermodel/universePaint.ts (one canvas, no React
// work during pan / zoom), geometry usermodel/universe.ts; DOM for the controls. Hidden and rejected interests are not
// part of the universe.

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { api, errorMessage, type Category, type Universe, type UniverseNode, type UserInterest } from '../../api/client'
import {
  CATEGORY_VAR, MAX_K, bounds, centreOn, clampK, easeInOut, fit, lerpTransform, nodeAt, recordAt, rollupLinks, toWorld,
  zoomAt, type PlacedLabel, type Transform,
} from '../../usermodel/universe'
import { paintMinimap, paintUniverse, type Scene, type View } from '../../usermodel/universePaint'
import { territoryLayout } from '../../usermodel/territory'
import { bi, koOf, parts, plain } from '../../i18n.ts'
import { B, Tx } from '../Tx'
import { CATEGORY_LABEL, CATEGORY_ORDER, EVIDENCE_KIND_LABEL, STATE_LABEL, interestState } from '../../usermodel/view'

type Props = {
  interests: UserInterest[]
  revision: number
  min: number
  selected: string | null
  onSelect: (id: string | null) => void
  onNeighbours?: (n: Record<string, string[]>) => void
  focus?: string | null // e.g. the interest a recommendation used: centred once when it arrives
  highlight?: string[] // interests used by live recommendations
}

const MINI_W = 196
const MINI_H = 132

interface Hover { kind: 'node'; id: string; sx: number; sy: number; maxX: number }
interface HoverRecord { kind: 'record'; evidence: string; interest: string; label: string; days: number; plays: number; sx: number; sy: number; maxX: number }

export function InterestUniverse({ interests, revision, min, selected, onSelect, onNeighbours, focus = null, highlight = [] }: Props) {
  const [data, setData] = useState<{ rev: number; u: Universe; ms: number } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [hidden, setHidden] = useState<Set<Category>>(new Set())
  const [query, setQuery] = useState('')
  const [hover, setHover] = useState<Hover | HoverRecord | null>(null)
  const wrap = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const mini = useRef<HTMLCanvasElement>(null)
  const t = useRef<Transform>({ k: 1, x: 0, y: 0 })
  const fitT = useRef<Transform>({ k: 1, x: 0, y: 0 })
  const size = useRef({ w: 800, h: 560 })
  const anim = useRef<number | null>(null)
  const frame = useRef<number | null>(null)
  const alpha = useRef<Record<string, number>>({}) // per category, animated toward 0 / 1 when filtering
  const labelsRef = useRef<PlacedLabel[]>([])
  const hoverRef = useRef<string | null>(null)

  // ---- data ----
  useEffect(() => {
    let alive = true
    const t0 = performance.now()
    api.universe().then(
      (u) => { if (alive) { setData({ rev: revision, u, ms: performance.now() - t0 }); setError(null) } },
      (err) => alive && setError(errorMessage(err)),
    )
    return () => { alive = false }
  }, [revision])
  // the territory map is derived here from the server's layout (usermodel/territory.ts)
  const terr = useMemo(() => (data ? territoryLayout(data.u, interests) : null), [data, interests])
  const u = terr?.u ?? null
  const recordKinds = useMemo(() => {
    const k: Record<string, Partial<Record<string, number>>> = {}
    for (const r of u?.records ?? []) { const m = (k[r.interest_id] ??= {}); m[r.kind] = (m[r.kind] ?? 0) + 1 }
    return k
  }, [u])
  useEffect(() => { if (data && onNeighbours) onNeighbours(data.u.neighbours) }, [data, onNeighbours])

  const byId = useMemo(() => new Map(interests.map((i) => [i.interest_id, i])), [interests])
  const nodes = useMemo(() => (u ? u.nodes.filter((n) => byId.has(n.interest_id)) : []), [u, byId])
  const nodeById = useMemo(() => new Map(nodes.map((n) => [n.interest_id, n])), [nodes])
  const counts = useMemo(() => {
    const c: Partial<Record<Category, number>> = {}
    for (const n of nodes) c[n.category] = (c[n.category] ?? 0) + 1
    return c
  }, [nodes])
  // roll-up -> members (by name / alias), the only links drawn
  const links = useMemo(() => rollupLinks(nodes.map((n) => byId.get(n.interest_id)!)), [nodes, byId])
  const world = useMemo(() => bounds([
    ...nodes, ...(u?.records ?? []).map((r) => ({ x: r.x, y: r.y, r: (r.spread ?? 2.4 * Math.sqrt(r.dots.length)) + 6 })),
    ...Object.values(u?.regions ?? {}).flatMap((rings) => (rings ?? []).flatMap((ring) => ring.map(([x, y]) => ({ x, y })))),
  ], 6), [nodes, u])
  const priority = useCallback((n: UniverseNode) => {
    const i = byId.get(n.interest_id)!
    return (i.support_days ?? i.evidence_count) + (i.includes?.length ? 1000 : 0) + (i.validation === 'confirmed' ? 50 : 0)
  }, [byId])

  // ---- drawing (usermodel/universePaint.ts) ----
  const colors = useRef<Record<string, string>>({})
  const readColors = useCallback(() => {
    const cs = getComputedStyle(document.documentElement)
    const c: Record<string, string> = {}
    for (const cat of CATEGORY_ORDER) c[cat] = cs.getPropertyValue(CATEGORY_VAR[cat]).trim() || '#888'
    for (const v of ['--surface', '--text', '--muted', '--border', '--bg']) c[v] = cs.getPropertyValue(v).trim()
    c.font = getComputedStyle(document.body).fontFamily || 'sans-serif'
    colors.current = c
  }, [])
  const scene = useMemo<Scene | null>(() => (u ? { u, nodes, nodeById, byId, links, counts, min, priority, territory: terr?.meta } : null),
    [u, nodes, nodeById, byId, links, counts, min, priority, terr])
  const miniT = useRef<Transform>({ k: 1, x: 0, y: 0 })

  const draw = useCallback(() => {
    frame.current = null
    const ctx = canvas.current?.getContext('2d')
    if (!ctx || !scene) return
    const dpr = window.devicePixelRatio || 1
    const view: View = { t: t.current, fitK: fitT.current.k, ...size.current, selected, hovered: hoverRef.current, highlight,
      alpha: alpha.current, colors: colors.current }
    labelsRef.current = paintUniverse(ctx, dpr, scene, view)
    const mctx = mini.current?.getContext('2d')
    if (mctx) miniT.current = paintMinimap(mctx, dpr, MINI_W, MINI_H, world, scene, view)
  }, [scene, world, selected, highlight])

  const drawRef = useRef(draw)
  useLayoutEffect(() => { drawRef.current = draw }) // animations and input always draw with the latest selection / data
  const schedule = useCallback(() => {
    if (frame.current === null) frame.current = requestAnimationFrame(() => drawRef.current())
  }, [])

  // ---- view changes ----
  /** Animate to a transform, or to "world point (wx, wy) centred at zoom k" (resolved every frame against the current
   *  canvas size, so a detail panel opening during the move does not leave the target off-centre). */
  const animateTo = useCallback((target: Transform | { wx: number; wy: number; k: number }, ms = 480) => {
    if (anim.current !== null) cancelAnimationFrame(anim.current)
    const from = { ...t.current }
    const resolve = (): Transform => ('wx' in target ? centreOn(target.wx, target.wy, target.k, size.current.w, size.current.h) : target)
    const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    if (reduce) { t.current = resolve(); schedule(); return }
    const start = performance.now()
    const step = (now: number) => {
      const p = Math.min(1, (now - start) / ms)
      t.current = lerpTransform(from, resolve(), easeInOut(p))
      drawRef.current()
      anim.current = p < 1 ? requestAnimationFrame(step) : null
    }
    anim.current = requestAnimationFrame(step)
  }, [schedule])

  const fitView = useCallback((animate = true) => {
    const target = fit(world, size.current.w, size.current.h, size.current.w < 700 ? 10 : 70)
    fitT.current = target
    if (animate) animateTo(target)
    else { t.current = target; schedule() }
  }, [world, animateTo, schedule])

  const goTo = useCallback((id: string, zoom = 2.2) => {
    const n = nodeById.get(id)
    if (!n) return
    const k = Math.max(t.current.k, fitT.current.k * zoom)
    animateTo({ wx: n.x, wy: n.y, k: Math.min(k, MAX_K) })
  }, [nodeById, animateTo])

  // size + first fit
  const fitted = useRef<number | null>(null)
  useEffect(() => {
    const el = wrap.current, cv = canvas.current
    if (!el || !cv) return
    readColors()
    const ro = new ResizeObserver(() => {
      const r = el.getBoundingClientRect()
      const dpr = window.devicePixelRatio || 1
      const old = size.current
      size.current = { w: Math.max(200, r.width), h: Math.max(240, r.height) }
      // keep the world point at the centre where it was (the detail panel opening / closing resizes the stage)
      t.current = { ...t.current, x: t.current.x + (size.current.w - old.w) / 2, y: t.current.y + (size.current.h - old.h) / 2 }
      cv.width = Math.round(size.current.w * dpr); cv.height = Math.round(size.current.h * dpr)
      cv.style.width = `${size.current.w}px`; cv.style.height = `${size.current.h}px`
      const m = mini.current
      if (m) { m.width = MINI_W * dpr; m.height = MINI_H * dpr }
      const target = fit(world, size.current.w, size.current.h, size.current.w < 700 ? 10 : 70)
      fitT.current = target
      if (fitted.current !== data?.rev) { t.current = target; fitted.current = data?.rev ?? null }
      schedule()
    })
    ro.observe(el)
    const mq = window.matchMedia?.('(prefers-color-scheme: dark)')
    const onScheme = () => { readColors(); schedule() }
    mq?.addEventListener?.('change', onScheme)
    return () => { ro.disconnect(); mq?.removeEventListener?.('change', onScheme) }
  }, [world, data?.rev, readColors, schedule])

  useEffect(() => { schedule() }, [schedule, draw])

  // focus from outside (a recommendation's interest): centre once
  const focused = useRef<string | null>(null)
  useEffect(() => {
    if (focus && u && focused.current !== focus && nodeById.has(focus)) { focused.current = focus; onSelect(focus); goTo(focus) }
  }, [focus, u, nodeById, goTo, onSelect])

  // category filter: fade regions / dots / nodes in and out
  useEffect(() => {
    let raf = 0
    const tick = () => {
      let moving = false
      for (const cat of CATEGORY_ORDER) {
        const target = hidden.has(cat) ? 0 : 1
        const cur = alpha.current[cat] ?? 1
        const next = cur + (target - cur) * 0.22
        alpha.current[cat] = Math.abs(target - next) < 0.01 ? target : next
        if (alpha.current[cat] !== target) moving = true
      }
      drawRef.current()
      if (moving) raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [hidden])

  // ---- input: wheel / trackpad zoom, drag pan, pinch, click, hover ----
  useEffect(() => {
    const cv = canvas.current
    if (!cv) return
    const pointers = new Map<number, { x: number; y: number }>()
    let down: { x: number; y: number; moved: boolean } | null = null
    let pinch: { d: number; k: number } | null = null
    const local = (e: { clientX: number; clientY: number }) => {
      const r = cv.getBoundingClientRect()
      return { x: e.clientX - r.left, y: e.clientY - r.top }
    }
    const stop = () => { if (anim.current !== null) { cancelAnimationFrame(anim.current); anim.current = null } }
    const shown = () => nodes.filter((n) => (alpha.current[n.category] ?? 1) > 0.5) // nodes of categories not filtered out
    const onWheel = (e: WheelEvent) => {
      e.preventDefault()
      stop()
      const p = local(e)
      if (e.ctrlKey || Math.abs(e.deltaY) >= Math.abs(e.deltaX)) {
        const factor = Math.exp(-e.deltaY * (e.ctrlKey ? 0.012 : 0.0018))
        t.current = zoomAt(t.current, factor, p.x, p.y)
      } else {
        t.current = { ...t.current, x: t.current.x - e.deltaX, y: t.current.y - e.deltaY }
      }
      schedule()
    }
    const onDown = (e: PointerEvent) => {
      cv.setPointerCapture(e.pointerId)
      stop()
      const p = local(e)
      pointers.set(e.pointerId, p)
      if (pointers.size === 1) down = { ...p, moved: false }
      if (pointers.size === 2) {
        const [a, b] = [...pointers.values()]
        pinch = { d: Math.hypot(a.x - b.x, a.y - b.y), k: t.current.k }
      }
    }
    const onMove = (e: PointerEvent) => {
      const p = local(e)
      const prev = pointers.get(e.pointerId)
      if (prev) {
        pointers.set(e.pointerId, p)
        if (pointers.size === 2 && pinch) {
          const [a, b] = [...pointers.values()]
          const d = Math.hypot(a.x - b.x, a.y - b.y)
          const k = clampK(pinch.k * d / Math.max(pinch.d, 1))
          t.current = zoomAt(t.current, k / t.current.k, (a.x + b.x) / 2, (a.y + b.y) / 2)
          if (down) down.moved = true
        } else if (down) {
          if (Math.hypot(p.x - down.x, p.y - down.y) > 4) down.moved = true
          if (down.moved) t.current = { ...t.current, x: t.current.x + p.x - prev.x, y: t.current.y + p.y - prev.y }
        }
        schedule()
        return
      }
      // hover (mouse only)
      const [wx, wy] = toWorld(t.current, p.x, p.y)
      const n = nodeAt(shown(), t.current.k, wx, wy, 4)
      const id = n?.interest_id ?? null
      if (id !== hoverRef.current) { hoverRef.current = id; schedule() }
      if (n) { setHover({ kind: 'node', id: n.interest_id, sx: p.x, sy: p.y, maxX: size.current.w - 230 }); cv.style.cursor = 'pointer'; return }
      // a record's dot cloud: kind and number of days only (titles stay in the detail panel)
      const rec = recordAt((u?.records ?? []).filter((r) => (alpha.current[nodeById.get(r.interest_id)?.category ?? ''] ?? 1) > 0.5), t.current.k, wx, wy)
      if (rec) {
        setHover({ kind: 'record', evidence: rec.evidence_id, interest: rec.interest_id, label: EVIDENCE_KIND_LABEL[rec.kind as keyof typeof EVIDENCE_KIND_LABEL] ?? bi('기록', 'Record'), days: rec.days, plays: rec.plays ?? rec.days, sx: p.x, sy: p.y, maxX: size.current.w - 230 })
        cv.style.cursor = 'pointer'
        return
      }
      setHover(null)
      cv.style.cursor = 'grab'
    }
    const onUp = (e: PointerEvent) => {
      pointers.delete(e.pointerId)
      if (pointers.size < 2) pinch = null
      if (pointers.size === 0 && down) {
        if (!down.moved) {
          const p = local(e)
          const [wx, wy] = toWorld(t.current, p.x, p.y)
          const n = nodeAt(shown(), t.current.k, wx, wy, e.pointerType === 'touch' ? 14 : 4)
          const label = labelsRef.current.find((l) => p.x >= l.box.x && p.x <= l.box.x + l.box.w && p.y >= l.box.y && p.y <= l.box.y + l.box.h)
          const rec = !n && !label ? recordAt(u?.records ?? [], t.current.k, wx, wy) : null
          const id = n?.interest_id ?? label?.id ?? rec?.interest_id ?? null
          onSelect(id && id === selected ? null : id)
        }
        down = null
      }
    }
    const onLeave = () => { hoverRef.current = null; setHover(null); schedule() }
    const onDbl = (e: MouseEvent) => { const p = local(e); animateTo(zoomAt(t.current, 2, p.x, p.y), 320) }
    cv.addEventListener('wheel', onWheel, { passive: false })
    cv.addEventListener('pointerdown', onDown)
    cv.addEventListener('pointermove', onMove)
    cv.addEventListener('pointerup', onUp)
    cv.addEventListener('pointercancel', onUp)
    cv.addEventListener('pointerleave', onLeave)
    cv.addEventListener('dblclick', onDbl)
    return () => {
      cv.removeEventListener('wheel', onWheel)
      cv.removeEventListener('pointerdown', onDown)
      cv.removeEventListener('pointermove', onMove)
      cv.removeEventListener('pointerup', onUp)
      cv.removeEventListener('pointercancel', onUp)
      cv.removeEventListener('pointerleave', onLeave)
      cv.removeEventListener('dblclick', onDbl)
    }
  }, [nodes, nodeById, u, selected, onSelect, schedule, animateTo])

  const onKey = (e: React.KeyboardEvent) => {
    const { w, h } = size.current
    const pan = 60
    const map: Record<string, () => Transform> = {
      '+': () => zoomAt(t.current, 1.4, w / 2, h / 2), '=': () => zoomAt(t.current, 1.4, w / 2, h / 2),
      '-': () => zoomAt(t.current, 1 / 1.4, w / 2, h / 2), ArrowLeft: () => ({ ...t.current, x: t.current.x + pan }),
      ArrowRight: () => ({ ...t.current, x: t.current.x - pan }), ArrowUp: () => ({ ...t.current, y: t.current.y + pan }),
      ArrowDown: () => ({ ...t.current, y: t.current.y - pan }),
    }
    if (e.key === '0') { e.preventDefault(); fitView(); return }
    if (e.key === 'Escape') { onSelect(null); return }
    const f = map[e.key]
    if (f) { e.preventDefault(); animateTo(f(), 220) }
  }

  // minimap navigation
  useEffect(() => {
    const cv = mini.current
    if (!cv) return
    let dragging = false
    const move = (e: PointerEvent) => {
      const r = cv.getBoundingClientRect()
      const mt = miniT.current
      const wx = (e.clientX - r.left - mt.x) / mt.k, wy = (e.clientY - r.top - mt.y) / mt.k
      t.current = centreOn(wx, wy, t.current.k, size.current.w, size.current.h)
      schedule()
    }
    const down = (e: PointerEvent) => { dragging = true; cv.setPointerCapture(e.pointerId); move(e) }
    const mv = (e: PointerEvent) => { if (dragging) move(e) }
    const up = () => { dragging = false }
    cv.addEventListener('pointerdown', down); cv.addEventListener('pointermove', mv); cv.addEventListener('pointerup', up)
    return () => { cv.removeEventListener('pointerdown', down); cv.removeEventListener('pointermove', mv); cv.removeEventListener('pointerup', up) }
  }, [schedule])

  // ---- search ----
  const matches = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return []
    return nodes.map((n) => byId.get(n.interest_id)!)
      .filter((i) => [i.canonical_name, ...(i.aliases ?? [])].some((s) => s.toLowerCase().includes(q)))
      .slice(0, 7)
  }, [query, nodes, byId])
  const pick = (id: string) => { setQuery(''); setHidden((h) => { const c = nodeById.get(id)?.category; if (c && h.has(c)) { const n = new Set(h); n.delete(c); return n } return h }); onSelect(id); goTo(id) }

  const filtered = useRef(false)
  useEffect(() => {
    if (!u) return
    if (!filtered.current && hidden.size === 0) return
    filtered.current = true
    const keep = (c: Category) => !hidden.has(c)
    const pts = [
      ...nodes.filter((n) => keep(n.category)),
      ...Object.entries(u.regions).filter(([c]) => keep(c as Category)).flatMap(([, rings]) => (rings ?? []).flatMap((r) => r.map(([x, y]) => ({ x, y })))),
    ]
    if (pts.length) animateTo(fit(bounds(pts, 22), size.current.w, size.current.h, 28), 520)
  }, [hidden]) // eslint-disable-line react-hooks/exhaustive-deps

  const toggle = (cat: Category) => setHidden((h) => { const n = new Set(h); if (n.has(cat)) n.delete(cat); else n.add(cat); return n })
  const solo = (cat: Category) => setHidden(() => new Set(CATEGORY_ORDER.filter((c) => c !== cat && counts[c])))

  const hoverInterest = hover?.kind === 'node' ? byId.get(hover.id) : hover?.kind === 'record' ? byId.get(hover.interest) : undefined

  if (error) return <div className="pf-alert" role="alert"><span><Tx>{bi('관심사 지도를 불러오지 못했어요', "Couldn't load the interest map")}</Tx> <Tx>{error}</Tx></span></div>
  return (
    <figure className="uv" aria-label={plain(bi('관심사 우주: 다섯 분류 지역 안에 관심사와 그 근거 기록', 'Interest Universe: interests and their evidence inside the five category regions'))}>
      <div className="uv__stage" ref={wrap}>
        <canvas ref={canvas} className="uv__canvas" tabIndex={0} onKeyDown={onKey} role="img"
          aria-label={plain(bi(`관심사 ${nodes.length}개, 근거 기록 ${u?.records.length ?? 0}개. 확대: +, 축소: -, 전체 보기: 0, 이동: 화살표`,
            `${nodes.length} interests, ${u?.records.length ?? 0} evidence records. Zoom in: +, out: -, fit: 0, move: arrow keys`))} />
        <div className="uv__count" aria-hidden="true">
          <Tx>{bi(`관심사 ${nodes.length}개 · 기록 ${(u?.records.length ?? 0).toLocaleString()}개 · 재생 ${(u?.records.reduce((a, r) => a + r.dots.length, 0) ?? 0).toLocaleString()}회`,
            `${nodes.length} interests · ${(u?.records.length ?? 0).toLocaleString()} records · ${(u?.records.reduce((a, r) => a + r.dots.length, 0) ?? 0).toLocaleString()} plays`)}</Tx>
        </div>
        {!u && <div className="skeleton uv__loading" aria-busy="true" />}
        <div className="uv__search">
          <input type="search" value={query} placeholder={plain(bi('관심사 찾기', 'Find an interest'))} aria-label={plain(bi('관심사 찾기', 'Find an interest'))} onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && matches[0]) pick(matches[0].interest_id); if (e.key === 'Escape') setQuery('') }} />
          {matches.length > 0 && (
            <ul className="uv__results" role="listbox">
              {matches.map((i) => (
                <li key={i.interest_id}><button type="button" onClick={() => pick(i.interest_id)}>
                  <i className={`uv__dot uv__dot--${i.categories[0]}`} />{i.canonical_name}<span><Tx inline>{CATEGORY_LABEL[i.categories[0]]}</Tx></span>
                </button></li>
              ))}
            </ul>
          )}
        </div>
        <div className="uv__zoom" role="group" aria-label={plain(bi('확대·축소', 'Zoom'))}>
          <button type="button" onClick={() => animateTo(zoomAt(t.current, 1 / 1.5, size.current.w / 2, size.current.h / 2), 260)} aria-label={plain(bi('축소', 'Zoom out'))}>−</button>
          <button type="button" onClick={() => animateTo(zoomAt(t.current, 1.5, size.current.w / 2, size.current.h / 2), 260)} aria-label={plain(bi('확대', 'Zoom in'))}>+</button>
          <button type="button" className="uv__fit" onClick={() => fitView()} title={plain(bi('전체 보기 (0)', 'Fit to view (0)'))}><B ko="전체 보기" en="Fit" /></button>
        </div>
        <canvas ref={mini} className="uv__mini" width={MINI_W} height={MINI_H} style={{ width: MINI_W, height: MINI_H }}
          aria-label={plain(bi('전체 지도: 누르거나 끌어서 이동', 'Overview map: click or drag to move'))} />
        {hover && hoverInterest && (
          <div className="uv__tip" style={{ left: Math.min(hover.sx + 14, hover.maxX), top: Math.max(8, hover.sy - 12) }} role="tooltip">
            {hover.kind === 'node' ? (
              <>
                <strong>{hoverInterest.canonical_name}</strong>
                <span><Tx inline>{CATEGORY_LABEL[hoverInterest.categories[0]]}</Tx>{hoverInterest.sub_category ? ` · ${hoverInterest.sub_category}` : ''}</span>
                <span><Tx inline>{STATE_LABEL[interestState(hoverInterest)]}</Tx></span>
                <span className="uv__tip-num"><Tx inline>{bi(`${hoverInterest.support_days ?? '–'}일 동안 봄`, `watched on ${hoverInterest.support_days ?? '–'} days`)}</Tx></span>
                {(() => {
                  const e = Object.entries(recordKinds[hoverInterest.interest_id] ?? {}).filter(([, n]) => n)
                  if (!e.length) return null
                  const ko = e.map(([k, n]) => `${koOf(EVIDENCE_KIND_LABEL[k as keyof typeof EVIDENCE_KIND_LABEL] ?? k)} ${n}`).join(' · ')
                  const en = e.map(([k, n]) => `${parts(EVIDENCE_KIND_LABEL[k as keyof typeof EVIDENCE_KIND_LABEL] ?? k).en || k} ${n}`).join(' · ')
                  return <span><Tx>{bi(`근거 기록: ${ko}`, `Evidence records: ${en}`)}</Tx></span>
                })()}
              </>
            ) : (
              <>
                <strong><Tx inline>{hover.label}</Tx></strong>
                <span className="uv__tip-num"><Tx inline>{bi(`${hover.plays}회 · ${hover.days}일`, `${hover.plays} plays · ${hover.days} days`)}</Tx></span>
                <span><Tx>{bi(`‘${hoverInterest.canonical_name}’의 근거 기록 1개 (점 하나 = 한 번 본·들은 기록)`, `One evidence record of ‘${hoverInterest.canonical_name}’ (one dot = one play)`)}</Tx></span>
              </>
            )}
          </div>
        )}
      </div>
      <div className="uv__filters" role="group" aria-label={plain(bi('분류 보기', 'Show categories'))}>
        {CATEGORY_ORDER.filter((c) => counts[c]).map((c) => (
          <button key={c} type="button" className={`uv__chip ${hidden.has(c) ? 'is-off' : ''}`} aria-pressed={!hidden.has(c)}
            onClick={() => toggle(c)} onDoubleClick={() => solo(c)} title={plain(bi('누르면 숨김/보임, 두 번 누르면 이 분류만', 'Click to hide/show, double-click to show only this one'))}>
            <i className={`uv__dot uv__dot--${c}`} /><Tx>{CATEGORY_LABEL[c]}</Tx><b>{counts[c]}</b>
          </button>
        ))}
        {hidden.size > 0 && <button type="button" className="uv__chip uv__chip--all" onClick={() => setHidden(new Set())}><B ko="모두 보기" en="Show all" /></button>}
      </div>
      <figcaption className="uv__legend">
        <span className="uv__key"><i className="uv__lg uv__lg--terr" /><Tx>{bi('색 영역 = 분류 (관심사가 많을수록 넓음)', 'Coloured territory = category (wider with more interests)')}</Tx></span>
        <span className="uv__key"><i className="uv__lg uv__lg--dot" /><Tx>{bi('작은 점 하나 = 그 관심사의 근거 기록을 한 번 본·들은 것', 'One small dot = one play of the interest’s evidence records')}</Tx></span>
        <span className="uv__key"><i className="uv__lg uv__lg--node" /><Tx>{bi('동그라미 = 관심사 (크기 = 본 날 수, 채워짐 = 맞아요, 흐림 = 근거 적음)', 'Circle = interest (size = days watched, filled = confirmed, faint = thin evidence)')}</Tx></span>
        <span className="uv__key"><i className="uv__lg uv__lg--label" /><Tx>{bi('이름이 클수록 근거가 많음 · 가까이 있을수록 비슷한 관심사', 'Bigger name = more evidence · nearby = similar interests')}</Tx></span>
        <span className="uv__key"><i className="uv__lg uv__lg--live" /><Tx>{bi('주황 테두리 = 지금 추천에 쓰이는 중', 'Orange ring = used by a live suggestion')}</Tx></span>
        <span className="uv__meta"><Tx inline>{bi(`버전 v${u?.revision ?? revision}${u ? ` · ${u.from_cache ? '저장된 배치' : `새로 배치 ${Math.round(u.compute_ms)}ms`}` : ''}`,
          `Version v${u?.revision ?? revision}${u ? ` · ${u.from_cache ? 'stored layout' : `new layout ${Math.round(u.compute_ms)} ms`}` : ''}`)}</Tx></span>
      </figcaption>
    </figure>
  )
}
