// Interest Universe, orbit layout (2026-11-20): a chart around the person instead of density blobs.
//
//   angle            = category (five fixed sectors; an empty category keeps a thin sector, so "none" is visible)
//   distance         = how sure the interest is the person's: inner ring 맞아요 (confirmed), middle ring used for
//                      suggestions, outer ring thin evidence (shown, not used until confirmed)
//   order in a ring  = the server's semantic layout (interests that sit together there sit together here)
//   star size        = the server's node size (days watched)
//   satellites       = the interest's evidence records, one each (painted around the star)
//
// Pure: takes the server's Universe and the interests, returns a Universe in the same shape (so zoom, hit tests,
// labels and the minimap work unchanged) plus the chart's sectors and rings for painting. Unit-tested.

import type { Category, Universe, UniverseNode, UniverseRecord, UserInterest } from '../api/client.ts'
import { CATEGORY_ORDER, interestState, usableNow } from './view.ts'

export type Band = 0 | 1 | 2
export interface Sector { category: Category; a0: number; a1: number; count: number }
export interface OrbitMeta {
  sectors: Sector[]
  rings: number[] // band edges: [core, confirmed | used, used | thin, outer]
  records: Record<string, Partial<Record<string, number>>> // interest -> record kind -> count
}

export const RINGS = [70, 200, 340, 470]
const GAP = 0.07 // radians between sectors

export function bandOf(i: UserInterest, min: number): Band {
  if (interestState(i) === 'confirmed') return 0
  return usableNow(i, min) ? 1 : 2
}

/** Sector spans: weight grows slower than the count (a 34-interest category does not swallow the chart), and an
 *  empty category keeps a sliver. Starts at the top, clockwise. */
export function sectors(counts: Partial<Record<Category, number>>): Sector[] {
  const w = CATEGORY_ORDER.map((c) => Math.max(0.55, Math.pow(counts[c] ?? 0, 0.6)))
  const total = w.reduce((a, b) => a + b, 0)
  const free = Math.PI * 2 - GAP * CATEGORY_ORDER.length
  let a = -Math.PI / 2 + GAP / 2
  return CATEGORY_ORDER.map((c, n) => {
    const span = (free * w[n]) / total
    const s = { category: c, a0: a, a1: a + span, count: counts[c] ?? 0 }
    a += span + GAP
    return s
  })
}

/** Annular wedge as one closed ring (outer arc, then inner arc back). */
export function wedge(a0: number, a1: number, r0: number, r1: number, steps = 48): [number, number][] {
  const pts: [number, number][] = []
  for (let n = 0; n <= steps; n++) { const a = a0 + ((a1 - a0) * n) / steps; pts.push([Math.cos(a) * r1, Math.sin(a) * r1]) }
  for (let n = steps; n >= 0; n--) { const a = a0 + ((a1 - a0) * n) / steps; pts.push([Math.cos(a) * r0, Math.sin(a) * r0]) }
  return pts
}

export function orbitLayout(u: Universe, interests: UserInterest[], min: number): { u: Universe; meta: OrbitMeta } {
  const byId = new Map(interests.map((i) => [i.interest_id, i]))
  const nodes = u.nodes.filter((n) => byId.has(n.interest_id))
  const counts: Partial<Record<Category, number>> = {}
  for (const n of nodes) counts[n.category] = (counts[n.category] ?? 0) + 1
  const secs = sectors(counts)
  const placed: UniverseNode[] = []
  for (const s of secs) {
    const mine = nodes.filter((n) => n.category === s.category)
    if (!mine.length) continue
    // the server's semantic order: angle of each node around its category's anchor (or the members' centre)
    const anchor = u.anchors?.[s.category]
    const cx = anchor ? anchor[0] : mine.reduce((a, n) => a + n.x, 0) / mine.length
    const cy = anchor ? anchor[1] : mine.reduce((a, n) => a + n.y, 0) / mine.length
    const order = (n: UniverseNode) => Math.atan2(n.y - cy, n.x - cx)
    for (const band of [0, 1, 2] as Band[]) {
      const inBand = mine.filter((n) => bandOf(byId.get(n.interest_id)!, min) === band).sort((a, b) => order(a) - order(b) || (a.interest_id < b.interest_id ? -1 : 1))
      if (!inBand.length) continue
      const r0 = RINGS[band], r1 = RINGS[band + 1]
      const pad = Math.min(0.06, (s.a1 - s.a0) * 0.12)
      const a0 = s.a0 + pad, a1 = s.a1 - pad
      const maxR = Math.max(...inBand.map((n) => n.r), 4)
      const arc = ((r0 + r1) / 2) * (a1 - a0)
      // rows inside the ring when one arc cannot hold them side by side
      const rows = Math.max(1, Math.min(4, Math.ceil((inBand.length * (2 * maxR + 16)) / Math.max(arc, 1))))
      inBand.forEach((n, k) => {
        const a = a0 + ((k + 0.5) / inBand.length) * (a1 - a0)
        const row = k % rows
        const r = r0 + ((row + 0.5) / rows) * (r1 - r0)
        placed.push({ ...n, x: Math.cos(a) * r, y: Math.sin(a) * r })
      })
    }
  }
  const at = new Map(placed.map((n) => [n.interest_id, n]))
  const records: UniverseRecord[] = []
  const kinds: OrbitMeta['records'] = {}
  for (const r of u.records) {
    const n = at.get(r.interest_id)
    if (!n) continue
    const k = (kinds[r.interest_id] ??= {})
    k[r.kind] = (k[r.kind] ?? 0) + 1
    // satellites are painted around the star in screen space; the record sits on its star (no dot cloud to hit)
    records.push({ ...r, x: n.x, y: n.y, spread: 0, dots: [] })
  }
  const regions: Universe['regions'] = {}
  for (const s of secs) regions[s.category] = [wedge(s.a0, s.a1, RINGS[0], RINGS[3])]
  return {
    u: { ...u, nodes: placed, records, regions, cores: {} },
    meta: { sectors: secs, rings: RINGS, records: kinds },
  }
}
