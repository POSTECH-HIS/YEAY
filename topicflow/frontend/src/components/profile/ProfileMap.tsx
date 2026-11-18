// Interest map of one profile: the fixed five categories as clusters, interests sized by how many days they were seen,
// roll-up interests linked to the interests they group. Only profile data is drawn (usermodel/mapLayout.ts).
// Click a node to open its evidence in the detail panel; keyboard: Tab to a node, Enter / Space to select.

import { useMemo } from 'react'
import type { UserInterest } from '../../api/client'
import { layoutMap } from '../../usermodel/mapLayout'
import { CATEGORY_LABEL, STATE_LABEL, interestState, usableNow } from '../../usermodel/view'

export function ProfileMap({ interests, min, selected, onSelect }: {
  interests: UserInterest[]; min: number; selected: string | null; onSelect: (id: string | null) => void
}) {
  const layout = useMemo(() => layoutMap(interests), [interests])
  const byId = useMemo(() => new Map(interests.map((i) => [i.interest_id, i])), [interests])
  const pos = useMemo(() => new Map(layout.nodes.map((n) => [n.id, n])), [layout])
  const linked = new Set(selected ? layout.edges.flatMap((e) => (e.from === selected || e.to === selected ? [e.from, e.to] : [])) : [])
  return (
    <figure className="pf-map">
      <svg viewBox={layout.viewBox.join(' ')} role="group" aria-label="관심사 지도: 다섯 분류와 관심사, 묶음 관계">
        {layout.clusters.map((c) => (
          <g key={c.category} className={`pf-map__cluster pf-map__cluster--${c.category}`}>
            <circle cx={c.x} cy={c.y} r={c.r} />
            <text x={c.x} y={c.y - c.r - 8} textAnchor="middle" className="pf-map__clabel">{CATEGORY_LABEL[c.category]} {c.count}</text>
          </g>
        ))}
        {layout.edges.map((e) => {
          const a = pos.get(e.from)!
          const b = pos.get(e.to)!
          const on = selected === e.from || selected === e.to
          const mx = (a.x + b.x) / 2 + (layout.height / 2 - (a.y + b.y) / 2) * 0.25
          const my = (a.y + b.y) / 2 + ((a.x + b.x) / 2 - layout.width / 2) * 0.25
          return <path key={`${e.from}-${e.to}`} d={`M${a.x},${a.y} Q${mx},${my} ${b.x},${b.y}`} className={`pf-map__edge ${on ? 'is-on' : ''}`} />
        })}
        {layout.nodes.map((n) => {
          const i = byId.get(n.id)!
          const st = interestState(i)
          const used = usableNow(i, min)
          const dim = selected !== null && selected !== n.id && !linked.has(n.id)
          return (
            <g key={n.id} className={`pf-map__node pf-map__node--${st} ${used ? 'is-used' : 'is-unused'} ${selected === n.id ? 'is-selected' : ''} ${dim ? 'is-dim' : ''}`}
              transform={`translate(${n.x},${n.y})`} tabIndex={0} role="button" aria-pressed={selected === n.id}
              aria-label={`${i.canonical_name}, ${STATE_LABEL[st]}${used ? ', 추천에 쓰임' : ''}`}
              onClick={() => onSelect(selected === n.id ? null : n.id)}
              onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onSelect(selected === n.id ? null : n.id) } }}>
              <title>{`${i.canonical_name} · ${STATE_LABEL[st]} · ${i.support_days ?? i.evidence_count}${i.support_days != null ? '일' : '개'}`}</title>
              <circle r={n.r} />
              {(n.label || selected === n.id || linked.has(n.id)) && <text y={n.r + 13} textAnchor="middle">{i.canonical_name.length > 12 ? `${i.canonical_name.slice(0, 11)}…` : i.canonical_name}</text>}
            </g>
          )
        })}
      </svg>
      <figcaption className="pf-map__legend">
        <span><i className="lg lg--used" />추천에 쓰임</span>
        <span><i className="lg lg--confirmed" />맞아요</span>
        <span><i className="lg lg--unanswered" />미확인</span>
        <span><i className="lg lg--unused" />쓰지 않음(아니에요·숨김·근거 적음)</span>
        <span><i className="lg lg--edge" />묶음 관심사 → 포함된 관심사</span>
        <span>원 크기 = 본 날 수</span>
      </figcaption>
    </figure>
  )
}
