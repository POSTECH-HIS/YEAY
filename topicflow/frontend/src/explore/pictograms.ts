// Pictogram vocabulary (picto-v1) and the deterministic layout of text-free pictographic flows. The server decides
// which glyphs and which operator carry the meaning (backend/app/explore/pictograms.py); this module only places them.
// Layout rules mirror the grammar: arrows only for directed operators (sequence, direction, return, clarification
// target), optional actions dashed and never joined by an arrow, uncertainty as its own pictogram (never a "?" glyph).
// Nothing here produces text: a flow is nodes, lines, arrows, containers and emphasis only.

import {
  CircleDashed, CircleHelp, Ear, Handshake, HandHeart, Heart, History, Lightbulb, Link, MessageCircleQuestion, Scale,
  Shield, Shuffle, Speech, ThumbsUp, UserRound, Users, type LucideIcon,
} from 'lucide-react'
import { iconFor } from './icons.ts'

/** Asset allowlist of the semantic pictograms (lucide-react 1.48.0, local). Must equal the backend's assets (tested). */
export const PICTO_ASSETS: Record<string, LucideIcon> = {
  MessageCircleQuestion, Ear, ThumbsUp, Heart, Speech, Users, Link, Lightbulb, CircleHelp, Scale, Shuffle, History,
  CircleDashed, Handshake, Shield, HandHeart, UserRound,
}

export interface Glyph {
  set: 'picto' | 'topic'
  id: string
  asset: string
  meaning: string
  ambiguities: string[]
  familiarity: string
  imageable?: boolean
}

export type NodeRole = 'action' | 'object' | 'person_me' | 'person_partner' | 'marker'

export interface FlowNode {
  id: string
  glyph: Glyph
  role: NodeRole
  component: string | null
  optional: boolean
  faded: boolean
  badge: Glyph | null
  badge_component?: string
}

export type Operator = 'sequence' | 'alternative' | 'shared_interest' | 'connection' | 'contrast' | 'direction' | 'return' | 'clarification_target'

export interface FlowRelation {
  op: Operator | 'optional_addition' | 'marks'
  from: string
  to: string
  via: string | null
  directed: boolean
}

export interface FlowSpec {
  version: string
  operator: Operator
  operator_reason: string
  operator_meaning: { ko: string; directed: boolean; drawing: string; meaning: string }
  nodes: FlowNode[]
  relations: FlowRelation[]
  groups: { kind: 'overlap' | 'fork'; members: string[]; shared?: string }[]
  ambiguities: string[]
  text_free: true
}

/** Local component for a glyph: semantic pictograms by asset name, objects from the existing topical icons. */
export function glyphComponent(g: Glyph): LucideIcon {
  return g.set === 'picto' ? PICTO_ASSETS[g.asset] ?? CircleHelp : iconFor(g.id)
}

export const FLOW_W = 300
export const FLOW_H = 124
export const NODE_R = 22

export interface Placed { node: FlowNode; x: number; y: number; r: number }
export type Stroke =
  | { kind: 'line'; x1: number; y1: number; x2: number; y2: number; arrow: boolean; dashed: boolean; curve?: number; role: string }
  | { kind: 'circle'; cx: number; cy: number; r: number; role: 'overlap' }
  | { kind: 'divider'; x: number; y1: number; y2: number }
  | { kind: 'dot'; cx: number; cy: number }

export interface FlowLayout { placed: Placed[]; strokes: Stroke[] }

