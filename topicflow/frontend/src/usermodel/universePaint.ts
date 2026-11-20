// Interest Universe: canvas painting (no React). The component owns data, view state and input; these functions turn
// one snapshot of that state into pixels: the territory map (2026-11-20, see territory.ts) and the minimap.
// Geometry helpers live in universe.ts.

import type { Category, Universe, UniverseNode, UserInterest } from '../api/client.ts'
import { parts } from '../i18n.ts'
import type { TerritoryMeta } from './territory.ts'
import { CATEGORY_LABEL, CATEGORY_ORDER, interestState, usableNow } from './view.ts'
import { fit, labelBudget, nodeR, placeLabels, toWorld, withAlpha, type Box, type PlacedLabel, type Transform } from './universe.ts'

// English region names, used when the category label carries no English of its own
const CATEGORY_EN: Record<string, string> = {
  hobbies_activities: 'Hobbies & activities', entertainment_media: 'Entertainment & media', learning: 'Learning',
  cultural: 'Cultural affinities', lifestyle: 'Lifestyle',
}
const MONO = "'JetBrains Mono', 'IBM Plex Mono', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
const SIGNAL = '#ff4a1c'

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
  territory?: TerritoryMeta // the territories (usermodel/territory.ts)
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

/** #rrggbb mixed toward `to` (white by default) by t (0..1). */
export function mix(hex: string, t: number, to = '#ffffff'): string {
  const p = (c: string) => { const h = c.trim().replace('#', ''); const f = h.length === 3 ? h.split('').map((x) => x + x).join('') : h; return parseInt(f, 16) }
  const a = p(hex), b = p(to)
  if (Number.isNaN(a) || Number.isNaN(b)) return hex
  const ch = (s: number) => Math.round(((a >> s) & 255) + (((b >> s) & 255) - ((a >> s) & 255)) * t).toString(16).padStart(2, '0')
  return `#${ch(16)}${ch(8)}${ch(0)}`
}

/** Is the theme dark (light text on a dark surface)? Decided from the surface colour. */
export function isDark(surface: string): boolean {
  const h = surface.trim().replace('#', '')
  if (h.length < 6) return false
  const n = parseInt(h.slice(0, 6), 16)
  return 0.299 * ((n >> 16) & 255) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255) < 128
}

const landCache = new WeakMap<object, { key: string; canvas: HTMLCanvasElement }>()

/** The land raster coloured for the current theme and category filter (cached; rebuilt only when those change). */
function landImage(s: Scene, v: View, dark: boolean): HTMLCanvasElement | null {
  const r = s.territory?.raster
  if (!r || typeof document === 'undefined') return null
  const key = [dark, ...CATEGORY_ORDER.map((c) => `${v.colors[c]}:${Math.round((v.alpha[c] ?? 1) * 10)}`)].join('|')
  const hit = landCache.get(r)
  if (hit && hit.key === key) return hit.canvas
  const canvas = document.createElement('canvas')
  canvas.width = r.cols; canvas.height = r.rows
  const g = canvas.getContext('2d')!
  const img = g.createImageData(r.cols, r.rows)
  // strength of each interest: days watched on a log scale -> 0..1 (more evidence = deeper colour)
  const days = r.ids.map((id) => Math.log1p(s.byId.get(id)?.support_days ?? s.byId.get(id)?.evidence_count ?? 1))
  const lo = Math.min(...days), hi = Math.max(...days)
  const rgb = (hex: string) => { const n = parseInt(hex.replace('#', '').slice(0, 6), 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255] }
  const base: Record<string, number[]> = {}
  for (const c of CATEGORY_ORDER) base[c] = rgb(v.colors[c] || '#8888ff')
  const nodeCat = r.ids.map((id) => s.nodeById.get(id)?.category ?? 'entertainment_media')
  for (let k = 0; k < r.owner.length; k++) {
    const o = r.owner[k]
    if (o < 0) continue
    const cat = nodeCat[o]
    const a = v.alpha[cat] ?? 1
    if (a < 0.02) continue
    const strength = hi > lo ? (days[o] - lo) / (hi - lo) : 1
    const toward = dark ? 0 : 255
    const lift = (1 - strength) * 0.24 + (r.dither[k] / 255 - 0.5) * 0.05 // lighter for thin evidence, a little grain
    const [cr, cg, cb] = base[cat]
    img.data[k * 4] = cr + (toward - cr) * Math.max(0, lift)
    img.data[k * 4 + 1] = cg + (toward - cg) * Math.max(0, lift)
    img.data[k * 4 + 2] = cb + (toward - cb) * Math.max(0, lift)
    img.data[k * 4 + 3] = Math.round(255 * a * (dark ? 0.85 : 1))
  }
  g.putImageData(img, 0, 0)
  landCache.set(r, { key, canvas })
  return canvas
}

