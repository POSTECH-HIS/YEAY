// Interest Universe, territory map (2026-11-20, after the user's reference picture of a research-paper atlas): the five
// categories are coloured territories that tile one landmass, each sized by how many interests it holds; inside a
// territory the interests keep the server's semantic arrangement (related ones stay together), and every speckle is
// one recorded play of one of the interest's evidence records, moved with its interest (never generated).
//
// Pure: takes the server's Universe and the interests, returns a Universe in the same shape (zoom, hit tests, labels
// and the minimap work unchanged) plus the territories for painting. Unit-tested.

import type { Category, Universe, UniverseNode, UniverseRecord, UserInterest } from '../api/client.ts'
import { CATEGORY_ORDER } from './view.ts'

export interface Rect { x: number; y: number; w: number; h: number }
export interface Territory extends Rect { category: Category; count: number }
export interface TerritoryMeta { territories: Territory[]; land: Rect; raster: LandRaster }

export const LAND: Rect = { x: 0, y: 0, w: 1000, h: 640 }

/** Squarified treemap (Bruls et al.): rectangles with areas proportional to the weights, as close to square as the
 *  container allows, filling it exactly. Items keep their input order inside each row. */
export function squarify<T>(items: { item: T; weight: number }[], rect: Rect): (Rect & { item: T })[] {
  const total = items.reduce((a, b) => a + b.weight, 0)
  if (!items.length || total <= 0) return []
  const scale = (rect.w * rect.h) / total
  const queue = [...items].sort((a, b) => b.weight - a.weight).map((i) => ({ item: i.item, area: i.weight * scale }))
  const out: (Rect & { item: T })[] = []
  let { x, y, w, h } = rect
  const worst = (row: number[], side: number) => {
    const s = row.reduce((a, b) => a + b, 0)
    return Math.max(...row.map((a) => Math.max((side * side * a) / (s * s), (s * s) / (side * side * a))))
  }
  while (queue.length) {
    const side = Math.min(w, h)
    const row = [queue.shift()!]
    while (queue.length && worst([...row, queue[0]].map((r) => r.area), side) <= worst(row.map((r) => r.area), side)) row.push(queue.shift()!)
    const sum = row.reduce((a, b) => a + b.area, 0)
    if (w >= h) { // a column on the left
      const cw = sum / h
      let cy = y
      for (const r of row) { const rh = r.area / cw; out.push({ x, y: cy, w: cw, h: rh, item: r.item }); cy += rh }
      x += cw; w -= cw
    } else { // a row on top
      const rh = sum / w
      let cx = x
      for (const r of row) { const rw = r.area / rh; out.push({ x: cx, y, w: rw, h: rh, item: r.item }); cx += rw }
      y += rh; h -= rh
    }
  }
  return out
}

/** Pushes overlapping discs apart (a few relaxation steps), keeping each inside its rectangle's inner margin. */
function relax(pts: { x: number; y: number; r: number }[], box: Rect, gap: number) {
  for (let it = 0; it < 60; it++) {
    let moved = false
    for (let a = 0; a < pts.length; a++) for (let b = a + 1; b < pts.length; b++) {
      const p = pts[a], q = pts[b]
      const dx = q.x - p.x, dy = q.y - p.y
      const d = Math.hypot(dx, dy) || 0.01
      const need = p.r + q.r + gap
      if (d < need) {
        const push = (need - d) / 2, ux = dx / d, uy = dy / d
        p.x -= ux * push; p.y -= uy * push; q.x += ux * push; q.y += uy * push
        moved = true
      }
    }
    for (const p of pts) {
      p.x = Math.min(box.x + box.w - p.r, Math.max(box.x + p.r, p.x))
      p.y = Math.min(box.y + box.h - p.r, Math.max(box.y + p.r, p.y))
    }
    if (!moved) break
  }
}

