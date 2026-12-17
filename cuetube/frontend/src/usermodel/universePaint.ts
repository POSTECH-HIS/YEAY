// Interest Universe: canvas painting (no React). The component owns data, view state and input; these functions turn
// one snapshot of that state into pixels: the main view (regions, roll-up links, evidence dots, nodes, category titles,
// labels) and the minimap. Geometry helpers live in universe.ts.

import type { Category, Universe, UniverseNode, UserInterest } from '../api/client.ts'
import { parts } from '../i18n.ts'
import { CATEGORY_LABEL, CATEGORY_ORDER, interestState, usableNow } from './view.ts'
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

/** Paints the main view; returns the labels it placed (for clicks on a label). */
export function paintUniverse(ctx: CanvasRenderingContext2D, dpr: number, s: Scene, v: View): PlacedLabel[] {
  const { u, nodes, nodeById, byId, links } = s
  const { t: tr, w, h, selected: sel, hovered: hov, colors: col } = v
  const focusSet = new Set<string>()
  if (sel) { focusSet.add(sel); for (const [a, b] of links) { if (a === sel) focusSet.add(b); if (b === sel) focusSet.add(a) } }
  const lit = new Set(v.highlight)
  const surface = col['--surface'] || '#fff'
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, w, h)
  ctx.fillStyle = surface
  ctx.fillRect(0, 0, w, h)
  const A = (cat: string) => v.alpha[cat] ?? 1

  ctx.save()
  ctx.translate(tr.x, tr.y)
  ctx.scale(tr.k, tr.k)
  // regions: soft fill, a glow inside the border, a thin border
  for (const cat of CATEGORY_ORDER) {
    const rings = u.regions[cat]
    if (!rings || !rings.length || A(cat) < 0.01) continue
    const path = ringsPath(rings)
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
      const core = ringsPath(cores)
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
    ctx.fillStyle = surface; ctx.fill()
    ctx.fillStyle = withAlpha(c, st === 'confirmed' ? 0.95 : usableNow(i, s.min) ? 0.62 : 0.3)
    ctx.fill()
    ctx.lineWidth = i.includes?.length ? 2.4 : 1.6
    ctx.strokeStyle = c
    if (st === 'unsure') ctx.setLineDash([3, 3])
    ctx.stroke()
    ctx.setLineDash([])
    if (i.includes?.length) { // roll-ups: an inner ring
      ctx.beginPath(); ctx.arc(sx, sy, r * 0.55, 0, Math.PI * 2)
      ctx.strokeStyle = surface; ctx.lineWidth = 1.4; ctx.stroke()
    }
  }
  ctx.globalAlpha = 1

  // category titles at the overview
  const rel = tr.k / Math.max(v.fitK, 1e-6)
  if (rel < 2.2) {
    const titles: Box[] = []
    for (const cat of CATEGORY_ORDER) {
      const rings = u.regions[cat]
      if (!rings?.length || A(cat) < 0.01) continue
      const at = regionTitleAt(rings)
      if (!at) continue
      const sx = at.x * tr.k + tr.x, sy = at.y * tr.k + tr.y - 10
      ctx.globalAlpha = A(cat) * Math.max(0, Math.min(1, (2.2 - rel) / 0.8)) * 0.9
      ctx.font = `700 14.5px ${col.font}`
      ctx.textAlign = 'center'
      ctx.textBaseline = 'bottom'
      ctx.fillStyle = col[cat]
      const { ko, en } = parts(CATEGORY_LABEL[cat])
      const title = `${ko} · ${s.counts[cat] ?? 0}`
      const tw = ctx.measureText(title).width
      let box: Box = { x: sx - tw / 2, y: sy - 18, w: tw, h: 18 }
      for (let shift = 0; shift < 5 && titles.some((b) => b.x < box.x + box.w + 8 && box.x < b.x + b.w + 8 && b.y < box.y + box.h && box.y < b.y + b.h); shift++) {
        box = { ...box, y: box.y - 20 } // stack a colliding title above the other one
      }
      titles.push(box)
      ctx.fillText(title, sx, box.y + 18)
      if (en) { ctx.font = `500 11px ${col.font}`; ctx.fillText(en, sx, box.y + 33) } // English under the Korean title
    }
    ctx.globalAlpha = 1
  }

  // labels: white boxes with a category marker, placed without overlaps; density follows the zoom
  const strongFont = `600 14px ${col.font}`
  const weakFont = `500 12.5px ${col.font}`
  const ranked = [...nodes].filter((n) => A(n.category) > 0.5).sort((a, b) => s.priority(b) - s.priority(a))
  const top = new Set(ranked.slice(0, 6).map((n) => n.interest_id))
  const cands = ranked.map((n) => {
    const i = byId.get(n.interest_id)!
    const name = i.canonical_name.length > 18 ? `${i.canonical_name.slice(0, 17)}…` : i.canonical_name
    ctx.font = top.has(n.interest_id) ? strongFont : weakFont
    const r = nodeR(n.r, tr.k)
    return { id: n.interest_id, name, sx: n.x * tr.k + tr.x, sy: n.y * tr.k + tr.y, r, w: ctx.measureText(name).width + 26, h: top.has(n.interest_id) ? 26 : 23,
      priority: s.priority(n), forced: n.interest_id === sel || n.interest_id === hov || focusSet.has(n.interest_id) && !!sel }
  })
  const viewport: Box = { x: 4, y: 4, w: w - 8, h: h - 8 }
  const placed = placeLabels(cands, labelBudget(tr.k, v.fitK, cands.length), viewport, cands.map((c) => ({ sx: c.sx, sy: c.sy, r: c.r })))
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
    ctx.fillStyle = surface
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
  return placed
}

/** Paints the minimap (whole world + the current viewport); returns its world -> minimap transform (for clicks). */
export function paintMinimap(ctx: CanvasRenderingContext2D, dpr: number, mw: number, mh: number, world: Box, s: Scene, v: View): Transform {
  const col = v.colors
  const mt = fit(world, mw, mh, 8)
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, mw, mh)
  ctx.fillStyle = col['--surface'] || '#fff'
  ctx.fillRect(0, 0, mw, mh)
  ctx.save(); ctx.translate(mt.x, mt.y); ctx.scale(mt.k, mt.k)
  for (const cat of CATEGORY_ORDER) {
    const rings = s.u.regions[cat]
    if (!rings) continue
    ctx.globalAlpha = v.alpha[cat] ?? 1
    ctx.fillStyle = withAlpha(col[cat], 0.22)
    ctx.fill(ringsPath(rings))
  }
  for (const n of s.nodes) {
    ctx.globalAlpha = v.alpha[n.category] ?? 1
    ctx.beginPath(); ctx.arc(n.x, n.y, Math.max(n.r * 0.7, 2.2 / mt.k), 0, Math.PI * 2)
    ctx.fillStyle = col[n.category]; ctx.fill()
  }
  ctx.restore()
  ctx.globalAlpha = 1
  const [wx0, wy0] = toWorld(v.t, 0, 0)
  const [wx1, wy1] = toWorld(v.t, v.w, v.h)
  const x = wx0 * mt.k + mt.x, y = wy0 * mt.k + mt.y
  ctx.lineWidth = 1.5
  ctx.strokeStyle = col['--text'] || '#16181d'
  ctx.fillStyle = 'rgba(59, 91, 219, 0.06)'
  ctx.beginPath(); ctx.rect(x, y, (wx1 - wx0) * mt.k, (wy1 - wy0) * mt.k); ctx.fill(); ctx.stroke()
  return mt
}
