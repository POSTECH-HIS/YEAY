// Interest Universe: pure geometry for the canvas renderer (no React, no DOM; unit-tested).
// The server sends world coordinates (GET /api/usermodel/universe); this module fits them to the screen, decides which
// labels fit at the current zoom without overlapping, and hit-tests the pointer.

import type { Category } from '../api/client.ts'

export interface Transform { k: number; x: number; y: number } // screen = world * k + (x, y)
export interface Box { x: number; y: number; w: number; h: number }

export interface LabelCandidate {
  id: string
  /** node centre (screen px) and radius (screen px) */
  sx: number
  sy: number
  r: number
  w: number // label box size (screen px)
  h: number
  priority: number // larger first
  forced?: boolean // selected / hovered / searched: always tried first
}

export interface PlacedLabel { id: string; box: Box; side: 'right' | 'left' | 'top' | 'bottom' }

export const MIN_K = 0.2
export const MAX_K = 8

export function clampK(k: number): number {
  return Math.min(MAX_K, Math.max(MIN_K, k))
}

export function bounds(points: { x: number; y: number; r?: number }[], pad = 0): Box {
  if (points.length === 0) return { x: -100, y: -100, w: 200, h: 200 }
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity
  for (const p of points) {
    const r = (p.r ?? 0) + pad
    x0 = Math.min(x0, p.x - r); y0 = Math.min(y0, p.y - r)
    x1 = Math.max(x1, p.x + r); y1 = Math.max(y1, p.y + r)
  }
  return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 }
}

/** Transform that shows the whole box inside a w x h viewport with a margin. */
export function fit(box: Box, w: number, h: number, margin = 24): Transform {
  const k = clampK(Math.min((w - 2 * margin) / Math.max(box.w, 1), (h - 2 * margin) / Math.max(box.h, 1)))
  return { k, x: w / 2 - (box.x + box.w / 2) * k, y: h / 2 - (box.y + box.h / 2) * k }
}

/** Zoom by `factor` keeping the screen point (px, py) fixed. */
export function zoomAt(t: Transform, factor: number, px: number, py: number): Transform {
  const k = clampK(t.k * factor)
  const f = k / t.k
  return { k, x: px - (px - t.x) * f, y: py - (py - t.y) * f }
}

/** Transform that centres world point (wx, wy) at zoom k in a w x h viewport. */
export function centreOn(wx: number, wy: number, k: number, w: number, h: number): Transform {
  const kk = clampK(k)
  return { k: kk, x: w / 2 - wx * kk, y: h / 2 - wy * kk }
}

export function toWorld(t: Transform, sx: number, sy: number): [number, number] {
  return [(sx - t.x) / t.k, (sy - t.y) / t.k]
}

export function lerpTransform(a: Transform, b: Transform, u: number): Transform {
  // zoom interpolated geometrically so the motion feels even at every scale
  const k = a.k * Math.pow(b.k / a.k, u)
  return { k, x: a.x + (b.x - a.x) * u, y: a.y + (b.y - a.y) * u }
}

export function easeInOut(u: number): number {
  return u < 0.5 ? 4 * u * u * u : 1 - Math.pow(-2 * u + 2, 3) / 2
}

/** How many labels the current zoom can carry: a few representative ones at the overview, all when zoomed in. */
export function labelBudget(k: number, fitK: number, total: number): number {
  const rel = k / Math.max(fitK, 1e-6)
  if (rel < 1.15) return Math.min(total, 8)
  if (rel < 1.8) return Math.min(total, 16)
  if (rel < 2.8) return Math.min(total, 30)
  return total
}

export function overlaps(a: Box, b: Box, gap = 3): boolean {
  return a.x < b.x + b.w + gap && b.x < a.x + a.w + gap && a.y < b.y + b.h + gap && b.y < a.y + a.h + gap
}

/** Greedy label placement: forced labels first, then by priority; each tries right, left, top, bottom of its node and
 *  is skipped when every side would overlap a placed label, another node or leave the viewport. */
