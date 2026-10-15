// Deterministic layout for the Explorer's relationship diagram: the assisted user on the left, the partner on the
// right, concepts in the middle column, the suggested action at the bottom. Same data -> same picture.

import type { DiagramEdge, DiagramNode } from './types.ts'

export const DIAGRAM_W = 340
export const DIAGRAM_H = 220

export interface PlacedDiagramNode extends DiagramNode {
  x: number
  y: number
  w: number
  h: number
}

export interface PlacedDiagramEdge extends DiagramEdge {
  x1: number
  y1: number
  x2: number
  y2: number
}

function width(label: string): number {
  let units = 0
  for (const ch of label) units += /[가-힣㄰-㆏]/.test(ch) ? 1 : 0.6
  return Math.min(130, Math.max(44, units * 13 + 18))
}

function column(nodes: DiagramNode[], x: number, top: number, bottom: number): PlacedDiagramNode[] {
  const step = (bottom - top) / (nodes.length + 1)
  return nodes.map((n, i) => ({ ...n, x, y: top + step * (i + 1), w: width(n.label), h: 28 }))
}

function border(b: PlacedDiagramNode, toward: { x: number; y: number }) {
  const dx = toward.x - b.x
  const dy = toward.y - b.y
  if (!dx && !dy) return { x: b.x, y: b.y }
  const s = Math.min(dx ? b.w / 2 / Math.abs(dx) : Infinity, dy ? b.h / 2 / Math.abs(dy) : Infinity)
  return { x: b.x + dx * s, y: b.y + dy * s }
}

export function layoutDiagram(nodes: DiagramNode[], edges: DiagramEdge[]): { nodes: PlacedDiagramNode[]; edges: PlacedDiagramEdge[] } {
  const by = (role: DiagramNode['role']) => nodes.filter((n) => n.role === role)
  const actions = by('action')
  const placed = [
    ...column(by('user'), 62, 10, actions.length ? 160 : DIAGRAM_H - 10),
    ...column(by('partner'), DIAGRAM_W - 62, 10, actions.length ? 160 : DIAGRAM_H - 10),
    ...column(by('concept'), DIAGRAM_W / 2, 10, actions.length ? 160 : DIAGRAM_H - 10),
    ...actions.map((n, i) => ({ ...n, x: (DIAGRAM_W / (actions.length + 1)) * (i + 1), y: DIAGRAM_H - 26, w: width(n.label), h: 28 })),
  ]
  const index = new Map(placed.map((n) => [n.id, n]))
  const out: PlacedDiagramEdge[] = []
  for (const e of edges) {
    const s = index.get(e.source)
    const t = index.get(e.target)
    if (!s || !t || s === t) continue // invalid edges are reported by the backend; never drawn
    const a = border(s, t)
    const b = border(t, s)
    out.push({ ...e, x1: a.x, y1: a.y, x2: b.x, y2: b.y })
  }
  return { nodes: placed, edges: out }
}
