// Deterministic layout for the visual relationship cue: source concepts around the cue concept, edges pointing
// to it. Same input -> same picture, so representation comparisons are not confounded by layout randomness.

import type { Visual, VisualNode } from './cueModel.ts'

export const VIEW_W = 320
export const VIEW_H = 220
const CENTER = { x: VIEW_W / 2, y: VIEW_H / 2 }

// positions for 1, 2 or 3 source nodes (top / bottom / sides), cue node in the centre
const SLOTS: Record<number, { x: number; y: number }[]> = {
  1: [{ x: VIEW_W / 2, y: 32 }],
  2: [{ x: VIEW_W / 2, y: 32 }, { x: VIEW_W / 2, y: VIEW_H - 32 }],
  3: [{ x: 74, y: 32 }, { x: VIEW_W - 74, y: 32 }, { x: VIEW_W / 2, y: VIEW_H - 32 }],
}

export interface PlacedNode extends VisualNode {
  x: number
  y: number
  w: number
  h: number
  fontSize: number
}

export interface PlacedEdge {
  x1: number
  y1: number
  x2: number
  y2: number
  label: string
  lx: number
  ly: number
}

/** Approximate rendered width: Hangul/CJK glyphs are about twice as wide as Latin ones. */
export function textWidth(label: string, fontSize: number): number {
  let units = 0
  for (const ch of label) units += /[ᄀ-ᇿ㄰-㆏가-힣一-鿿]/.test(ch) ? 1 : 0.55
  return units * fontSize
}

function place(node: VisualNode, x: number, y: number): PlacedNode {
  const maxW = node.role === 'cue' ? 260 : 150
  let fontSize = node.role === 'cue' ? 17 : 13
  while (fontSize > 9 && textWidth(node.label, fontSize) + 20 > maxW) fontSize -= 1
  const w = Math.min(maxW, textWidth(node.label, fontSize) + 20)
  return { ...node, x, y, w, h: fontSize + 16, fontSize }
}

/** Point where the segment from `a` (outside) toward the centre of box `b` crosses b's border. */
function boxBorder(b: PlacedNode, from: { x: number; y: number }): { x: number; y: number } {
  const dx = from.x - b.x
  const dy = from.y - b.y
  if (dx === 0 && dy === 0) return { x: b.x, y: b.y }
  const sx = dx === 0 ? Infinity : b.w / 2 / Math.abs(dx)
  const sy = dy === 0 ? Infinity : b.h / 2 / Math.abs(dy)
  const s = Math.min(sx, sy)
  return { x: b.x + dx * s, y: b.y + dy * s }
}

export function layoutVisual(visual: Visual): { nodes: PlacedNode[]; edges: PlacedEdge[] } {
  const sources = visual.nodes.filter((n) => n.role === 'source').slice(0, 3)
  const cueNode = visual.nodes.find((n) => n.role === 'cue')
  const slots = SLOTS[Math.max(1, sources.length)] ?? SLOTS[1]
  const nodes = sources.map((n, i) => place(n, slots[i].x, slots[i].y))
  if (cueNode) nodes.push(place(cueNode, CENTER.x, CENTER.y))
  const byId = new Map(nodes.map((n) => [n.id, n]))
  const edges: PlacedEdge[] = []
  for (const e of visual.edges) {
    const s = byId.get(e.source)
    const t = byId.get(e.target)
    if (!s || !t) continue // malformed edge: skip rather than draw something misleading
    const p1 = boxBorder(s, t)
    const p2 = boxBorder(t, s)
    edges.push({ x1: p1.x, y1: p1.y, x2: p2.x, y2: p2.y, label: e.label, lx: (p1.x + p2.x) / 2 + 6, ly: (p1.y + p2.y) / 2 })
  }
  return { nodes, edges }
}
