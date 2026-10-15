// One cue in one representation. All three representations show the same underlying suggestion; text is
// rendered as React text (never as HTML), and the graph is laid out deterministically (voice/cueLayout.ts).

import { layoutVisual, VIEW_H, VIEW_W } from '../voice/cueLayout'
import type { CueRecord, Representation } from '../voice/cueModel'

function VisualCue({ cue }: { cue: CueRecord }) {
  const { nodes, edges } = layoutVisual(cue.visual)
  return (
    <svg className="cue-visual" viewBox={`0 0 ${VIEW_W} ${VIEW_H}`} role="img" aria-label={`${cue.visual.nodes.filter((n) => n.role === 'source').map((n) => n.label).join(', ')} → ${cue.keyword}`}>
      <defs>
        <marker id="cue-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M 0 0 L 10 5 L 0 10 z" className="cue-visual__arrow" />
        </marker>
      </defs>
      {edges.map((e, i) => (
        <g key={i}>
          <line x1={e.x1} y1={e.y1} x2={e.x2} y2={e.y2} className="cue-visual__edge" markerEnd="url(#cue-arrow)" />
          {e.label && (
            <text x={e.lx} y={e.ly} className="cue-visual__edge-label" dominantBaseline="middle">
              {e.label}
            </text>
          )}
        </g>
      ))}
      {nodes.map((n) => (
        <g key={n.id} className={`cue-visual__node cue-visual__node--${n.role} cue-visual__node--spk-${n.speaker ?? 'none'}`}>
          <rect x={n.x - n.w / 2} y={n.y - n.h / 2} width={n.w} height={n.h} rx={8} />
          <text x={n.x} y={n.y} textAnchor="middle" dominantBaseline="central" fontSize={n.fontSize}>
            {n.label}
          </text>
        </g>
      ))}
    </svg>
  )
}

export function CueView({ cue, representation }: { cue: CueRecord; representation: Representation }) {
  if (representation === 'visual') return <VisualCue cue={cue} />
  if (representation === 'brief') return <p className="cue-brief">{cue.brief_text}</p>
  return <p className="cue-keyword">{cue.keyword}</p>
}