/** Paints the main view; returns the labels it placed (for clicks on a label). */
export function paintUniverse(ctx: CanvasRenderingContext2D, dpr: number, s: Scene, v: View): PlacedLabel[] {
  const { u, nodes, nodeById, byId, links } = s
  const { t: tr, w, h, selected: sel, hovered: hov, colors: col } = v
  const dark = isDark(col['--surface'] || '#ffffff')
  const surface = col['--surface'] || '#ffffff'
  const ink = col['--text'] || '#111111'
  const tag = dark ? 'rgba(16, 16, 18, 0.8)' : 'rgba(255, 255, 255, 0.8)'
  const focusSet = new Set<string>()
  if (sel) { focusSet.add(sel); for (const [a, b] of links) { if (a === sel) focusSet.add(b); if (b === sel) focusSet.add(a) } }
  const lit = new Set(v.highlight)
  const A = (cat: string) => v.alpha[cat] ?? 1
  const S = (x: number, y: number): [number, number] => [x * tr.k + tr.x, y * tr.k + tr.y]
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, w, h)
  ctx.fillStyle = surface
  ctx.fillRect(0, 0, w, h)
  const terr = s.territory?.territories ?? []

  // ---- the land: each patch belongs to its nearest interest, coloured by category, darker with more evidence ----
  const land = landImage(s, v, dark)
  if (land) {
    const r = s.territory!.raster
    const [lx, ly] = S(r.x0, r.y0)
    ctx.imageSmoothingEnabled = true
    ctx.imageSmoothingQuality = 'high'
    ctx.drawImage(land, lx, ly, r.cols * r.cell * tr.k, r.rows * r.cell * tr.k)
    ctx.imageSmoothingEnabled = true
  }

  // ---- speckle: every dot is one recorded play of one evidence record, in its territory ----
  const dotR = Math.min(2.4, Math.max(0.9, 1.15 * Math.sqrt(tr.k)))
  for (const t of terr) {
    const a = A(t.category)
    if (a < 0.01) continue
    ctx.save()
    for (const pass of [0, 1]) { // 0: all records, 1: the selected / hovered interest's records
      ctx.beginPath()
      let any = false
      for (const r of u.records) {
        const n = nodeById.get(r.interest_id)
        if (!n || n.category !== t.category) continue
        const strong = r.interest_id === sel || r.interest_id === hov
        if ((pass === 1) !== strong) continue
        for (const [dx, dy] of r.dots) { const [sx, sy] = S(dx, dy); ctx.moveTo(sx + dotR, sy); ctx.arc(sx, sy, dotR, 0, Math.PI * 2) }
        any = true
      }
      if (!any) continue
      ctx.globalAlpha = a * (pass ? 1 : sel ? 0.3 : 0.7)
      ctx.fillStyle = pass ? (dark ? '#ffffff' : '#111111') : mix(col[t.category], dark ? 0.6 : 0.62)
      ctx.fill()
    }
    ctx.restore()
  }
  ctx.globalAlpha = 1

  // ---- group links: only for the selected / hovered group ----
  for (const [a, b] of links) {
    const na = nodeById.get(a), nb = nodeById.get(b)
    if (!na || !nb) continue
    const on = sel === a || sel === b || hov === a || hov === b
    if (!on) continue
    const [x0, y0] = S(na.x, na.y), [x1, y1] = S(nb.x, nb.y)
    ctx.globalAlpha = 0.85
    ctx.strokeStyle = ink
    ctx.lineWidth = 1.2
    ctx.setLineDash([4, 3])
    ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke()
    ctx.setLineDash([])
  }
  ctx.globalAlpha = 1

  // ---- interests: a marker on the map (size = days watched); the label carries the name ----
  for (const n of nodes) {
    const a = A(n.category)
    if (a < 0.01) continue
    const i = byId.get(n.interest_id)!
    const st = interestState(i)
    const [sx, sy] = S(n.x, n.y)
    if (sx < -60 || sy < -60 || sx > w + 60 || sy > h + 60) continue
    const r = Math.max(3, nodeR(n.r, tr.k) * 0.5)
    const dim = sel !== null && !focusSet.has(n.interest_id)
    ctx.globalAlpha = a * (dim ? 0.35 : 1)
    const deep = mix(col[n.category], 0.45, '#000000')
    if (lit.has(n.interest_id)) { // used by a live recommendation now
      ctx.strokeStyle = SIGNAL; ctx.lineWidth = 3
      ctx.beginPath(); ctx.arc(sx, sy, r + 6, 0, Math.PI * 2); ctx.stroke()
    }
    ctx.beginPath(); ctx.arc(sx, sy, r, 0, Math.PI * 2)
    ctx.fillStyle = st === 'confirmed' ? deep : usableNow(i, s.min) ? '#ffffff' : withAlpha('#ffffff', 0.55)
    ctx.fill()
    ctx.lineWidth = i.includes?.length ? 2.6 : 1.6
    ctx.strokeStyle = deep
    if (st === 'unsure') ctx.setLineDash([2, 2])
    ctx.stroke()
    ctx.setLineDash([])
    if (n.interest_id === sel || n.interest_id === hov) { // the pointer ring
      ctx.strokeStyle = n.interest_id === sel ? SIGNAL : ink
      ctx.lineWidth = 1.6
      ctx.beginPath(); ctx.arc(sx, sy, r + 10, 0, Math.PI * 2); ctx.stroke()
    }
  }
  ctx.globalAlpha = 1

  // ---- category names: the bold labels, near the top of their territory (kept inside the canvas) ----
  const narrow = w < 600
  const catBoxes: (Box & { ko: string; sub: string; cat: string })[] = []
  for (const t of terr) {
    if (A(t.category) < 0.01) continue
    const { ko, en } = parts(CATEGORY_LABEL[t.category])
    const sub = `${(en || CATEGORY_EN[t.category] || '')} · ${t.count}`
    ctx.font = `800 ${narrow ? 14 : 19}px ${col.font}`
    const kw = ctx.measureText(ko).width
    ctx.font = `600 ${narrow ? 9 : 10.5}px ${MONO}`
    const ew = ctx.measureText(sub).width
    const bw = Math.max(kw, ew) + 34, bh = narrow ? 38 : 46
    const c = s.territory?.raster.centre[t.category]
    const [cx, cy] = S(c ? c.x : t.x + t.w / 2, c ? c.y : t.y + t.h / 2)
    let x = cx - bw / 2, y = cy - bh / 2
    x = Math.max(6, Math.min(w - 6 - bw, x)); y = Math.max(6, Math.min(h - 6 - bh, y))
    catBoxes.push({ x, y, w: bw, h: bh, ko, sub, cat: t.category })
  }

  // ---- interest labels: a coloured square and the name on a translucent tag; bigger for more evidence ----
  const ranked = [...nodes].filter((n) => A(n.category) > 0.5).sort((a, b) => s.priority(b) - s.priority(a))
  const tier = new Map(ranked.map((n, k) => [n.interest_id, k < 6 ? 0 : k < 16 ? 1 : 2]))
  const fontOf = (id: string) => [`700 ${narrow ? 13 : 15}px ${col.font}`, `600 ${narrow ? 12 : 13}px ${col.font}`, `500 ${narrow ? 11 : 12}px ${col.font}`][tier.get(id) ?? 2]
  const cands = ranked.map((n) => {
    const i = byId.get(n.interest_id)!
    const name = i.canonical_name.length > 20 ? `${i.canonical_name.slice(0, 19)}…` : i.canonical_name
    ctx.font = fontOf(n.interest_id)
    const [sx, sy] = S(n.x, n.y)
    const hgt = [28, 24, 21][tier.get(n.interest_id) ?? 2]
    return { id: n.interest_id, name, sx, sy, r: Math.max(3, nodeR(n.r, tr.k) * 0.5) + 2, w: ctx.measureText(name).width + 26, h: hgt,
      priority: s.priority(n), forced: n.interest_id === sel || n.interest_id === hov || focusSet.has(n.interest_id) && !!sel }
  })
  const blockers = [...cands.map((c) => ({ sx: c.sx, sy: c.sy, r: c.r })),
    ...catBoxes.map((b) => ({ sx: b.x + b.w / 2, sy: b.y + b.h / 2, r: Math.max(b.w, b.h) / 2 }))]
  const placed = placeLabels(cands, labelBudget(tr.k, v.fitK, cands.length), { x: 4, y: 4, w: w - 8, h: h - 8 }, blockers)
  const candBy = new Map(cands.map((c) => [c.id, c]))
  for (const p of placed) {
    const c = candBy.get(p.id)!
    const n = nodeById.get(p.id)!
    const dim = sel !== null && !focusSet.has(p.id)
    ctx.globalAlpha = dim ? 0.5 : 1
    const { x, y, w: bw, h: bh } = p.box
    ctx.fillStyle = tag
    ctx.fillRect(x, y, bw, bh)
    if (p.id === sel) { ctx.strokeStyle = SIGNAL; ctx.lineWidth = 1.5; ctx.strokeRect(x + 0.75, y + 0.75, bw - 1.5, bh - 1.5) }
    const sq = bh > 24 ? 9 : 7
    ctx.fillStyle = col[n.category]
    ctx.fillRect(x + 8, y + (bh - sq) / 2, sq, sq)
    ctx.font = fontOf(p.id)
    ctx.textAlign = 'left'
    ctx.textBaseline = 'middle'
    ctx.fillStyle = ink
    ctx.fillText(c.name, x + 14 + sq, y + bh / 2 + 0.5)
  }
  // category names last, on top
  for (const b of catBoxes) {
    ctx.globalAlpha = A(b.cat)
    ctx.fillStyle = tag
    ctx.fillRect(b.x, b.y, b.w, b.h)
    ctx.fillStyle = col[b.cat]
    ctx.fillRect(b.x + 10, b.y + (narrow ? 10 : 12), narrow ? 9 : 11, narrow ? 9 : 11)
    ctx.textAlign = 'left'
    ctx.textBaseline = 'alphabetic'
    ctx.fillStyle = ink
    ctx.font = `800 ${narrow ? 14 : 19}px ${col.font}`
    ctx.fillText(b.ko, b.x + (narrow ? 25 : 28), b.y + (narrow ? 19 : 23))
    ctx.font = `600 ${narrow ? 9 : 10.5}px ${MONO}`
    ctx.fillStyle = col['--muted'] || '#555555'
    ctx.fillText(b.sub, b.x + (narrow ? 25 : 28), b.y + (narrow ? 32 : 38))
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
  ctx.fillStyle = col['--surface'] || '#ffffff'
  ctx.fillRect(0, 0, mw, mh)
  ctx.save(); ctx.translate(mt.x, mt.y); ctx.scale(mt.k, mt.k)
  const land = landImage(s, v, isDark(col['--surface'] || '#ffffff'))
  const r = s.territory?.raster
  if (land && r) ctx.drawImage(land, r.x0, r.y0, r.cols * r.cell, r.rows * r.cell)
  for (const n of s.nodes) {
    ctx.globalAlpha = v.alpha[n.category] ?? 1
    ctx.beginPath(); ctx.arc(n.x, n.y, Math.max(n.r * 0.4, 1.6 / mt.k), 0, Math.PI * 2)
    ctx.fillStyle = '#ffffff'; ctx.fill()
  }
  ctx.restore()
  ctx.globalAlpha = 1
  const [wx0, wy0] = toWorld(v.t, 0, 0)
  const [wx1, wy1] = toWorld(v.t, v.w, v.h)
  const x = wx0 * mt.k + mt.x, y = wy0 * mt.k + mt.y
  ctx.lineWidth = 2
  ctx.strokeStyle = col['--text'] || '#111111'
  ctx.strokeRect(x, y, (wx1 - wx0) * mt.k, (wy1 - wy0) * mt.k)
  return mt
}
