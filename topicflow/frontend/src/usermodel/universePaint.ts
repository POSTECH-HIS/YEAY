// Interest Universe: canvas painting (no React). The component owns data, view state and input; these functions turn
// one snapshot of that state into pixels: the main view (regions, roll-up links, evidence dots, nodes, category titles,
// labels) and the minimap. Geometry helpers live in universe.ts.

import type { Category, Universe, UniverseNode, UserInterest } from '../api/client.ts'
import { parts } from '../i18n.ts'
import { CATEGORY_LABEL, CATEGORY_ORDER, interestState, usableNow } from './view.ts'

// English region names, used when the category label carries no English of its own
const CATEGORY_EN: Record<string, string> = {
  hobbies_activities: 'Hobbies & activities', entertainment_media: 'Entertainment & media', learning: 'Learning',
  cultural: 'Cultural affinities', lifestyle: 'Lifestyle',
}
import {
  fit, labelBudget, nodeR, placeLabels, regionTitleAt, toWorld, withAlpha, type Box, type PlacedLabel, type Transform,
} from './universe.ts'

/** Everything that changes only with the data (memoised by the component). */
export interface Scene {
  u: Universe
  nodes: UniverseNode[]
  nodeById: Map<string, UniverseNode>
  byId: Map<string, UserInterest>
  links: [string, string][]
  counts: Partial<Record<Category, number>>
  min: number
  priority: (n: UniverseNode) => number
}

/** The view at the moment of painting. */
export interface View {
  t: Transform
  fitK: number
  w: number
  h: number
  selected: string | null
  hovered: string | null
  highlight: string[]
  alpha: Record<string, number> // per category, 0..1 (filter fade)
  colors: Record<string, string> // category colours + theme tokens, read from CSS
}

function ringsPath(rings: [number, number][][]): Path2D {
  const path = new Path2D()
  for (const ring of rings) {
    ring.forEach(([x, y], n) => (n ? path.lineTo(x, y) : path.moveTo(x, y)))
    path.closePath()
  }
  return path
}

// ---- the sky (2026-11-20 redesign): the map is a star chart in both themes. Categories are nebulae inside dashed
// boundaries (like constellation borders), interests are stars, evidence records are the dust around them. Nothing
// new is drawn from data: positions, regions, dots and links are the server's layout, as before.

const SKY_TOP = '#04050a'
const SKY_BOTTOM = '#0b1020'
const INK = '#e9ecf5' // label text on the sky
const INK_DIM = 'rgba(233, 236, 245, 0.55)'
const MONO = "'JetBrains Mono', 'IBM Plex Mono', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"

/** #rrggbb mixed toward white by t (0..1): category colours glow brighter on the dark sky. */
export function lighten(hex: string, t: number): string {
  const h = hex.trim().replace('#', '')
  const full = h.length === 3 ? h.split('').map((c) => c + c).join('') : h
  const n = parseInt(full, 16)
  if (Number.isNaN(n) || full.length !== 6) return hex
  const ch = (v: number) => Math.round(v + (255 - v) * t).toString(16).padStart(2, '0')
  return `#${ch((n >> 16) & 255)}${ch((n >> 8) & 255)}${ch(n & 255)}`
}

// a fixed, seeded star field in unit space (deterministic: the same sky on every paint and every screenshot)
const STARS: { x: number; y: number; r: number; a: number }[] = (() => {
  let seed = 20261120
  const rnd = () => ((seed = (seed * 1664525 + 1013904223) >>> 0) / 4294967296)
  return Array.from({ length: 340 }, () => {
    const big = rnd() > 0.94
    return { x: rnd(), y: rnd(), r: big ? 0.9 + rnd() * 0.8 : 0.35 + rnd() * 0.5, a: big ? 0.55 + rnd() * 0.35 : 0.12 + rnd() * 0.3 }
  })
})()

