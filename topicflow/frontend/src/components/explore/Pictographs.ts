// Participant-facing pictographic cues of the encoding-density matrix: icon only, icon + text, text-free flow.
// Written with createElement (no JSX) so the test suite can render them with react-dom/server and check that the
// text-free conditions contain no visible text: no <text>, no <title>, no text nodes, no CSS-generated content.
// Descriptions for screen readers are aria-label attributes only (not drawn, no hover tooltip).

import { createElement as h, useId, type ReactElement } from 'react'
import { describeFlow, flowLayout, glyphComponent, FLOW_H, FLOW_W, type FlowSpec, type Glyph, type Placed, type Stroke } from '../../explore/pictograms.ts'

export interface IconSpec {
  icons: (Glyph & { component: string })[]
  label: string | null
  text_free: boolean
}

function glyphEl(g: Glyph, size: number, key?: string | number): ReactElement {
  return h(glyphComponent(g), { key, size, strokeWidth: 1.8, 'aria-hidden': true })
}

/** Icon-only condition: pictograms, nothing else. */
export function IconOnlyCue({ spec }: { spec: IconSpec }): ReactElement {
  return h('div', { className: 'pf-icons', role: 'img', 'aria-label': `아이콘: ${spec.icons.map((i) => i.meaning).join(', ')}` },
    ...spec.icons.map((i, k) => glyphEl(i, 40, k)))
}

/** Icon + text condition: the SAME pictograms plus a short label (a separate comparison condition). */
export function IconTextCue({ spec }: { spec: IconSpec }): ReactElement {
  return h('div', { className: 'pf-icons pf-icons--label' },
    h('div', { className: 'pf-icons__row', 'aria-hidden': true }, ...spec.icons.map((i, k) => glyphEl(i, 32, k))),
    h('span', { className: 'pf-icons__label' }, spec.label ?? ''))
}

function strokeEl(s: Stroke, i: number, marker: string): ReactElement {
  switch (s.kind) {
    case 'circle':
      return h('circle', { key: i, cx: s.cx, cy: s.cy, r: s.r, className: 'pf-overlap' })
    case 'divider':
      return h('line', { key: i, x1: s.x, y1: s.y1, x2: s.x, y2: s.y2, className: 'pf-divider' })
    case 'dot':
      return h('circle', { key: i, cx: s.cx, cy: s.cy, r: 4, className: 'pf-dot' })
    case 'line': {
      const d = s.curve
        ? `M ${s.x1} ${s.y1} Q ${(s.x1 + s.x2) / 2} ${(s.y1 + s.y2) / 2 + s.curve} ${s.x2} ${s.y2}`
        : `M ${s.x1} ${s.y1} L ${s.x2} ${s.y2}`
      return h('path', { key: i, d, className: `pf-link pf-link--${s.role}${s.dashed ? ' is-dashed' : ''}`, markerEnd: s.arrow ? `url(#${marker})` : undefined })
    }
  }
}

function nodeEl(p: Placed, i: number): ReactElement {
  const n = p.node
  const cls = ['pf-node', `pf-node--${n.role}`, n.optional ? 'is-optional' : '', n.faded ? 'is-faded' : ''].filter(Boolean).join(' ')
  const icon = p.r * 1.15
  const parts: ReactElement[] = [
    h('circle', { key: 'bg', cx: p.x, cy: p.y, r: p.r, className: 'pf-node__bg' }),
    h(glyphComponent(n.glyph), { key: 'g', x: p.x - icon / 2, y: p.y - icon / 2, width: icon, height: icon, className: 'pf-node__glyph', 'aria-hidden': true }),
  ]
  if (n.badge) {
    const bx = p.x + p.r * 0.75
    const by = p.y + p.r * 0.75
    parts.push(h('circle', { key: 'bb', cx: bx, cy: by, r: 11, className: 'pf-node__badge' }),
               h(glyphComponent(n.badge), { key: 'b', x: bx - 8, y: by - 8, width: 16, height: 16, className: 'pf-node__glyph', 'aria-hidden': true }))
  }
  return h('g', { key: i, className: cls }, ...parts)
}

/** Text-free pictographic flow: nodes, lines, arrows, containers and emphasis only. */
export function PictoFlowCue({ spec }: { spec: FlowSpec }): ReactElement {
  const marker = `pf-arrow-${useId().replace(/[^A-Za-z0-9_-]/g, '')}`
  const lay = flowLayout(spec)
  return h('svg', { className: 'pf-flow', viewBox: `0 0 ${FLOW_W} ${FLOW_H}`, role: 'img', 'aria-label': describeFlow(spec) },
    h('defs', null, h('marker', { id: marker, viewBox: '0 0 10 10', refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: 'auto-start-reverse' },
      h('path', { d: 'M0 0L10 5L0 10z', className: 'pf-arrowhead' }))),
    ...lay.strokes.map((s, i) => strokeEl(s, i, marker)),
    ...lay.placed.map((p, i) => nodeEl(p, i)))
}
