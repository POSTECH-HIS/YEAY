// Interest Universe: canvas painting (no React). The component owns data, view state and input; these functions turn
// one snapshot of that state into pixels: the main view (regions, roll-up links, evidence dots, nodes, category titles,
// labels) and the minimap. Geometry helpers live in universe.ts.

import type { Category, Universe, UniverseNode, UserInterest } from '../api/client.ts'
import { parts } from '../i18n.ts'
import type { OrbitMeta } from './orbit.ts'
import { CATEGORY_LABEL, CATEGORY_ORDER, interestState, usableNow } from './view.ts'

// English region names, used when the category label carries no English of its own
const CATEGORY_EN: Record<string, string> = {
  hobbies_activities: 'Hobbies & activities', entertainment_media: 'Entertainment & media', learning: 'Learning',
  cultural: 'Cultural affinities', lifestyle: 'Lifestyle',
}
import {
  fit, labelBudget, nodeR, placeLabels, toWorld, withAlpha, type Box, type PlacedLabel, type Transform,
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
  orbit?: OrbitMeta // the orbit chart's sectors / rings / satellites (usermodel/orbit.ts)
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

const BAND_TEXT: [string, string][] = [['맞아요', 'CONFIRMED'], ['추천에 쓰임', 'IN USE'], ['근거 적음', 'THIN EVIDENCE']]
const KIND_EN: Record<string, string> = { channel: 'channel', video: 'video', artist: 'artist', liked: 'liked', saved: 'playlist', subscription: 'subscription' }

/** The direction around the chart farthest from every star (ring names go there); ties prefer the upper left. */
export function clearestAngle(starAngles: number[]): number {
  let best = Math.PI * 1.25, bestGap = -1
  for (let d = 0; d < 360; d += 3) {
    const a = (d * Math.PI) / 180
    let gap = Math.PI
    for (const s of starAngles) { const x = Math.abs(((a - s + Math.PI * 3) % (Math.PI * 2)) - Math.PI); if (x < gap) gap = x }
    const pref = -Math.abs(((a - Math.PI * 1.25 + Math.PI * 3) % (Math.PI * 2)) - Math.PI) * 0.01
    if (gap + pref > bestGap) { bestGap = gap + pref; best = a }
  }
  return best
}

/** Paints the main view; returns the labels it placed (for clicks on a label). */
export function paintUniverse(ctx: CanvasRenderingContext2D, dpr: number, s: Scene, v: View): PlacedLabel[] {
  const { nodes, nodeById, byId, links } = s
  const { t: tr, w, h, selected: sel, hovered: hov, colors: col } = v
  const meta = s.orbit
  const focusSet = new Set<string>()
  if (sel) { focusSet.add(sel); for (const [a, b] of links) { if (a === sel) focusSet.add(b); if (b === sel) focusSet.add(a) } }
  const lit = new Set(v.highlight)
  const glow: Record<string, string> = {}
  for (const cat of CATEGORY_ORDER) glow[cat] = lighten(col[cat] || '#8899ff', 0.38)
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, w, h)
  paintSky(ctx, w, h, tr)
  const A = (cat: string) => v.alpha[cat] ?? 1
  const S = (x: number, y: number): [number, number] => [x * tr.k + tr.x, y * tr.k + tr.y]
  const [ox, oy] = S(0, 0)
  const rings = meta?.rings ?? []

  // ---- the chart: sectors (category), rings (how sure), the person at the centre ----
  if (meta) {
    for (const sec of meta.sectors) {
      const a = A(sec.category)
      if (a < 0.01) continue
      const c = col[sec.category]
      // sector: a faint fan, brighter toward the person
      const g = ctx.createRadialGradient(ox, oy, rings[0] * tr.k, ox, oy, rings[3] * tr.k)
      g.addColorStop(0, withAlpha(glow[sec.category], sec.count ? 0.16 : 0.05))
      g.addColorStop(1, withAlpha(c, sec.count ? 0.03 : 0.01))
      ctx.globalAlpha = a
      ctx.fillStyle = g
      ctx.beginPath()
      ctx.arc(ox, oy, rings[3] * tr.k, sec.a0, sec.a1)
      ctx.arc(ox, oy, rings[0] * tr.k, sec.a1, sec.a0, true)
      ctx.closePath()
      ctx.fill()
      // its edges: two radial hairlines
      ctx.strokeStyle = withAlpha(glow[sec.category], 0.35)
      ctx.lineWidth = 1
      ctx.beginPath()
      for (const ang of [sec.a0, sec.a1]) {
        ctx.moveTo(ox + Math.cos(ang) * rings[0] * tr.k, oy + Math.sin(ang) * rings[0] * tr.k)
        ctx.lineTo(ox + Math.cos(ang) * rings[3] * tr.k, oy + Math.sin(ang) * rings[3] * tr.k)
      }
      ctx.stroke()
    }
    ctx.globalAlpha = 1
    // ring boundaries: dashed circles
    ctx.strokeStyle = 'rgba(200, 210, 255, 0.22)'
    ctx.lineWidth = 1
    for (const [n, r] of rings.entries()) {
      ctx.setLineDash(n === 3 ? [] : [3, 6])
      ctx.beginPath(); ctx.arc(ox, oy, r * tr.k, 0, Math.PI * 2); ctx.stroke()
    }
    ctx.setLineDash([])
    // the person
    const core = ctx.createRadialGradient(ox, oy, 0, ox, oy, rings[0] * tr.k)
    core.addColorStop(0, 'rgba(255, 140, 90, 0.35)')
    core.addColorStop(1, 'rgba(255, 90, 42, 0.02)')
    ctx.fillStyle = core
    ctx.beginPath(); ctx.arc(ox, oy, rings[0] * tr.k, 0, Math.PI * 2); ctx.fill()
    ctx.fillStyle = '#ff5a2a'
    ctx.beginPath(); ctx.arc(ox, oy, 5, 0, Math.PI * 2); ctx.fill()
    if (rings[0] * tr.k > 34) {
      ctx.textAlign = 'center'
      ctx.fillStyle = INK
      ctx.font = `700 12px ${col.font}`
      ctx.textBaseline = 'alphabetic'
      ctx.fillText('이 사람', ox, oy + 22)
      ctx.font = `600 8.5px ${MONO}`
      ctx.fillStyle = 'rgba(255, 140, 100, 0.9)'
      ctx.fillText('THIS PERSON', ox, oy + 33)
    }
    // ring names, along the middle of the emptiest sector (where they cover no star)
    const ang = clearestAngle(nodes.map((n) => Math.atan2(n.y, n.x)))
    ctx.textAlign = 'center'
    for (const [n, [ko, en]] of BAND_TEXT.entries()) {
      const r = ((rings[n] + rings[n + 1]) / 2) * tr.k
      if ((rings[n + 1] - rings[n]) * tr.k < 52) continue // small charts: the legend says what the rings mean
      const lx = ox + Math.cos(ang) * r
      const y = oy + Math.sin(ang) * r
      ctx.font = `700 11px ${col.font}`
      const wKo = ctx.measureText(ko).width
      ctx.fillStyle = 'rgba(4, 5, 10, 0.86)'
      ctx.fillRect(lx - Math.max(wKo, en.length * 5.6) / 2 - 6, y - 13, Math.max(wKo, en.length * 5.6) + 12, 26)
      ctx.fillStyle = INK
      ctx.textBaseline = 'alphabetic'
      ctx.fillText(ko, lx, y - 1)
      ctx.font = `600 8px ${MONO}`
      ctx.fillStyle = INK_DIM
      ctx.fillText(en, lx, y + 9)
    }
  }

  // ---- group links: a constellation line from a group to each member ----
  ctx.globalCompositeOperation = 'lighter'
  for (const [a, b] of links) {
    const na = nodeById.get(a), nb = nodeById.get(b)
    if (!na || !nb) continue
    const on = sel === a || sel === b || hov === a || hov === b
    const fade = Math.min(A(na.category), A(nb.category))
    if (fade < 0.01) continue
    ctx.globalAlpha = fade * (on ? 0.9 : sel ? 0.03 : 0.06)
    ctx.strokeStyle = glow[na.category]
    ctx.lineWidth = on ? 1.4 : 0.8
    const [x0, y0] = S(na.x, na.y), [x1, y1] = S(nb.x, nb.y)
    ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke()
  }
  ctx.globalCompositeOperation = 'source-over'
  ctx.globalAlpha = 1

  // ---- stars and their satellites (one per evidence record) ----
  for (const n of nodes) {
    const a = A(n.category)
    if (a < 0.01) continue
    const i = byId.get(n.interest_id)!
    const st = interestState(i)
    const [sx, sy] = S(n.x, n.y)
    if (sx < -80 || sy < -80 || sx > w + 80 || sy > h + 80) continue
    const r = nodeR(n.r, tr.k)
    const dim = sel !== null && !focusSet.has(n.interest_id)
    const usable = usableNow(i, s.min)
    const bright = st === 'confirmed' ? 1 : usable ? 0.8 : 0.45
    const c = glow[n.category]
    const on = n.interest_id === sel || n.interest_id === hov
    ctx.globalAlpha = a * (dim ? 0.28 : 1)
    ctx.globalCompositeOperation = 'lighter'
    const halo = ctx.createRadialGradient(sx, sy, r * 0.2, sx, sy, r * 3)
    halo.addColorStop(0, withAlpha(c, 0.5 * bright))
    halo.addColorStop(0.5, withAlpha(c, 0.1 * bright))
    halo.addColorStop(1, withAlpha(c, 0))
    ctx.fillStyle = halo
    ctx.beginPath(); ctx.arc(sx, sy, r * 3, 0, Math.PI * 2); ctx.fill()
    if (lit.has(n.interest_id)) { // used by a live recommendation now
      const live = ctx.createRadialGradient(sx, sy, r, sx, sy, r + 22)
      live.addColorStop(0, withAlpha('#ff5a2a', 0.55))
      live.addColorStop(1, withAlpha('#ff5a2a', 0))
      ctx.fillStyle = live
      ctx.beginPath(); ctx.arc(sx, sy, r + 22, 0, Math.PI * 2); ctx.fill()
    }
    ctx.globalCompositeOperation = 'source-over'
    // satellites: one small moon per evidence record, on a thin orbit
    const kinds = s.orbit?.records[n.interest_id]
    const m: number = kinds ? Object.values(kinds).reduce<number>((x, y) => x + (y ?? 0), 0) : 0
    if (m > 0) {
      const orbitR = r + 6 + Math.min(6, m * 0.4)
      ctx.strokeStyle = withAlpha(c, on ? 0.6 : 0.22)
      ctx.lineWidth = 0.8
      ctx.beginPath(); ctx.arc(sx, sy, orbitR, 0, Math.PI * 2); ctx.stroke()
      ctx.fillStyle = on ? '#ffffff' : withAlpha(c, 0.9)
      const shown = Math.min(m, 24)
      for (let k = 0; k < shown; k++) {
        const ang = -Math.PI / 2 + (k / shown) * Math.PI * 2
        ctx.beginPath(); ctx.arc(sx + Math.cos(ang) * orbitR, sy + Math.sin(ang) * orbitR, on ? 2 : 1.5, 0, Math.PI * 2); ctx.fill()
      }
    }
    // body
    const body = ctx.createRadialGradient(sx - r * 0.25, sy - r * 0.25, 0, sx, sy, r)
    body.addColorStop(0, withAlpha('#ffffff', 0.95 * bright + 0.05))
    body.addColorStop(0.55, withAlpha(c, 0.85 * bright + 0.1))
    body.addColorStop(1, withAlpha(col[n.category] || c, 0.6 * bright + 0.1))
    ctx.fillStyle = body
    ctx.beginPath(); ctx.arc(sx, sy, r, 0, Math.PI * 2); ctx.fill()
    if (i.includes?.length) { // a group: a ring inside the star
      ctx.strokeStyle = 'rgba(4, 5, 10, 0.7)'; ctx.lineWidth = 1.4
      ctx.beginPath(); ctx.arc(sx, sy, r * 0.55, 0, Math.PI * 2); ctx.stroke()
    }
    if (st === 'confirmed') { // a four-point flare: the person said 맞아요
      ctx.strokeStyle = withAlpha('#ffffff', 0.8)
      ctx.lineWidth = 1
      const f = r * 2.2
      ctx.beginPath(); ctx.moveTo(sx - f, sy); ctx.lineTo(sx + f, sy); ctx.moveTo(sx, sy - f); ctx.lineTo(sx, sy + f); ctx.stroke()
    }
    if (st === 'unsure') {
      ctx.setLineDash([2, 3]); ctx.strokeStyle = withAlpha('#ffffff', 0.6); ctx.lineWidth = 1
      ctx.beginPath(); ctx.arc(sx, sy, r + 2.5, 0, Math.PI * 2); ctx.stroke(); ctx.setLineDash([])
    }
    if (on) { // a reticle
      const q = r + 14, k = 5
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

  // ---- sector titles on the outer rim: Korean, then English and the count in mono; kept inside the canvas ----
  const narrow = w < 600
  const titleBoxes: { x: number; y: number; w: number; h: number; ko: string; sub: string; cat: string; dim: boolean }[] = []
  if (meta) {
    for (const sec of meta.sectors) {
      if (A(sec.category) < 0.01) continue
      const mid = (sec.a0 + sec.a1) / 2
      const rr = rings[3] * tr.k + 14
      const { ko, en } = parts(CATEGORY_LABEL[sec.category])
      const sub = narrow ? String(sec.count).padStart(2, '0') : `${(en || CATEGORY_EN[sec.category] || '').toUpperCase()} · ${String(sec.count).padStart(2, '0')}`
      ctx.font = `800 ${narrow ? 12 : 14}px ${col.font}`
      const kw = ctx.measureText(ko).width
      ctx.font = `600 9px ${MONO}`
      const bw = Math.max(kw, ctx.measureText(sub).width), bh = 28
      const cos = Math.cos(mid), sin = Math.sin(mid)
      let x = ox + cos * rr - (Math.abs(cos) < 0.25 ? bw / 2 : cos > 0 ? 0 : bw)
      let y = oy + sin * rr - (sin < -0.25 ? bh : sin > 0.25 ? 0 : bh / 2)
      x = Math.max(8, Math.min(w - 8 - bw, x))
      y = Math.max(8, Math.min(h - 8 - bh, y))
      titleBoxes.push({ x, y, w: bw, h: bh, ko, sub, cat: sec.category, dim: !sec.count })
    }
  }

  // ---- labels: dark glass tags with the category tick, placed without overlaps; density follows the zoom ----
  const strongFont = `600 12.5px ${col.font}`
  const weakFont = `500 11.5px ${col.font}`
  const ranked = [...nodes].filter((n) => A(n.category) > 0.5).sort((a, b) => s.priority(b) - s.priority(a))
  const top = new Set(ranked.slice(0, 6).map((n) => n.interest_id))
  const cands = ranked.map((n) => {
    const i = byId.get(n.interest_id)!
    const name = i.canonical_name.length > 18 ? `${i.canonical_name.slice(0, 17)}…` : i.canonical_name
    ctx.font = top.has(n.interest_id) ? strongFont : weakFont
    const r = nodeR(n.r, tr.k) + 8 // keep clear of the satellites
    const [sx, sy] = S(n.x, n.y)
    return { id: n.interest_id, name, sx, sy, r, w: ctx.measureText(name).width + 22, h: top.has(n.interest_id) ? 23 : 20,
      priority: s.priority(n), forced: n.interest_id === sel || n.interest_id === hov || focusSet.has(n.interest_id) && !!sel }
  })
  const viewport: Box = { x: 4, y: 4, w: w - 8, h: h - 8 }
  const blockers = [...cands.map((c) => ({ sx: c.sx, sy: c.sy, r: c.r })),
    ...titleBoxes.map((b) => ({ sx: b.x + b.w / 2, sy: b.y + b.h / 2, r: Math.max(b.w, b.h) / 2 + 2 }))]
  const placed = placeLabels(cands, labelBudget(tr.k, v.fitK, cands.length), viewport, blockers)
  const candBy = new Map(cands.map((c) => [c.id, c]))
  for (const p of placed) {
    const c = candBy.get(p.id)!
    const n = nodeById.get(p.id)!
    const dim = sel !== null && !focusSet.has(p.id)
    ctx.globalAlpha = dim ? 0.4 : 1
    const { x, y, w: bw, h: bh } = p.box
    ctx.fillStyle = 'rgba(8, 11, 22, 0.82)'
    ctx.fillRect(x, y, bw, bh)
    ctx.fillStyle = p.id === sel ? '#ff5a2a' : glow[n.category]
    ctx.fillRect(x, y, 2, bh)
    if (p.id === sel) { ctx.strokeStyle = '#ff5a2a'; ctx.lineWidth = 1; ctx.strokeRect(x + 0.5, y + 0.5, bw - 1, bh - 1) }
    ctx.font = top.has(p.id) ? strongFont : weakFont
    ctx.textAlign = 'left'
    ctx.textBaseline = 'middle'
    ctx.fillStyle = dim ? INK_DIM : INK
    ctx.fillText(c.name, x + 11, y + bh / 2 + 0.5)
  }
  for (const b of titleBoxes) {
    ctx.globalAlpha = A(b.cat) * (b.dim ? 0.55 : 1)
    ctx.textAlign = 'left'
    ctx.textBaseline = 'alphabetic'
    ctx.font = `800 ${narrow ? 12 : 14}px ${col.font}`
    ctx.fillStyle = INK
    ctx.fillText(b.ko, b.x, b.y + 13)
    ctx.font = `600 9px ${MONO}`
    ctx.fillStyle = glow[b.cat]
    ctx.fillText(b.sub, b.x, b.y + 25)
  }
  ctx.globalAlpha = 1
  return placed
}

/** "채널 3 · 영상 2" / "3 channels · 2 videos" for an interest's evidence records (the satellites). */
export function satelliteText(kinds: Partial<Record<string, number>> | undefined, labels: Record<string, string>): { ko: string; en: string } {
  const e = Object.entries(kinds ?? {}).filter(([, n]) => n)
  return {
    ko: e.map(([k, n]) => `${parts(labels[k] ?? k).ko} ${n}`).join(' · '),
    en: e.map(([k, n]) => `${n} ${KIND_EN[k] ?? k}${n === 1 ? '' : k === 'video' || k === 'channel' || k === 'artist' ? 's' : ''}`).join(' · '),
  }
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
