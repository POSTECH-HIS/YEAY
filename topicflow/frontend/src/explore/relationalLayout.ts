// Relational cue: one layout per structure, chosen by the meaning of the suggestion (the model picks the structure and
// fills its slots; validation happens on the server; drawing is deterministic here). Not one generic graph: an overlap
// is drawn as overlapping circles, a question as a direction from me to the partner, a transition as a path from the
// current topic to the next, a choice as branches. Only the slots a structure uses are drawn. Text is never cut:
// long labels wrap to two lines.

import type { RelationalStrategy, StructureId } from './types.ts'

export const REL_W = 340
export const REL_H = 200

export type Shape =
  | { kind: 'box'; x: number; y: number; w: number; h: number; lines: string[]; tone: 'me' | 'partner' | 'concept' | 'action' | 'topic'; round?: boolean }
  | { kind: 'circle'; cx: number; cy: number; r: number; tone: 'me' | 'partner' }
  | { kind: 'text'; x: number; y: number; lines: string[]; tone: 'label' | 'caption' | 'strong' }
  | { kind: 'arrow'; x1: number; y1: number; x2: number; y2: number; both?: boolean; curve?: number; dashed?: boolean }

const CHAR_W = 11.5 // approx. width of a Hangul glyph at the box font size (12px)
const LINE_H = 15

/** Up to two lines, split at the space nearest the middle; never truncates. */
export function wrap(label: string, max = 9): string[] {
  const t = label.trim()
  if (t.length <= max || !t.includes(' ')) return [t]
  const mid = t.length / 2
  let best = -1
  for (let i = 0; i < t.length; i++) if (t[i] === ' ' && (best < 0 || Math.abs(i - mid) < Math.abs(best - mid))) best = i
  return [t.slice(0, best), t.slice(best + 1)]
}

export function box(cx: number, cy: number, label: string, tone: Extract<Shape, { kind: 'box' }>['tone'], minW = 64, round = false): Extract<Shape, { kind: 'box' }> {
  const lines = wrap(label)
  const w = Math.min(REL_W - 8, Math.max(minW, Math.max(...lines.map((l) => l.length)) * CHAR_W + 20))
  const h = lines.length * LINE_H + 14
  return { kind: 'box', x: Math.max(4, Math.min(REL_W - 4 - w, cx - w / 2)), y: cy - h / 2, w, h, lines, tone, round }
}

const mid = (b: Extract<Shape, { kind: 'box' }>) => ({ x: b.x + b.w / 2, y: b.y + b.h / 2 })

export function relationalLayout(r: Pick<RelationalStrategy, 'structure' | 'left' | 'right' | 'center' | 'relation' | 'options'>, labels = { me: '나', partner: '상대' }): Shape[] {
  const out: Shape[] = []
  const s: StructureId = r.structure
  if (s === 'concept_link') {
    const a = box(80, 100, r.left, 'concept')
    const b = box(260, 100, r.right, 'concept')
    out.push(a, b, { kind: 'arrow', x1: a.x + a.w + 4, y1: 100, x2: b.x - 4, y2: 100, both: true })
    if (r.relation) out.push({ kind: 'text', x: (a.x + a.w + b.x) / 2, y: 82, lines: wrap(r.relation, 7), tone: 'strong' })
  } else if (s === 'shared_overlap') {
    out.push({ kind: 'circle', cx: 130, cy: 100, r: 76, tone: 'partner' }, { kind: 'circle', cx: 210, cy: 100, r: 76, tone: 'me' })
    out.push({ kind: 'text', x: 92, y: 30, lines: [labels.partner], tone: 'caption' }, { kind: 'text', x: 248, y: 30, lines: [labels.me], tone: 'caption' })
    out.push({ kind: 'text', x: 92, y: 104, lines: wrap(r.left, 5), tone: 'label' }, { kind: 'text', x: 248, y: 104, lines: wrap(r.right, 5), tone: 'label' })
    out.push({ kind: 'text', x: 170, y: 104, lines: wrap(r.center, 4), tone: 'strong' })
  } else if (s === 'question_direction') {
    const me = box(46, 140, labels.me, 'me', 52)
    const partner = box(294, 140, labels.partner, 'partner', 52)
    const topic = box(170, 58, r.center + ' ?', 'topic', 80, true)
    out.push(me, partner, topic, { kind: 'arrow', x1: me.x + me.w + 4, y1: 140, x2: partner.x - 4, y2: 140 })
    out.push({ kind: 'arrow', x1: 170, y1: topic.y + topic.h + 2, x2: 170, y2: 132, dashed: true })
    if (r.relation) out.push({ kind: 'text', x: 170, y: 162, lines: wrap(r.relation, 10), tone: 'label' })
  } else if (s === 'perspective_contrast') {
    if (r.center) out.push({ kind: 'text', x: 170, y: 22, lines: [r.center], tone: 'strong' })
    out.push({ kind: 'text', x: 85, y: 48, lines: [`${labels.partner}의 관점`], tone: 'caption' }, { kind: 'text', x: 255, y: 48, lines: [`${labels.me}의 관점`], tone: 'caption' })
    out.push(box(85, 110, r.left, 'partner', 120), box(255, 110, r.right, 'me', 120))
    out.push({ kind: 'text', x: 170, y: 114, lines: ['↔'], tone: 'label' })
  } else if (s === 'action_choice') {
    const c = box(70, 100, r.center, 'concept', 84)
    out.push(c)
    const opts = r.options.slice(0, 3)
    opts.forEach((o, i) => {
      const y = opts.length === 1 ? 100 : 46 + (108 / (opts.length - 1)) * i
      const b = box(250, y, o, 'action', 96, true)
      out.push(b, { kind: 'arrow', x1: c.x + c.w + 4, y1: 100, x2: b.x - 4, y2: mid(b).y })
    })
  } else if (s === 'topic_bridge') {
    const a = box(70, 120, r.left, 'topic')
    const b = box(270, 120, r.right, 'topic')
    out.push({ kind: 'text', x: mid(a).x, y: a.y - 10, lines: ['지금'], tone: 'caption' }, { kind: 'text', x: mid(b).x, y: b.y - 10, lines: ['다음'], tone: 'caption' })
    out.push(a, b, { kind: 'arrow', x1: a.x + a.w / 2 + 10, y1: a.y - 2, x2: b.x + b.w / 2 - 10, y2: b.y - 2, curve: -70 })
    if (r.relation) out.push(box(170, 44, r.relation, 'concept', 60, true))
  } else {
    // context_reference: an earlier remark (right) brought back by the current one (left), on a time axis
    const earlier = box(85, 120, r.right, 'concept')
    const now = box(255, 120, r.left, 'topic')
    out.push({ kind: 'arrow', x1: 20, y1: 168, x2: 320, y2: 168, dashed: true })
    out.push({ kind: 'text', x: 85, y: 186, lines: ['앞에서'], tone: 'caption' }, { kind: 'text', x: 255, y: 186, lines: ['지금'], tone: 'caption' })
    out.push(earlier, now, { kind: 'arrow', x1: now.x + now.w / 2 - 10, y1: now.y - 2, x2: earlier.x + earlier.w / 2 + 10, y2: earlier.y - 2, curve: -60 })
    if (r.relation) out.push({ kind: 'text', x: 170, y: 52, lines: wrap(r.relation, 10), tone: 'strong' })
  }
  return out
}
