// Interest Universe, tile map (2026-11-20, after the user's reference picture of a research-paper atlas).
//
//   tile (category)       the five categories are tiles packed side by side; area = how much the person watched there
//   sub-tile (interest)   inside its category's tile, each interest gets a sub-tile; area = its recorded plays
//   dot                   one recorded play of one of the interest's evidence records (the server's dots: one per play,
//                         at most 160 per record), spread evenly over the interest's sub-tile; never generated
//
// Positions inside a sub-tile carry no meaning (the server's dot clouds were jitter around a record as well); the dot
// size follows the dot density, so a tile reads as one solid point cloud whatever the number of plays.
// Pure: returns a Universe in the same shape (zoom, labels and the minimap work unchanged) plus the tiles. Unit-tested.

import type { Category, Universe, UniverseData, UniverseNode, UniverseRecord, UserInterest } from '../api/client.ts'
import { CATEGORY_ORDER } from './view.ts'

export interface Rect { x: number; y: number; w: number; h: number }
export interface Tile extends Rect { category: Category; plays: number; count: number; dotR: number }
export interface Cell extends Rect { id: string; category: Category; plays: number }
export interface TileMeta { tiles: Tile[]; cells: Cell[] }

export const LAND: Rect = { x: 0, y: 0, w: 1000, h: 640 }
const MIN_WEIGHT = 6 // an interest with very few plays still gets a readable sub-tile
// areas grow slower than plays, so a category or interest with few plays stays readable (order and ranking unchanged)
const AREA_EXP = 0.6

/** Squarified treemap (Bruls et al.): rectangles with areas proportional to the weights, as close to square as the
 *  container allows, filling it exactly. */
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
    if (w >= h) {
      const cw = sum / h
      let cy = y
      for (const r of row) { const rh = r.area / cw; out.push({ x, y: cy, w: cw, h: rh, item: r.item }); cy += rh }
      x += cw; w -= cw
    } else {
      const rh = sum / w
      let cx = x
      for (const r of row) { const rw = r.area / rh; out.push({ x: cx, y, w: rw, h: rh, item: r.item }); cx += rw }
      y += rh; h -= rh
    }
  }
  return out
}

/** The n-th point of the R2 low-discrepancy sequence in [0,1)^2: an even fill without a grid pattern. */
export function r2(n: number): [number, number] {
  const g = 1.324717957244746
  return [(0.5 + n / g) % 1, (0.5 + n / (g * g)) % 1]
}

export function tileLayout(u: UniverseData, interests: UserInterest[]): { u: Universe; meta: TileMeta } {
  const known = new Set(interests.map((i) => i.interest_id))
  const nodes = u.nodes.filter((n) => known.has(n.interest_id)).map((n) => ({ ...n, x: 0, y: 0, r: 0 }))
  // `shown` comes from the server (tiles-v1); a server still running the layout version sends plays only
  const recs = u.records.filter((r) => known.has(r.interest_id)).map((r) => ({ ...r, shown: r.shown ?? Math.min(r.plays ?? r.days, 160) }))
  const plays = new Map<string, number>()
  for (const r of recs) plays.set(r.interest_id, (plays.get(r.interest_id) ?? 0) + r.shown)
  const weight = (id: string) => Math.pow(Math.max(MIN_WEIGHT, plays.get(id) ?? 0), AREA_EXP)
  const byCat = new Map<Category, UniverseNode[]>()
  for (const n of nodes) byCat.set(n.category, [...(byCat.get(n.category) ?? []), n])
  const cats = CATEGORY_ORDER.filter((c) => byCat.has(c))
  const tiles: Tile[] = squarify(cats.map((c) => ({ item: c, weight: byCat.get(c)!.reduce((a, n) => a + weight(n.interest_id), 0) })), LAND)
    .map((t) => {
      const p = byCat.get(t.item)!.reduce((a, n) => a + (plays.get(n.interest_id) ?? 0), 0)
      // dot radius from this tile's own dot spacing: its dots touch, so it reads as one point cloud
      return { x: t.x, y: t.y, w: t.w, h: t.h, category: t.item, count: byCat.get(t.item)!.length, plays: p,
        dotR: p ? Math.min(18, 0.5 * Math.sqrt((t.w * t.h) / p)) : 4 }
    })
  const cells: Cell[] = []
  const placed: UniverseNode[] = []
  for (const t of tiles) {
    const sub = squarify(byCat.get(t.category)!.map((n) => ({ item: n, weight: weight(n.interest_id) })), t)
    for (const c of sub) {
      cells.push({ x: c.x, y: c.y, w: c.w, h: c.h, id: c.item.interest_id, category: t.category, plays: plays.get(c.item.interest_id) ?? 0 })
      placed.push({ ...c.item, x: c.x + c.w / 2, y: c.y + c.h / 2, r: Math.min(c.w, c.h) / 2 })
    }
  }
  // dots: each interest's plays spread evenly over its sub-tile, a little past its edges so borders look dithered
  const cellOf = new Map(cells.map((c) => [c.id, c]))
  const seen = new Map<string, number>()
  const records: UniverseRecord[] = recs.map((r) => {
    const c = cellOf.get(r.interest_id)!
    const dots: [number, number][] = Array.from({ length: r.shown }, () => {
      const k = seen.get(r.interest_id) ?? 0
      seen.set(r.interest_id, k + 1)
      const [a, b] = r2(k + 1)
      const spill = 0.04
      return [c.x + (a * (1 + 2 * spill) - spill) * c.w, c.y + (b * (1 + 2 * spill) - spill) * c.h]
    })
    return { evidence_id: r.evidence_id, interest_id: r.interest_id, kind: r.kind, days: r.days, plays: r.plays, dots }
  })
  return { u: { revision: u.revision, nodes: placed, records, neighbours: u.neighbours }, meta: { tiles, cells } }
}

/** The interest whose sub-tile contains the world point (clicks and hover select by sub-tile). */
export function cellAt(cells: Cell[], wx: number, wy: number): Cell | null {
  return cells.find((c) => wx >= c.x && wx <= c.x + c.w && wy >= c.y && wy <= c.y + c.h) ?? null
}