function paintSky(ctx: CanvasRenderingContext2D, w: number, h: number, tr: Transform) {
  const g = ctx.createLinearGradient(0, 0, 0, h)
  g.addColorStop(0, SKY_TOP)
  g.addColorStop(1, SKY_BOTTOM)
  ctx.fillStyle = g
  ctx.fillRect(0, 0, w, h)
  // stars drift slowly with the pan (parallax), wrapping around the view
  const px = ((tr.x * 0.06) % w + w) % w, py = ((tr.y * 0.06) % h + h) % h
  ctx.fillStyle = '#ffffff'
  for (const st of STARS) {
    const x = (st.x * w + px) % w, y = (st.y * h + py) % h
    ctx.globalAlpha = st.a
    ctx.beginPath(); ctx.arc(x, y, st.r, 0, Math.PI * 2); ctx.fill()
  }
  ctx.globalAlpha = 1
  // graticule: a faint chart grid in world space, so it moves and scales with the map
  const step = 120 * Math.pow(2, Math.round(Math.log2(1 / Math.max(tr.k, 1e-6))))
  const [x0, y0] = toWorld(tr, 0, 0), [x1, y1] = toWorld(tr, w, h)
  ctx.strokeStyle = 'rgba(160, 180, 255, 0.055)'
  ctx.lineWidth = 1
  ctx.beginPath()
  for (let x = Math.floor(x0 / step) * step; x <= x1; x += step) { const sx = x * tr.k + tr.x; ctx.moveTo(sx, 0); ctx.lineTo(sx, h) }
  for (let y = Math.floor(y0 / step) * step; y <= y1; y += step) { const sy = y * tr.k + tr.y; ctx.moveTo(0, sy); ctx.lineTo(w, sy) }
  ctx.stroke()
  // vignette
  const v = ctx.createRadialGradient(w / 2, h / 2, Math.min(w, h) * 0.35, w / 2, h / 2, Math.max(w, h) * 0.75)
  v.addColorStop(0, 'rgba(0,0,0,0)')
  v.addColorStop(1, 'rgba(0,0,0,0.45)')
  ctx.fillStyle = v
  ctx.fillRect(0, 0, w, h)
}

function ringsCenter(rings: [number, number][][]): [number, number, number] {
  let sx = 0, sy = 0, n = 0, minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity
  for (const ring of rings) for (const [x, y] of ring) {
    sx += x; sy += y; n++
    minX = Math.min(minX, x); maxX = Math.max(maxX, x); minY = Math.min(minY, y); maxY = Math.max(maxY, y)
  }
  return [sx / Math.max(n, 1), sy / Math.max(n, 1), Math.max(maxX - minX, maxY - minY) / 2]
}

