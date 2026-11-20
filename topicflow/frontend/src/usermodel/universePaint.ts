// Interest Universe: canvas painting (no React). The component owns data, view state and input; these functions turn
// one snapshot of that state into pixels: the territory map (2026-11-20, see territory.ts) and the minimap.
// Geometry helpers live in universe.ts.

import type { Category, Universe, UniverseNode, UserInterest } from '../api/client.ts'
import { parts } from '../i18n.ts'
import type { TileMeta } from './territory.ts'
import { CATEGORY_LABEL, interestState, usableNow } from './view.ts'
import { fit, toWorld, type Box, type PlacedLabel, type Transform } from './universe.ts'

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
  territory?: TileMeta // the tiles and sub-tiles (usermodel/territory.ts)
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

/** Paints the main view; returns the labels it placed (for clicks on a label). */
export function paintUniverse(ctx: CanvasRenderingContext2D, dpr: number, s: Scene, v: View): PlacedLabel[] {
  const { u, nodeById, byId, links } = s
  const { t: tr, w, h, selected: sel, hovered: hov, colors: col } = v
  const meta = s.territory
  const dark = isDark(col['--surface'] || '#ffffff')
  const surface = col['--surface'] || '#ffffff'
  const ink = col['--text'] || '#111111'
  const tag = dark ? 'rgba(14, 14, 16, 0.72)' : 'rgba(255, 255, 255, 0.72)'
  const A = (cat: string) => v.alpha[cat] ?? 1
  const S = (x: number, y: number): [number, number] => [x * tr.k + tr.x, y * tr.k + tr.y]
  const lit = new Set(v.highlight)
  const group = new Set<string>()
  if (sel) { group.add(sel); for (const [a, b] of links) { if (a === sel) group.add(b); if (b === sel) group.add(a) } }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, w, h)
  ctx.fillStyle = surface
  ctx.fillRect(0, 0, w, h)
  if (!meta) return []

  // ---- the point cloud: every dot is one recorded play, coloured by category with a little grain ----
  const shades = [-0.16, 0, 0.14, 0.26] // darker / base / lighter: grain like a printed dot screen
  for (const t of meta.tiles) {
    const a = A(t.category)
    if (a < 0.01) continue
    // dots keep about their size on screen while zooming (they grow slowly), so zooming in separates them
    const r = Math.max(1, Math.min(9, t.dotR * v.fitK * Math.pow(tr.k / Math.max(v.fitK, 1e-6), 0.3)))
    const paths = shades.map(() => new Path2D())
    const faint = new Path2D() // interests with thin evidence (not used for suggestions until confirmed)
    const strong = new Path2D()
    let anyStrong = false
    for (const rec of u.records) {
      const n = nodeById.get(rec.interest_id)
      if (!n || n.category !== t.category) continue
      const on = rec.interest_id === sel || rec.interest_id === hov
      const i = byId.get(rec.interest_id)
      const thin = !!i && !usableNow(i, s.min)
      rec.dots.forEach(([dx, dy], k) => {
        const [x, y] = S(dx, dy)
        if (x < -r || y < -r || x > w + r || y > h + r) return
        const p = on ? strong : thin ? faint : paths[Math.imul(k + 1, 2654435761) >>> 30] // grain: a fixed shade per dot
        p.moveTo(x + r, y); p.arc(x, y, r, 0, Math.PI * 2)
        if (on) anyStrong = true
      })
    }
    const base = col[t.category] || '#8888ff'
    shades.forEach((sh, n) => {
      ctx.globalAlpha = a * (sel ? 0.45 : 0.92)
      ctx.fillStyle = sh < 0 ? mix(base, -sh, '#000000') : mix(base, sh)
      ctx.fill(paths[n])
    })
    ctx.globalAlpha = a * (sel ? 0.35 : 0.85)
    ctx.fillStyle = mix(base, 0.3)
    ctx.fill(faint)
    if (anyStrong) { ctx.globalAlpha = a; ctx.fillStyle = mix(base, 0.35, '#000000'); ctx.fill(strong) }
  }
  ctx.globalAlpha = 1

  // ---- groups ('K-pop': its records are drawn under its members, so the tile has no dots of its own): hatched ----
  const owned = new Set(u.records.filter((r) => r.dots.length).map((r) => r.interest_id))
  for (const c of meta.cells) {
    if (owned.has(c.id) || A(c.category) < 0.01) continue
    const [x, y] = S(c.x, c.y)
    const cw = c.w * tr.k, chh = c.h * tr.k
    const base = col[c.category] || '#8888ff'
    ctx.save()
    ctx.globalAlpha = A(c.category) * (sel && !group.has(c.id) ? 0.4 : 1)
    ctx.fillStyle = mix(base, dark ? 0.55 : 0.8)
    ctx.fillRect(x + 1, y + 1, cw - 2, chh - 2)
    ctx.beginPath(); ctx.rect(x + 1, y + 1, cw - 2, chh - 2); ctx.clip()
    ctx.strokeStyle = base
    ctx.lineWidth = 1.2
    ctx.beginPath()
    for (let d = -chh; d < cw; d += 9) { ctx.moveTo(x + d, y + chh); ctx.lineTo(x + d + chh, y) }
    ctx.stroke()
    ctx.restore()
  }
  ctx.globalAlpha = 1

  // ---- outlines: the selected / hovered interest, its group, and interests a live suggestion uses ----
  for (const c of meta.cells) {
    const on = c.id === sel ? 2.5 : c.id === hov ? 1.5 : group.has(c.id) ? 1.2 : 0
    const live = lit.has(c.id)
    if (!on && !live) continue
    const [x, y] = S(c.x, c.y)
    ctx.strokeStyle = live && !on ? SIGNAL : c.id === sel ? SIGNAL : ink
    ctx.lineWidth = live && !on ? 3 : on
    if (group.has(c.id) && c.id !== sel) ctx.setLineDash([5, 4])
    ctx.strokeRect(x, y, c.w * tr.k, c.h * tr.k)
    ctx.setLineDash([])
  }

  // ---- category names: bold, in the top-left corner of their tile ----
  const narrow = w < 600
  const boxes: Box[] = []
  for (const t of meta.tiles) {
    if (A(t.category) < 0.01) continue
    const { ko, en } = parts(CATEGORY_LABEL[t.category])
    const sub = `${en || CATEGORY_EN[t.category] || ''} · ${t.count}`
    const fk = narrow ? 14 : 19, fe = narrow ? 9.5 : 11
    ctx.font = `800 ${fk}px ${col.font}`
    const kw = ctx.measureText(ko).width
    ctx.font = `600 ${fe}px ${MONO}`
    const ew = ctx.measureText(sub).width
    const bw = Math.max(kw, ew) + 34, bh = fk + fe + 16
    const [tx, ty] = S(t.x, t.y)
    // kept clear of the search box (top left) and the totals (top right)
    const x = Math.max(6, Math.min(w - 6 - bw, tx + 10)), y = Math.max(narrow ? 108 : 70, Math.min(h - 6 - bh, ty + 10))
    ctx.globalAlpha = A(t.category)
    ctx.fillStyle = tag
    ctx.fillRect(x, y, bw, bh)
    ctx.fillStyle = col[t.category]
    ctx.fillRect(x + 10, y + 9, narrow ? 9 : 11, narrow ? 9 : 11)
    ctx.textAlign = 'left'
    ctx.textBaseline = 'alphabetic'
    ctx.fillStyle = ink
    ctx.font = `800 ${fk}px ${col.font}`
    ctx.fillText(ko, x + (narrow ? 25 : 28), y + fk + 3)
    ctx.font = `600 ${fe}px ${MONO}`
    ctx.fillStyle = col['--muted'] || '#555555'
    ctx.fillText(sub, x + (narrow ? 25 : 28), y + fk + fe + 8)
    boxes.push({ x, y, w: bw, h: bh })
  }
  ctx.globalAlpha = 1

  // ---- interest names: centred in their sub-tile when they fit; bigger tile, bigger name ----
  const placed: PlacedLabel[] = []
  const order = [...meta.cells].sort((a, b) => Number(b.id === sel || b.id === hov) - Number(a.id === sel || a.id === hov) || b.plays - a.plays)
  for (const c of order) {
    if (A(c.category) < 0.5) continue
    const i = byId.get(c.id)
    if (!i) continue
    const forced = c.id === sel || c.id === hov
    const cw = c.w * tr.k, chh = c.h * tr.k
    const size = Math.max(11, Math.min(narrow ? 15 : 18, Math.sqrt(cw * chh) / 9))
    const base = i.canonical_name.length > 22 ? `${i.canonical_name.slice(0, 21)}…` : i.canonical_name
    const name = interestState(i) === 'confirmed' ? `✓ ${base}` : base // the person said 맞아요
    ctx.font = `${size >= 14 ? 700 : 600} ${size}px ${col.font}`
    const lw = ctx.measureText(name).width + 24, lh = size + 10
    if (!forced && (lw > cw - 6 || lh > chh - 6)) continue
    const [cx, cy] = S(c.x + c.w / 2, c.y + c.h / 2)
    const box = { x: cx - lw / 2, y: cy - lh / 2, w: lw, h: lh }
    if (!forced && [...boxes, ...placed.map((p) => p.box)].some((b) => b.x < box.x + box.w && box.x < b.x + b.w && b.y < box.y + box.h && box.y < b.y + b.h)) continue
    if (box.x + box.w < 0 || box.y + box.h < 0 || box.x > w || box.y > h) continue
    ctx.globalAlpha = sel && !group.has(c.id) ? 0.55 : 1
    ctx.fillStyle = tag
    ctx.fillRect(box.x, box.y, box.w, box.h)
    ctx.fillStyle = col[c.category]
    ctx.fillRect(box.x + 8, box.y + (lh - 8) / 2, 8, 8)
    ctx.fillStyle = ink
    ctx.textAlign = 'left'
    ctx.textBaseline = 'middle'
    ctx.fillText(name, box.x + 20, box.y + lh / 2 + 0.5)
    placed.push({ id: c.id, box, side: 'right' })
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
  for (const c of s.territory?.cells ?? []) {
    ctx.globalAlpha = v.alpha[c.category] ?? 1
    ctx.fillStyle = col[c.category]
    ctx.fillRect(c.x, c.y, c.w, c.h)
    ctx.strokeStyle = col['--surface'] || '#ffffff'
    ctx.lineWidth = 1.5 / mt.k
    ctx.strokeRect(c.x, c.y, c.w, c.h)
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