export function territoryLayout(u: Universe, interests: UserInterest[]): { u: Universe; meta: TerritoryMeta } {
  const known = new Set(interests.map((i) => i.interest_id))
  const nodes = u.nodes.filter((n) => known.has(n.interest_id))
  const counts: Partial<Record<Category, number>> = {}
  for (const n of nodes) counts[n.category] = (counts[n.category] ?? 0) + 1
  const cats = CATEGORY_ORDER.filter((c) => counts[c])
  const tiles = squarify(cats.map((c) => ({ item: c, weight: Math.max(2, counts[c]!) })), LAND)
  const territories: Territory[] = tiles.map((t) => ({ x: t.x, y: t.y, w: t.w, h: t.h, category: t.item, count: counts[t.item] ?? 0 }))
  const placed = new Map<string, UniverseNode>()
  const shift = new Map<string, { ox: number; oy: number; nx: number; ny: number; f: number }>()
  for (const t of territories) {
    const mine = nodes.filter((n) => n.category === t.category)
    const x0 = Math.min(...mine.map((n) => n.x)), x1 = Math.max(...mine.map((n) => n.x))
    const y0 = Math.min(...mine.map((n) => n.y)), y1 = Math.max(...mine.map((n) => n.y))
    const pad = Math.min(t.w, t.h) * 0.16
    const inner: Rect = { x: t.x + pad, y: t.y + pad, w: Math.max(1, t.w - 2 * pad), h: Math.max(1, t.h - 2 * pad) }
    // the server's arrangement, stretched to the territory (keeps who sits next to whom)
    const sx = x1 > x0 ? inner.w / (x1 - x0) : 0, sy = y1 > y0 ? inner.h / (y1 - y0) : 0
    const f = Math.min(1, Math.max(0.35, Math.min(sx || 1, sy || 1))) // dot clouds scale with the stretch, never grow
    const pts = mine.map((n) => ({
      id: n.interest_id, ox: n.x, oy: n.y, r: n.r * 0.9,
      x: sx ? inner.x + (n.x - x0) * sx : inner.x + inner.w / 2,
      y: sy ? inner.y + (n.y - y0) * sy : inner.y + inner.h / 2,
    }))
    relax(pts, { x: t.x + 6, y: t.y + 6, w: t.w - 12, h: t.h - 12 }, 10)
    for (const p of pts) {
      const n = mine.find((m) => m.interest_id === p.id)!
      placed.set(p.id, { ...n, x: p.x, y: p.y })
      shift.set(p.id, { ox: p.ox, oy: p.oy, nx: p.x, ny: p.y, f })
    }
  }
  const records: UniverseRecord[] = []
  for (const r of u.records) {
    const s = shift.get(r.interest_id)
    if (!s) continue
    const mv = (x: number, y: number): [number, number] => [s.nx + (x - s.ox) * s.f, s.ny + (y - s.oy) * s.f]
    const [x, y] = mv(r.x, r.y)
    records.push({ ...r, x, y, spread: (r.spread ?? 0) * s.f, dots: r.dots.map(([dx, dy]) => mv(dx, dy)) })
  }
  const outNodes = [...placed.values()]
  const raster = rasterize(outNodes)
  const regions: Universe['regions'] = {} // each category's land extent: what the view is fitted to
  for (const [c, b] of Object.entries(raster.bounds) as [Category, Rect][]) regions[c] = [[[b.x, b.y], [b.x + b.w, b.y], [b.x + b.w, b.y + b.h], [b.x, b.y + b.h]]]
  return { u: { ...u, nodes: outNodes, records, regions, cores: {} }, meta: { territories, land: LAND, raster } }
}

// ---- the land raster: who owns each patch of the map ----
//
// Every cell of a fine grid belongs to the nearest interest within reach (a Voronoi tessellation of the interests), so
// categories become contiguous territories whose borders run between neighbouring interests of different categories.
// The coastline is organic: the reach varies smoothly (value noise) and the last stretch is dithered. Noise only shapes
// the coastline; it never adds or moves data.