/** Paints the main view; returns the labels it placed (for clicks on a label). */
export function paintUniverse(ctx: CanvasRenderingContext2D, dpr: number, s: Scene, v: View): PlacedLabel[] {
  const { u, nodes, nodeById, byId, links } = s
  const { t: tr, w, h, selected: sel, hovered: hov, colors: col } = v
  const focusSet = new Set<string>()
  if (sel) { focusSet.add(sel); for (const [a, b] of links) { if (a === sel) focusSet.add(b); if (b === sel) focusSet.add(a) } }
  const lit = new Set(v.highlight)
  const glow: Record<string, string> = {}
  for (const cat of CATEGORY_ORDER) glow[cat] = lighten(col[cat] || '#8899ff', 0.38)
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, w, h)
  paintSky(ctx, w, h, tr)
  const A = (cat: string) => v.alpha[cat] ?? 1

  ctx.save()
  ctx.translate(tr.x, tr.y)
  ctx.scale(tr.k, tr.k)
  // nebulae: a soft glow from the region's centre, a brighter core where the evidence is thick, a dashed boundary
  ctx.globalCompositeOperation = 'lighter'
  for (const cat of CATEGORY_ORDER) {
    const rings = u.regions[cat]
    if (!rings || !rings.length || A(cat) < 0.01) continue
    const path = ringsPath(rings)
    const [cx, cy, rad] = ringsCenter(rings)
    const neb = ctx.createRadialGradient(cx, cy, 0, cx, cy, rad * 1.15)
    neb.addColorStop(0, withAlpha(glow[cat], 0.2))
    neb.addColorStop(0.6, withAlpha(col[cat], 0.09))
    neb.addColorStop(1, withAlpha(col[cat], 0.02))
    ctx.globalAlpha = A(cat)
    ctx.fillStyle = neb
    ctx.fill(path)
    const cores = u.cores?.[cat]
    if (cores?.length) {
      ctx.fillStyle = withAlpha(glow[cat], 0.08)
      ctx.fill(ringsPath(cores))
    }
  }
  ctx.globalCompositeOperation = 'source-over'
  for (const cat of CATEGORY_ORDER) {
    const rings = u.regions[cat]
    if (!rings || !rings.length || A(cat) < 0.01) continue
    ctx.globalAlpha = A(cat)
    ctx.setLineDash([6 / tr.k, 5 / tr.k])
    ctx.lineWidth = 1 / tr.k
    ctx.strokeStyle = withAlpha(glow[cat], 0.5)
    ctx.stroke(ringsPath(rings))
    ctx.setLineDash([])
  }
  ctx.globalAlpha = 1
  // roll-up links: faint threads; a lit constellation line for the selected / hovered interest
  ctx.globalCompositeOperation = 'lighter'
  for (const [a, b] of links) {
    const na = nodeById.get(a), nb = nodeById.get(b)
    if (!na || !nb) continue
    const on = sel === a || sel === b || hov === a || hov === b
    const fade = Math.min(A(na.category), A(nb.category))
    if (fade < 0.01) continue
    ctx.globalAlpha = fade * (on ? 0.85 : 0.07)
    ctx.strokeStyle = glow[na.category]
    ctx.lineWidth = (on ? 1.4 : 0.8) / tr.k
    const mx = (na.x + nb.x) / 2, my = (na.y + nb.y) / 2
    const dx = nb.x - na.x, dy = nb.y - na.y
    ctx.beginPath()
    ctx.moveTo(na.x, na.y)
    ctx.quadraticCurveTo(mx - dy * 0.18, my + dx * 0.18, nb.x, nb.y)
    ctx.stroke()
  }
  // evidence dust, batched per category
  const dotR = Math.min(2.6, Math.max(0.9, 1.1 * Math.sqrt(tr.k))) / tr.k
  for (const cat of CATEGORY_ORDER) {
    if (A(cat) < 0.01) continue
    for (const pass of [0, 1]) { // 0: background dust, 1: the selected / hovered interest's records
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
      ctx.globalAlpha = A(cat) * (pass ? 1 : sel ? 0.22 : 0.5)
      ctx.fillStyle = pass ? '#ffffff' : glow[cat]
      ctx.fill()
    }
  }
  ctx.globalCompositeOperation = 'source-over'
  ctx.globalAlpha = 1
  ctx.restore()

  // stars (screen space, so they stay crisp at every zoom)
  for (const n of nodes) {
    const a = A(n.category)
    if (a < 0.01) continue
    const i = byId.get(n.interest_id)!
    const st = interestState(i)
    const sx = n.x * tr.k + tr.x, sy = n.y * tr.k + tr.y
    if (sx < -80 || sy < -80 || sx > w + 80 || sy > h + 80) continue
    const r = nodeR(n.r, tr.k)
    const dim = sel !== null && !focusSet.has(n.interest_id)
    const usable = usableNow(i, s.min)
    const bright = st === 'confirmed' ? 1 : usable ? 0.78 : 0.42
    const c = glow[n.category]
    ctx.globalAlpha = a * (dim ? 0.3 : 1)
    ctx.globalCompositeOperation = 'lighter'
    const halo = ctx.createRadialGradient(sx, sy, r * 0.2, sx, sy, r * 3.2)
    halo.addColorStop(0, withAlpha(c, 0.55 * bright))
    halo.addColorStop(0.45, withAlpha(c, 0.14 * bright))
    halo.addColorStop(1, withAlpha(c, 0))
    ctx.fillStyle = halo
    ctx.beginPath(); ctx.arc(sx, sy, r * 3.2, 0, Math.PI * 2); ctx.fill()
    if (lit.has(n.interest_id)) { // used by a live recommendation: a second, wider halo
      const live = ctx.createRadialGradient(sx, sy, r, sx, sy, r + 22)
      live.addColorStop(0, withAlpha('#ff5a2a', 0.45))
      live.addColorStop(1, withAlpha('#ff5a2a', 0))
      ctx.fillStyle = live
      ctx.beginPath(); ctx.arc(sx, sy, r + 22, 0, Math.PI * 2); ctx.fill()
    }
    ctx.globalCompositeOperation = 'source-over'
    // body: white-hot centre fading to the category colour
    const body = ctx.createRadialGradient(sx - r * 0.25, sy - r * 0.25, 0, sx, sy, r)
    body.addColorStop(0, withAlpha('#ffffff', 0.95 * bright + 0.05))
    body.addColorStop(0.55, withAlpha(c, 0.85 * bright + 0.1))
    body.addColorStop(1, withAlpha(col[n.category] || c, 0.6 * bright + 0.1))
    ctx.fillStyle = body
    ctx.beginPath(); ctx.arc(sx, sy, r, 0, Math.PI * 2); ctx.fill()
    if (st === 'confirmed') { // a four-point flare: the person said 맞아요
      ctx.strokeStyle = withAlpha('#ffffff', 0.75)
      ctx.lineWidth = 1
      const f = r * 2.4
      ctx.beginPath(); ctx.moveTo(sx - f, sy); ctx.lineTo(sx + f, sy); ctx.moveTo(sx, sy - f); ctx.lineTo(sx, sy + f); ctx.stroke()
    }
    if (i.includes?.length) { // roll-ups: an orbit
      ctx.strokeStyle = withAlpha(c, 0.8)
      ctx.lineWidth = 1
      ctx.beginPath(); ctx.ellipse(sx, sy, r + 6, (r + 6) * 0.42, -0.35, 0, Math.PI * 2); ctx.stroke()
    }
    if (st === 'unsure') {
      ctx.setLineDash([2, 3]); ctx.strokeStyle = withAlpha('#ffffff', 0.6); ctx.lineWidth = 1
      ctx.beginPath(); ctx.arc(sx, sy, r + 3, 0, Math.PI * 2); ctx.stroke(); ctx.setLineDash([])
    }
    if (n.interest_id === sel || n.interest_id === hov) { // a reticle
      const q = r + 9, k = 5
      ctx.strokeStyle = n.interest_id === sel ? '#ff5a2a' : withAlpha('#ffffff', 0.8)
      ctx.lineWidth = 1.5
      ctx.beginPath()
      for (const [dx, dy] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) {
        ctx.moveTo(sx + dx * q, sy + dy * (q - k)); ctx.lineTo(sx + dx * q, sy + dy * q); ctx.lineTo(sx + dx * (q - k), sy + dy * q)
      }
      ctx.stroke()
    }
  }
  ctx.globalAlpha = 1

  // category titles at the overview: Korean name, English and the count in a mono line beneath
  const rel = tr.k / Math.max(v.fitK, 1e-6)
  if (rel < 2.2) {
    const titles: Box[] = []
    for (const cat of CATEGORY_ORDER) {
      const rings = u.regions[cat]
      if (!rings?.length || A(cat) < 0.01) continue
      const at = regionTitleAt(rings)
      if (!at) continue
      const sx = at.x * tr.k + tr.x, sy = at.y * tr.k + tr.y - 10
      const { ko, en } = parts(CATEGORY_LABEL[cat])
      const sub = `${(en || CATEGORY_EN[cat] || '').toUpperCase()} · ${String(s.counts[cat] ?? 0).padStart(2, '0')}`
      ctx.globalAlpha = A(cat) * Math.max(0, Math.min(1, (2.2 - rel) / 0.8))
      ctx.font = `700 14px ${col.font}`
      const tw = Math.max(ctx.measureText(ko).width, sub.length * 6.4)
      let box: Box = { x: sx - tw / 2, y: sy - 30, w: tw, h: 30 }
      for (let shift = 0; shift < 5 && titles.some((b) => b.x < box.x + box.w + 8 && box.x < b.x + b.w + 8 && b.y < box.y + box.h && box.y < b.y + b.h); shift++) {
        box = { ...box, y: box.y - 32 } // stack a colliding title above the other one
      }
      titles.push(box)
      ctx.textAlign = 'center'
      ctx.textBaseline = 'alphabetic'
      ctx.fillStyle = INK
      ctx.fillText(ko, sx, box.y + 14)
      ctx.font = `500 9.5px ${MONO}`
      ctx.fillStyle = glow[cat]
      ctx.fillText(sub, sx, box.y + 27)
    }
    ctx.globalAlpha = 1
  }

  // labels: dark glass tags with a hairline in the category colour, placed without overlaps; density follows the zoom
  const strongFont = `600 12.5px ${col.font}`
  const weakFont = `500 11.5px ${col.font}`
  const ranked = [...nodes].filter((n) => A(n.category) > 0.5).sort((a, b) => s.priority(b) - s.priority(a))
  const top = new Set(ranked.slice(0, 6).map((n) => n.interest_id))
  const cands = ranked.map((n) => {
    const i = byId.get(n.interest_id)!
    const name = i.canonical_name.length > 18 ? `${i.canonical_name.slice(0, 17)}…` : i.canonical_name
    ctx.font = top.has(n.interest_id) ? strongFont : weakFont
    const r = nodeR(n.r, tr.k)
    return { id: n.interest_id, name, sx: n.x * tr.k + tr.x, sy: n.y * tr.k + tr.y, r, w: ctx.measureText(name).width + 22, h: top.has(n.interest_id) ? 23 : 20,
      priority: s.priority(n), forced: n.interest_id === sel || n.interest_id === hov || focusSet.has(n.interest_id) && !!sel }
  })
  const viewport: Box = { x: 4, y: 4, w: w - 8, h: h - 8 }
  const placed = placeLabels(cands, labelBudget(tr.k, v.fitK, cands.length), viewport, cands.map((c) => ({ sx: c.sx, sy: c.sy, r: c.r })))
  const candBy = new Map(cands.map((c) => [c.id, c]))
  for (const p of placed) {
    const c = candBy.get(p.id)!
    const n = nodeById.get(p.id)!
    const dim = sel !== null && !focusSet.has(p.id)
    ctx.globalAlpha = dim ? 0.4 : 1
    const { x, y, w: bw, h: bh } = p.box
    // a leader from the star to its tag
    const lx = Math.max(x, Math.min(c.sx, x + bw)), ly = Math.max(y, Math.min(c.sy, y + bh))
    ctx.strokeStyle = withAlpha(glow[n.category], 0.45)
    ctx.lineWidth = 1
    ctx.beginPath(); ctx.moveTo(c.sx, c.sy); ctx.lineTo(lx, ly); ctx.stroke()
    ctx.fillStyle = 'rgba(8, 11, 22, 0.78)'
    ctx.fillRect(x, y, bw, bh)
    ctx.fillStyle = p.id === sel ? '#ff5a2a' : glow[n.category]
    ctx.fillRect(x, y, 2, bh) // the category tick
    if (p.id === sel) { ctx.strokeStyle = '#ff5a2a'; ctx.lineWidth = 1; ctx.strokeRect(x + 0.5, y + 0.5, bw - 1, bh - 1) }
    ctx.font = top.has(p.id) ? strongFont : weakFont
    ctx.textAlign = 'left'
    ctx.textBaseline = 'middle'
    ctx.fillStyle = dim ? INK_DIM : INK
    ctx.fillText(c.name, x + 11, y + bh / 2 + 0.5)
  }
  ctx.globalAlpha = 1
  return placed
}