/** Deterministic positions per operator (one template per meaning; never a generic force-directed graph). */
export function flowLayout(f: FlowSpec): FlowLayout {
  const byId = new Map(f.nodes.map((n) => [n.id, n]))
  const placed: Placed[] = []
  const strokes: Stroke[] = []
  const at = (id: string | null | undefined, x: number, y: number, r = NODE_R) => {
    const n = id ? byId.get(id) : undefined
    if (n && !placed.some((p) => p.node.id === n.id)) placed.push({ node: n, x, y, r })
  }
  const pos = (id: string) => placed.find((p) => p.node.id === id)
  const link = (a: string, b: string, arrow: boolean, dashed: boolean, role: string, curve?: number) => {
    const p = pos(a)
    const q = pos(b)
    if (!p || !q) return
    const dx = q.x - p.x
    const dy = q.y - p.y
    const len = Math.hypot(dx, dy) || 1
    strokes.push({ kind: 'line', x1: p.x + (dx / len) * (p.r + 3), y1: p.y + (dy / len) * (p.r + 3), x2: q.x - (dx / len) * (q.r + 5),
                   y2: q.y - (dy / len) * (q.r + 5), arrow, dashed, curve, role })
  }
  const main = f.relations.find((r) => r.op === f.operator)
  switch (f.operator) {
    case 'direction':
    case 'connection': {
      if (main) {
        at(main.from, 48, 80)
        at(main.to, 252, 80)
        at(main.via, 150, 34, 20)
        link(main.from, main.to, main.directed, false, f.operator)
      }
      break
    }
    case 'contrast': {
      if (main) {
        at(main.from, 70, 78)
        at(main.to, 230, 78)
      }
      at('action', 150, 26, 18)
      strokes.push({ kind: 'divider', x: 150, y1: 52, y2: 116 })
      break
    }
    case 'shared_interest': {
      strokes.push({ kind: 'circle', cx: 120, cy: 72, r: 48, role: 'overlap' }, { kind: 'circle', cx: 180, cy: 72, r: 48, role: 'overlap' })
      at('partner', 92, 72, 18)
      at('me', 208, 72, 18)
      at('object', 150, 72, 18)
      at('action', 150, 14, 12)
      break
    }
    case 'sequence': {
      const steps = f.nodes.filter((n) => n.id.startsWith('step'))
      steps.forEach((n, i) => at(n.id, (FLOW_W / (steps.length + 1)) * (i + 1), 82))
      for (const r of f.relations.filter((x) => x.op === 'sequence')) link(r.from, r.to, true, false, 'sequence')
      at('action', 150, 26, 18)
      break
    }
    case 'alternative': {
      strokes.push({ kind: 'dot', cx: 70, cy: 64 })
      at('action', 200, 32)
      at('action2', 200, 96)
      for (const id of ['action', 'action2']) {
        const p = pos(id)
        if (p) strokes.push({ kind: 'line', x1: 74, y1: 64, x2: p.x - p.r - 4, y2: p.y, arrow: false, dashed: false, role: 'alternative' })
      }
      break
    }
    case 'return': {
      at('earlier', 52, 78)
      at('action', 150, 32, 20)
      at('me', 248, 78)
      if (main) link(main.from, main.to, true, false, 'return', 46)
      break
    }
    case 'clarification_target': {
      at('action', 52, 72)
      at('object', 170, 72)
      at('partner', 252, 72, 18)
      if (main) link(main.from, main.to, true, true, 'clarification_target')
      break
    }
  }
  // modifiers shared by every template (high visual density)
  const anchor = pos('action')
  if (byId.has('action2') && !pos('action2') && anchor) {
    at('action2', Math.min(FLOW_W - 22, anchor.x + 64), Math.max(18, anchor.y - 8), 16)
    link('action', 'action2', false, true, 'optional_addition')
  }
  if (byId.has('uncertain') && anchor) {
    at('uncertain', Math.max(18, anchor.x - 58), Math.max(16, anchor.y - 10), 13)
    link('uncertain', 'action', false, true, 'marks')
  }
  for (const n of f.nodes) if (!pos(n.id)) at(n.id, 150, FLOW_H - 18, 14) // never drop a node silently
  return { placed, strokes }
}

/** Screen-reader description of a flow (accessible metadata, never drawn). */
export function describeFlow(f: FlowSpec): string {
  const parts = f.nodes.map((n) => `${n.glyph.meaning}${n.badge ? `(${n.badge.meaning})` : ''}${n.optional ? ' (선택)' : ''}`)
  return `그림 흐름 — ${f.operator_meaning.ko}: ${parts.join(', ')}`
}