export interface LandRaster {
  x0: number; y0: number; cell: number; cols: number; rows: number
  owner: Int16Array // node index, -1 = sea
  ids: string[] // node index -> interest id
  dither: Uint8Array // per-cell 0..255 for the paint texture
  centre: Partial<Record<Category, { x: number; y: number; top: number }>> // label anchor per category
  bounds: Partial<Record<Category, Rect>> // extent of each category's land (the map is fitted to these)
}

function hash(i: number, j: number): number {
  let h = (i * 374761393 + j * 668265263) ^ 0x5bd1e995
  h = Math.imul(h ^ (h >>> 13), 1274126177)
  return ((h ^ (h >>> 16)) >>> 0) / 4294967296
}

function valueNoise(x: number, y: number): number {
  const i = Math.floor(x), j = Math.floor(y), fx = x - i, fy = y - j
  const s = (t: number) => t * t * (3 - 2 * t)
  const a = hash(i, j), b = hash(i + 1, j), c = hash(i, j + 1), d = hash(i + 1, j + 1)
  return a + (b - a) * s(fx) + (c - a) * s(fy) + (a - b - c + d) * s(fx) * s(fy)
}

export function rasterize(nodes: UniverseNode[], cell = 3, reach = 92): LandRaster {
  const pad = reach * 1.3
  const xs = nodes.map((n) => n.x), ys = nodes.map((n) => n.y)
  const x0 = Math.min(...xs, 0) - pad, y0 = Math.min(...ys, 0) - pad
  const cols = Math.max(1, Math.ceil((Math.max(...xs, 1) + pad - x0) / cell))
  const rows = Math.max(1, Math.ceil((Math.max(...ys, 1) + pad - y0) / cell))
  const owner = new Int16Array(cols * rows).fill(-1)
  const dither = new Uint8Array(cols * rows)
  const sums: Partial<Record<Category, { x: number; y: number; n: number; top: number }>> = {}
  const ext: Partial<Record<Category, [number, number, number, number]>> = {}
  for (let j = 0; j < rows; j++) {
    for (let i = 0; i < cols; i++) {
      const wx = x0 + (i + 0.5) * cell, wy = y0 + (j + 0.5) * cell
      let best = -1, bd = Infinity
      for (let n = 0; n < nodes.length; n++) {
        const d = Math.hypot(nodes[n].x - wx, nodes[n].y - wy)
        if (d < bd) { bd = d; best = n }
      }
      const coast = reach * (0.78 + 0.34 * valueNoise(wx / 70, wy / 70))
      const fringe = reach * 0.22
      const k = j * cols + i
      dither[k] = Math.floor(hash(i, j) * 255)
      if (best < 0 || bd > coast + fringe) continue
      if (bd > coast && hash(i + 7, j + 3) > 1 - (bd - coast) / fringe) continue // dithered coastline
      owner[k] = best
      const c = nodes[best].category
      const s = (sums[c] ??= { x: 0, y: 0, n: 0, top: Infinity })
      s.x += wx; s.y += wy; s.n++; s.top = Math.min(s.top, wy)
      const e = (ext[c] ??= [wx, wy, wx, wy])
      e[0] = Math.min(e[0], wx); e[1] = Math.min(e[1], wy); e[2] = Math.max(e[2], wx); e[3] = Math.max(e[3], wy)
    }
  }
  const centre: LandRaster['centre'] = {}
  for (const [c, s] of Object.entries(sums) as [Category, { x: number; y: number; n: number; top: number }][]) {
    centre[c] = { x: s.x / s.n, y: s.y / s.n, top: s.top }
  }
  const bounds: LandRaster['bounds'] = {}
  for (const [c, e] of Object.entries(ext) as [Category, [number, number, number, number]][]) bounds[c] = { x: e[0], y: e[1], w: e[2] - e[0], h: e[3] - e[1] }
  return { x0, y0, cell, cols, rows, owner, ids: nodes.map((n) => n.interest_id), dither, centre, bounds }
}