/** Paints the minimap (whole world + the current viewport); returns its world -> minimap transform (for clicks). */
export function paintMinimap(ctx: CanvasRenderingContext2D, dpr: number, mw: number, mh: number, world: Box, s: Scene, v: View): Transform {
  const col = v.colors
  const mt = fit(world, mw, mh, 8)
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, mw, mh)
  ctx.fillStyle = SKY_TOP
  ctx.fillRect(0, 0, mw, mh)
  ctx.save(); ctx.translate(mt.x, mt.y); ctx.scale(mt.k, mt.k)
  for (const cat of CATEGORY_ORDER) {
    const rings = s.u.regions[cat]
    if (!rings) continue
    ctx.globalAlpha = v.alpha[cat] ?? 1
    ctx.fillStyle = withAlpha(lighten(col[cat], 0.3), 0.2)
    ctx.fill(ringsPath(rings))
  }
  for (const n of s.nodes) {
    ctx.globalAlpha = v.alpha[n.category] ?? 1
    ctx.beginPath(); ctx.arc(n.x, n.y, Math.max(n.r * 0.7, 2.2 / mt.k), 0, Math.PI * 2)
    ctx.fillStyle = lighten(col[n.category], 0.4); ctx.fill()
  }
  ctx.restore()
  ctx.globalAlpha = 1
  const [wx0, wy0] = toWorld(v.t, 0, 0)
  const [wx1, wy1] = toWorld(v.t, v.w, v.h)
  const x = wx0 * mt.k + mt.x, y = wy0 * mt.k + mt.y
  ctx.lineWidth = 1.5
  ctx.strokeStyle = '#ff5a2a'
  ctx.fillStyle = 'rgba(255, 90, 42, 0.08)'
  ctx.beginPath(); ctx.rect(x, y, (wx1 - wx0) * mt.k, (wy1 - wy0) * mt.k); ctx.fill(); ctx.stroke()
  return mt
}