export function placeLabels(cands: LabelCandidate[], budget: number, viewport: Box,
  nodes: { sx: number; sy: number; r: number }[] = []): PlacedLabel[] {
  const order = [...cands].sort((a, b) => Number(!!b.forced) - Number(!!a.forced) || b.priority - a.priority || (a.id < b.id ? -1 : 1))
  const placed: PlacedLabel[] = []
  const blockers = nodes.map((n) => ({ x: n.sx - n.r, y: n.sy - n.r, w: 2 * n.r, h: 2 * n.r }))
  let regular = 0
  for (const c of order) {
    if (!c.forced && regular >= budget) continue
    const gap = 6
    const sides: [PlacedLabel['side'], Box][] = [
      ['right', { x: c.sx + c.r + gap, y: c.sy - c.h / 2, w: c.w, h: c.h }],
      ['left', { x: c.sx - c.r - gap - c.w, y: c.sy - c.h / 2, w: c.w, h: c.h }],
      ['top', { x: c.sx - c.w / 2, y: c.sy - c.r - gap - c.h, w: c.w, h: c.h }],
      ['bottom', { x: c.sx - c.w / 2, y: c.sy + c.r + gap, w: c.w, h: c.h }],
    ]
    for (const [side, box] of sides) {
      const inside = box.x >= viewport.x && box.y >= viewport.y && box.x + box.w <= viewport.x + viewport.w && box.y + box.h <= viewport.y + viewport.h
      if (!inside && !c.forced) continue
      if (placed.some((p) => overlaps(p.box, box))) continue
      if (!c.forced && blockers.some((b, n) => overlaps(b, box, 0) && !(Math.abs(nodes[n].sx - c.sx) < 0.01 && Math.abs(nodes[n].sy - c.sy) < 0.01))) continue
      placed.push({ id: c.id, box, side })
      if (!c.forced) regular++
      break
    }
  }
  return placed
}

/** Closest node whose disc (plus a touch margin) contains the point. */
export function hit<T extends { x: number; y: number; r: number }>(nodes: T[], wx: number, wy: number, slack: number): T | null {
  let best: T | null = null
  let bestD = Infinity
  for (const n of nodes) {
    const d = Math.hypot(n.x - wx, n.y - wy)
    if (d <= n.r + slack && d < bestD) { best = n; bestD = d }
  }
  return best
}

/** Node radius on screen: grows slower than the zoom, so dots and labels keep the room around it. */
export function nodeR(r: number, k: number): number {
  return Math.max(3.5, Math.min(24, r * Math.pow(k, 0.6) * 0.62))
}

/** Node under the world point at zoom k (screen-size discs, `slackPx` extra in screen px). */
export function nodeAt<T extends { x: number; y: number; r: number }>(nodes: T[], k: number, wx: number, wy: number, slackPx: number): T | null {
  const n = hit(nodes.map((v) => ({ v, x: v.x, y: v.y, r: nodeR(v.r, k) / k })), wx, wy, slackPx / k)
  return n ? n.v : null
}

/** Evidence record whose dot cloud contains the world point at zoom k. */
export function recordAt<T extends { x: number; y: number; dots: unknown[]; spread?: number }>(records: T[], k: number, wx: number, wy: number): T | null {
  return records.find((r) => Math.hypot(r.x - wx, r.y - wy) <= (r.spread ?? 2.4 * Math.sqrt(r.dots.length)) * 0.8 + 3 / k) ?? null
}

/** Roll-up -> member links (members found by name or alias, ignoring case, spaces and separators). */
export function rollupLinks(items: { interest_id: string; canonical_name: string; aliases?: string[]; includes?: string[] }[]): [string, string][] {
  const key = (s: string) => s.toLowerCase().replace(/[\s\-·_]+/g, '')
  const byName = new Map<string, string>()
  for (const i of items) for (const name of [i.canonical_name, ...(i.aliases ?? [])]) if (!byName.has(key(name))) byName.set(key(name), i.interest_id)
  const out: [string, string][] = []
  for (const i of items) for (const m of i.includes ?? []) {
    const to = byName.get(key(m))
    if (to && to !== i.interest_id) out.push([i.interest_id, to])
  }
  return out
}

/** Area-weighted centroid and top of a category's region rings (for its title). */
export function regionTitleAt(rings: [number, number][][]): { x: number; y: number } | null {
  let a = 0, cx = 0, cy = 0, top = Infinity
  for (const ring of rings) {
    for (let n = 0; n < ring.length; n++) {
      const [x0, y0] = ring[n]
      const [x1, y1] = ring[(n + 1) % ring.length]
      const f = x0 * y1 - x1 * y0
      a += f; cx += (x0 + x1) * f; cy += (y0 + y1) * f
      top = Math.min(top, y0)
    }
  }
  if (Math.abs(a) < 1e-6) return null
  return { x: cx / (3 * a), y: top }
}

export const CATEGORY_VAR: Record<Category, string> = {
  hobbies_activities: '--cat-hobbies_activities',
  entertainment_media: '--cat-entertainment_media',
  learning: '--cat-learning',
  cultural: '--cat-cultural',
  lifestyle: '--cat-lifestyle',
}

/** '#3b5bdb' -> 'rgba(59, 91, 219, a)' */
export function withAlpha(hex: string, a: number): string {
  const h = hex.trim().replace('#', '')
  const full = h.length === 3 ? h.split('').map((c) => c + c).join('') : h
  const n = parseInt(full, 16)
  if (Number.isNaN(n)) return `rgba(120,120,120,${a})`
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`
}
