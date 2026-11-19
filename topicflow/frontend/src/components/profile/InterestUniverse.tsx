// Interest Universe: the operator's map of one profile. Fixed categories are the coloured regions; inside a region,
// related interests sit close together; every small dot is one day on which a stored evidence record was watched or
// played (a real observation, never generated). Geometry comes precomputed from the server (cached per revision);
// this component only draws it: one canvas for regions, dots, links, nodes and labels (no React work during pan /
// zoom), DOM for the controls. Hidden and rejected interests are not part of the universe.

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { api, errorMessage, type Category, type Universe, type UniverseNode, type UserInterest } from '../../api/client'
import {
  CATEGORY_VAR, MAX_K, bounds, centreOn, clampK, easeInOut, fit, hit, labelBudget, lerpTransform, placeLabels,
  regionTitleAt, toWorld, withAlpha, zoomAt, type Box, type PlacedLabel, type Transform,
} from '../../usermodel/universe'
import { CATEGORY_LABEL, CATEGORY_ORDER, EVIDENCE_KIND_LABEL, STATE_LABEL, interestState, usableNow } from '../../usermodel/view'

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

/** Node radius on screen: grows slower than the zoom, so dots and labels keep the room around it. */
function nodeR(r: number, k: number): number {
  return Math.max(3.5, Math.min(24, r * Math.pow(k, 0.6) * 0.62))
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
  const u = data?.u ?? null
  useEffect(() => { if (u && onNeighbours) onNeighbours(u.neighbours) }, [u, onNeighbours])

  const byId = useMemo(() => new Map(interests.map((i) => [i.interest_id, i])), [interests])
  const nodes = useMemo(() => (u ? u.nodes.filter((n) => byId.has(n.interest_id)) : []), [u, byId])
  const nodeById = useMemo(() => new Map(nodes.map((n) => [n.interest_id, n])), [nodes])
  const counts = useMemo(() => {
    const c: Partial<Record<Category, number>> = {}
    for (const n of nodes) c[n.category] = (c[n.category] ?? 0) + 1
    return c
  }, [nodes])
  // roll-up -> members (by name / alias), the only links drawn
  const links = useMemo(() => {
    const key = (s: string) => s.toLowerCase().replace(/[\s\-·_]+/g, '')
    const byName = new Map<string, string>()
    for (const n of nodes) {
      const i = byId.get(n.interest_id)!
      for (const name of [i.canonical_name, ...(i.aliases ?? [])]) if (!byName.has(key(name))) byName.set(key(name), n.interest_id)
    }
    const out: [string, string][] = []
    for (const n of nodes) for (const m of byId.get(n.interest_id)!.includes ?? []) {
      const to = byName.get(key(m))
      if (to && to !== n.interest_id) out.push([n.interest_id, to])
    }
    return out
  }, [nodes, byId])
  const world = useMemo(() => bounds([
    ...nodes, ...(u?.records ?? []).map((r) => ({ x: r.x, y: r.y, r: (r.spread ?? 2.4 * Math.sqrt(r.dots.length)) + 6 })),
    ...Object.values(u?.regions ?? {}).flatMap((rings) => (rings ?? []).flatMap((ring) => ring.map(([x, y]) => ({ x, y })))),
  ], 22), [nodes, u])
  const priority = useCallback((n: UniverseNode) => {
    const i = byId.get(n.interest_id)!
    return (i.support_days ?? i.evidence_count) + (i.includes?.length ? 1000 : 0) + (i.validation === 'confirmed' ? 50 : 0)
  }, [byId])

  // ---- drawing ----
  const colors = useRef<Record<string, string>>({})
  const readColors = useCallback(() => {
    const cs = getComputedStyle(document.documentElement)
    const c: Record<string, string> = {}
    for (const cat of CATEGORY_ORDER) c[cat] = cs.getPropertyValue(CATEGORY_VAR[cat]).trim() || '#888'
    for (const v of ['--surface', '--text', '--muted', '--border', '--bg']) c[v] = cs.getPropertyValue(v).trim()
    c.font = getComputedStyle(document.body).fontFamily || 'sans-serif'
    colors.current = c
  }, [])

  // ---- minimap ----
  const miniT = useRef<Transform>({ k: 1, x: 0, y: 0 })
  const drawMini = useCallback(() => {
    const cv = mini.current
    if (!cv || !u) return
    const ctx = cv.getContext('2d')
    if (!ctx) return
    const dpr = window.devicePixelRatio || 1
    const col = colors.current
    const mt = fit(world, MINI_W, MINI_H, 8)
    miniT.current = mt
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, MINI_W, MINI_H)
    ctx.fillStyle = col['--surface'] || '#fff'
    ctx.fillRect(0, 0, MINI_W, MINI_H)
    ctx.save(); ctx.translate(mt.x, mt.y); ctx.scale(mt.k, mt.k)
    for (const cat of CATEGORY_ORDER) {
      const rings = u.regions[cat]
      if (!rings) continue
      ctx.globalAlpha = alpha.current[cat] ?? 1
      ctx.beginPath()
      for (const ring of rings) { ring.forEach(([x, y], n) => (n ? ctx.lineTo(x, y) : ctx.moveTo(x, y))); ctx.closePath() }
      ctx.fillStyle = withAlpha(col[cat], 0.22); ctx.fill()
    }
    for (const n of nodes) {
      ctx.globalAlpha = alpha.current[n.category] ?? 1
      ctx.beginPath(); ctx.arc(n.x, n.y, Math.max(n.r * 0.7, 2.2 / mt.k), 0, Math.PI * 2)
      ctx.fillStyle = col[n.category]; ctx.fill()
    }
    ctx.restore()
    ctx.globalAlpha = 1
    const tr = t.current
    const [wx0, wy0] = toWorld(tr, 0, 0)
    const [wx1, wy1] = toWorld(tr, size.current.w, size.current.h)
    const x = wx0 * mt.k + mt.x, y = wy0 * mt.k + mt.y
    ctx.lineWidth = 1.5
    ctx.strokeStyle = col['--text'] || '#16181d'
    ctx.fillStyle = 'rgba(59, 91, 219, 0.06)'
    ctx.beginPath(); ctx.rect(x, y, (wx1 - wx0) * mt.k, (wy1 - wy0) * mt.k); ctx.fill(); ctx.stroke()
  }, [u, nodes, world])

  const draw = useCallback(() => {
    frame.current = null
    const cv = canvas.current
    if (!cv || !u) return
    const ctx = cv.getContext('2d')
    if (!ctx) return
    const dpr = window.devicePixelRatio || 1
    const { w, h } = size.current
    const tr = t.current
    const col = colors.current
    const sel = selected
    const hov = hoverRef.current
    const focusSet = new Set<string>()
    if (sel) { focusSet.add(sel); for (const [a, b] of links) { if (a === sel) focusSet.add(b); if (b === sel) focusSet.add(a) } }
    const lit = new Set(highlight)
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, w, h)
    ctx.fillStyle = col['--surface'] || '#fff'
    ctx.fillRect(0, 0, w, h)
    const A = (cat: string) => alpha.current[cat] ?? 1

    ctx.save()
    ctx.translate(tr.x, tr.y)
    ctx.scale(tr.k, tr.k)
    // regions: soft fill, a glow inside the border, a thin border
    for (const cat of CATEGORY_ORDER) {
      const rings = u.regions[cat]
      if (!rings || !rings.length || A(cat) < 0.01) continue
      const path = new Path2D()
      for (const ring of rings) {
        ring.forEach(([x, y], n) => (n ? path.lineTo(x, y) : path.moveTo(x, y)))
        path.closePath()
      }
      ctx.globalAlpha = A(cat)
      ctx.fillStyle = withAlpha(col[cat], 0.075)
      ctx.fill(path)
      ctx.save()
      ctx.clip(path)
      ctx.lineWidth = 26 / tr.k
      ctx.strokeStyle = withAlpha(col[cat], 0.07)
      ctx.stroke(path)
      ctx.lineWidth = 10 / tr.k
      ctx.strokeStyle = withAlpha(col[cat], 0.08)
      ctx.stroke(path)
      ctx.restore()
      ctx.lineWidth = 1.2 / tr.k
      ctx.strokeStyle = withAlpha(col[cat], 0.42)
      ctx.stroke(path)
      const cores = u.cores?.[cat]
      if (cores?.length) { // where the evidence clouds are thick: a slightly deeper tint and a hairline, like contours
        const core = new Path2D()
        for (const ring of cores) { ring.forEach(([x, y], n) => (n ? core.lineTo(x, y) : core.moveTo(x, y))); core.closePath() }
        ctx.fillStyle = withAlpha(col[cat], 0.06)
        ctx.fill(core)
        ctx.lineWidth = 0.8 / tr.k
        ctx.strokeStyle = withAlpha(col[cat], 0.16)
        ctx.stroke(core)
      }
    }
    ctx.globalAlpha = 1
    // roll-up links: faint; strong for the selected / hovered interest
    for (const [a, b] of links) {
      const na = nodeById.get(a), nb = nodeById.get(b)
      if (!na || !nb) continue
      const on = sel === a || sel === b || hov === a || hov === b
      const fade = Math.min(A(na.category), A(nb.category))
      if (fade < 0.01) continue
      ctx.globalAlpha = fade * (on ? 0.8 : 0.035)
      ctx.strokeStyle = col[na.category]
      ctx.lineWidth = (on ? 1.6 : 1) / tr.k
      const mx = (na.x + nb.x) / 2, my = (na.y + nb.y) / 2
      const dx = nb.x - na.x, dy = nb.y - na.y
      ctx.beginPath()
      ctx.moveTo(na.x, na.y)
      ctx.quadraticCurveTo(mx - dy * 0.18, my + dx * 0.18, nb.x, nb.y)
      ctx.stroke()
    }
    // evidence dots, batched per category (one path per colour)
    const dotR = Math.min(3.4, Math.max(1.4, 1.5 * Math.sqrt(tr.k))) / tr.k
    for (const cat of CATEGORY_ORDER) {
      if (A(cat) < 0.01) continue
      for (const pass of [0, 1]) { // 0: background dots, 1: dots of the selected / hovered interest
        ctx.beginPath()
        let any = false
        for (const r of u.records) {
          const n = nodeById.get(r.interest_id)
          if (!n || n.category !== cat) continue
          const strong = r.interest_id === sel || r.interest_id === hov
          if ((pass === 1) !== strong) continue
          for (const [x, y] of r.dots) { ctx.moveTo(x + dotR, y); ctx.arc(x, y, dotR, 0, Math.PI * 2) }
          any = true
        }
        if (!any) continue
        ctx.globalAlpha = A(cat) * (pass ? 0.95 : sel ? 0.28 : 0.55)
        ctx.fillStyle = col[cat]
        ctx.fill()
      }
    }
    ctx.globalAlpha = 1
    ctx.restore()

    // nodes (screen space, so outlines stay crisp)
    for (const n of nodes) {
      const a = A(n.category)
      if (a < 0.01) continue
      const i = byId.get(n.interest_id)!
      const st = interestState(i)
      const sx = n.x * tr.k + tr.x, sy = n.y * tr.k + tr.y
      if (sx < -60 || sy < -60 || sx > w + 60 || sy > h + 60) continue
      const r = nodeR(n.r, tr.k)
      const dim = sel !== null && !focusSet.has(n.interest_id)
      ctx.globalAlpha = a * (dim ? 0.35 : 1)
      const c = col[n.category]
      if (lit.has(n.interest_id)) { // used by a live recommendation
        ctx.beginPath(); ctx.arc(sx, sy, r + 9, 0, Math.PI * 2)
        ctx.fillStyle = withAlpha(c, 0.18); ctx.fill()
      }
      if (n.interest_id === sel || n.interest_id === hov) {
        ctx.beginPath(); ctx.arc(sx, sy, r + 6, 0, Math.PI * 2)
        ctx.fillStyle = withAlpha(c, n.interest_id === sel ? 0.28 : 0.16); ctx.fill()
      }
      ctx.beginPath(); ctx.arc(sx, sy, r, 0, Math.PI * 2)
      ctx.fillStyle = col['--surface'] || '#fff'; ctx.fill()
      ctx.fillStyle = withAlpha(c, st === 'confirmed' ? 0.95 : usableNow(i, min) ? 0.62 : 0.3)
      ctx.fill()
      ctx.lineWidth = i.includes?.length ? 2.4 : 1.6
      ctx.strokeStyle = c
      if (st === 'unsure') ctx.setLineDash([3, 3])
      ctx.stroke()
      ctx.setLineDash([])
      if (i.includes?.length) { // roll-ups: an inner ring
        ctx.beginPath(); ctx.arc(sx, sy, r * 0.55, 0, Math.PI * 2)
        ctx.strokeStyle = col['--surface'] || '#fff'; ctx.lineWidth = 1.4; ctx.stroke()
      }
    }
    ctx.globalAlpha = 1

    // category titles at the overview
    const rel = tr.k / Math.max(fitT.current.k, 1e-6)
    if (rel < 2.2) {
      const titles: Box[] = []
      for (const cat of CATEGORY_ORDER) {
        const rings = u.regions[cat]
        if (!rings?.length || A(cat) < 0.01) continue
        const at = regionTitleAt(rings)
        if (!at) continue
        const sx = at.x * tr.k + tr.x, sy = at.y * tr.k + tr.y - 10
        ctx.globalAlpha = A(cat) * Math.max(0, Math.min(1, (2.2 - rel) / 0.8)) * 0.9
        ctx.font = `700 13px ${col.font}`
        ctx.textAlign = 'center'
        ctx.textBaseline = 'bottom'
        ctx.fillStyle = col[cat]
        const title = `${CATEGORY_LABEL[cat as Category]} · ${counts[cat as Category] ?? 0}`
        const tw = ctx.measureText(title).width
        let box: Box = { x: sx - tw / 2, y: sy - 16, w: tw, h: 16 }
        for (let shift = 0; shift < 5 && titles.some((b) => b.x < box.x + box.w + 8 && box.x < b.x + b.w + 8 && b.y < box.y + box.h && box.y < b.y + b.h); shift++) {
          box = { ...box, y: box.y - 18 } // stack a colliding title above the other one
        }
        titles.push(box)
        ctx.fillText(title, sx, box.y + 16)
      }
      ctx.globalAlpha = 1
    }

    // labels: white boxes with a category marker, placed without overlaps; density follows the zoom
    const strongFont = `600 12.5px ${col.font}`
    const weakFont = `500 11.5px ${col.font}`
    const ranked = [...nodes].filter((n) => A(n.category) > 0.5).sort((a, b) => priority(b) - priority(a))
    const top = new Set(ranked.slice(0, 6).map((n) => n.interest_id))
    const cands = ranked.map((n) => {
      const i = byId.get(n.interest_id)!
      const name = i.canonical_name.length > 18 ? `${i.canonical_name.slice(0, 17)}…` : i.canonical_name
      ctx.font = top.has(n.interest_id) ? strongFont : weakFont
      const r = nodeR(n.r, tr.k)
      return { id: n.interest_id, name, sx: n.x * tr.k + tr.x, sy: n.y * tr.k + tr.y, r, w: ctx.measureText(name).width + 26, h: top.has(n.interest_id) ? 24 : 21,
        priority: priority(n), forced: n.interest_id === sel || n.interest_id === hov || focusSet.has(n.interest_id) && !!sel }
    })
    const viewport: Box = { x: 4, y: 4, w: w - 8, h: h - 8 }
    const placed = placeLabels(cands, labelBudget(tr.k, fitT.current.k, cands.length), viewport, cands.map((c) => ({ sx: c.sx, sy: c.sy, r: c.r })))
    labelsRef.current = placed
    const candBy = new Map(cands.map((c) => [c.id, c]))
    for (const p of placed) {
      const c = candBy.get(p.id)!
      const n = nodeById.get(p.id)!
      const dim = sel !== null && !focusSet.has(p.id)
      ctx.globalAlpha = dim ? 0.45 : 1
      const { x, y, w: bw, h: bh } = p.box
      ctx.save()
      ctx.shadowColor = 'rgba(16, 24, 40, 0.14)'
      ctx.shadowBlur = 8
      ctx.shadowOffsetY = 2
      ctx.beginPath()
      ctx.roundRect(x, y, bw, bh, 7)
      ctx.fillStyle = col['--surface'] || '#fff'
      ctx.fill()
      ctx.restore()
      ctx.lineWidth = p.id === sel ? 1.6 : 1
      ctx.strokeStyle = p.id === sel ? col[n.category] : col['--border'] || '#e3e6eb'
      ctx.beginPath(); ctx.roundRect(x, y, bw, bh, 7); ctx.stroke()
      ctx.beginPath(); ctx.arc(x + 11, y + bh / 2, 3.6, 0, Math.PI * 2)
      ctx.fillStyle = col[n.category]; ctx.fill()
      ctx.font = top.has(p.id) ? strongFont : weakFont
      ctx.textAlign = 'left'
      ctx.textBaseline = 'middle'
      ctx.fillStyle = col['--text'] || '#16181d'
      ctx.fillText(c.name, x + 19, y + bh / 2 + 0.5)
    }
    ctx.globalAlpha = 1
    drawMini()
  }, [u, nodes, nodeById, byId, links, selected, highlight, min, priority, counts, drawMini])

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
    const target = fit(world, size.current.w, size.current.h, 28)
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
      const target = fit(world, size.current.w, size.current.h, 28)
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
      const visible = nodes.filter((n) => (alpha.current[n.category] ?? 1) > 0.5)
      const n = hit(visible.map((v) => ({ ...v, r: nodeR(v.r, t.current.k) / t.current.k })), wx, wy, 4 / t.current.k)
      const id = n?.interest_id ?? null
      if (id !== hoverRef.current) { hoverRef.current = id; schedule() }
      if (n) { setHover({ kind: 'node', id: n.interest_id, sx: p.x, sy: p.y, maxX: size.current.w - 230 }); cv.style.cursor = 'pointer'; return }
      // a record's dot cloud: kind and number of days only (titles stay in the detail panel)
      const rec = u?.records.find((r) => (alpha.current[nodeById.get(r.interest_id)?.category ?? ''] ?? 1) > 0.5
        && Math.hypot(r.x - wx, r.y - wy) <= (r.spread ?? 2.4 * Math.sqrt(r.dots.length)) * 0.8 + 3 / t.current.k)
      if (rec) {
        setHover({ kind: 'record', evidence: rec.evidence_id, interest: rec.interest_id, label: EVIDENCE_KIND_LABEL[rec.kind as keyof typeof EVIDENCE_KIND_LABEL] ?? '기록', days: rec.days, plays: rec.plays ?? rec.days, sx: p.x, sy: p.y, maxX: size.current.w - 230 })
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
          const visible = nodes.filter((n) => (alpha.current[n.category] ?? 1) > 0.5)
          const n = hit(visible.map((v) => ({ ...v, r: nodeR(v.r, t.current.k) / t.current.k })), wx, wy, (e.pointerType === 'touch' ? 14 : 4) / t.current.k)
          const label = labelsRef.current.find((l) => p.x >= l.box.x && p.x <= l.box.x + l.box.w && p.y >= l.box.y && p.y <= l.box.y + l.box.h)
          const rec = !n && !label ? u?.records.find((r) => Math.hypot(r.x - wx, r.y - wy) <= (r.spread ?? 2.4 * Math.sqrt(r.dots.length)) * 0.8 + 3 / t.current.k) : null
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
  const dots = u?.records.reduce((s, r) => s + r.dots.length, 0) ?? 0
  const plays = u?.records.reduce((s, r) => s + (r.plays ?? r.days), 0) ?? 0

  if (error) return <div className="pf-alert" role="alert"><span>관심사 지도를 불러오지 못했어요: {error}</span></div>
  return (
    <figure className="uv" aria-label="관심사 우주: 다섯 분류 지역 안에 관심사와 그 근거 기록">
      <div className="uv__stage" ref={wrap}>
        <canvas ref={canvas} className="uv__canvas" tabIndex={0} onKeyDown={onKey} role="img"
          aria-label={`관심사 ${nodes.length}개, 근거 기록 ${u?.records.length ?? 0}개. 확대: +, 축소: -, 전체 보기: 0, 이동: 화살표`} />
        {!u && <div className="skeleton uv__loading" aria-busy="true" />}
        <div className="uv__search">
          <input type="search" value={query} placeholder="관심사 찾기" aria-label="관심사 찾기" onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && matches[0]) pick(matches[0].interest_id); if (e.key === 'Escape') setQuery('') }} />
          {matches.length > 0 && (
            <ul className="uv__results" role="listbox">
              {matches.map((i) => (
                <li key={i.interest_id}><button type="button" onClick={() => pick(i.interest_id)}>
                  <i className={`uv__dot uv__dot--${i.categories[0]}`} />{i.canonical_name}<span>{CATEGORY_LABEL[i.categories[0]]}</span>
                </button></li>
              ))}
            </ul>
          )}
        </div>
        <div className="uv__zoom" role="group" aria-label="확대·축소">
          <button type="button" onClick={() => animateTo(zoomAt(t.current, 1.5, size.current.w / 2, size.current.h / 2), 260)} aria-label="확대">+</button>
          <button type="button" onClick={() => animateTo(zoomAt(t.current, 1 / 1.5, size.current.w / 2, size.current.h / 2), 260)} aria-label="축소">−</button>
          <button type="button" onClick={() => fitView()} aria-label="전체 보기" title="전체 보기 (0)">
            <svg viewBox="0 0 16 16" width="15" height="15" aria-hidden="true"><path d="M2 6V2h4M10 2h4v4M14 10v4h-4M6 14H2v-4" fill="none" stroke="currentColor" strokeWidth="1.6" /></svg>
          </button>
        </div>
        <div className="uv__filters" role="group" aria-label="분류 보기">
          {CATEGORY_ORDER.filter((c) => counts[c]).map((c) => (
            <button key={c} type="button" className={`uv__chip ${hidden.has(c) ? 'is-off' : ''}`} aria-pressed={!hidden.has(c)}
              onClick={() => toggle(c)} onDoubleClick={() => solo(c)} title="누르면 숨김/보임, 두 번 누르면 이 분류만">
              <i className={`uv__dot uv__dot--${c}`} />{CATEGORY_LABEL[c]}<b>{counts[c]}</b>
            </button>
          ))}
          {hidden.size > 0 && <button type="button" className="uv__chip uv__chip--all" onClick={() => setHidden(new Set())}>모두 보기</button>}
        </div>
        <canvas ref={mini} className="uv__mini" width={MINI_W} height={MINI_H} style={{ width: MINI_W, height: MINI_H }}
          aria-label="전체 지도: 누르거나 끌어서 이동" />
        {hover && hoverInterest && (
          <div className="uv__tip" style={{ left: Math.min(hover.sx + 14, hover.maxX), top: Math.max(8, hover.sy - 12) }} role="tooltip">
            {hover.kind === 'node' ? (
              <>
                <strong>{hoverInterest.canonical_name}</strong>
                <span>{CATEGORY_LABEL[hoverInterest.categories[0]]}{hoverInterest.sub_category ? ` · ${hoverInterest.sub_category}` : ''}</span>
                <span>{STATE_LABEL[interestState(hoverInterest)]} · 기록 {hoverInterest.evidence_count}개 · {hoverInterest.support_days ?? '–'}일</span>
              </>
            ) : (
              <>
                <strong>{hover.label} · {hover.plays}회 · {hover.days}일</strong>
                <span>‘{hoverInterest.canonical_name}’의 근거 기록 1개 (점 하나 = 한 번 본·들은 기록)</span>
              </>
            )}
          </div>
        )}
      </div>
      <figcaption className="uv__legend">
        <span><i className="uv__lg uv__lg--node" />관심사 (크기 = 본 날 수, 진하기 = 맞아요 / 추천에 쓰임 / 근거 적음)</span>
        <span><i className="uv__lg uv__lg--dot" />점 하나 = 근거 기록을 한 번 본·들은 기록 ({dots.toLocaleString()}개{dots < plays ? `, 기록당 최대 160개 표시 · 전체 ${plays.toLocaleString()}회` : ''})</span>
        <span><i className="uv__lg uv__lg--ring" />묶음 관심사 → 포함된 관심사</span>
        <span className="uv__meta">버전 v{u?.revision ?? revision}{u ? ` · ${u.from_cache ? '저장된 배치' : `새로 배치 ${Math.round(u.compute_ms)}ms`}` : ''}</span>
      </figcaption>
    </figure>
  )
}
