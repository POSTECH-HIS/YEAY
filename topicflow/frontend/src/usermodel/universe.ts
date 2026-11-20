// Interest Universe: pure geometry for the canvas renderer (no React, no DOM; unit-tested).
// The server sends world coordinates (GET /api/usermodel/universe); this module fits them to the screen, decides which
// labels fit at the current zoom without overlapping, and hit-tests the pointer.

import type { Category } from '../api/client.ts'

export interface Transform { k: number; x: number; y: number } // screen = world * k + (x, y)
export interface Box { x: number; y: number; w: number; h: number }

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
