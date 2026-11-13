// Operator visualizations. Each one is drawn from the shared session state only (no decorative or simulated data):
// Interest Universe (each participant's interests), Live Topic Radar (topic spans over turns + where interest links
// matched), Dual-Person Reveal (A's interests ↔ shown cards ↔ B's interests, plus stored A↔B connections).

import type { SharedSession, Speaker } from '../../api/client'
import { CATEGORY_LABEL, linkMarks, PAIR_LABEL, topicBands, universe } from '../../term/model'

const CAT_CLASS: Record<string, string> = {
  hobbies_activities: 'c1', entertainment_media: 'c2', learning: 'c3', cultural: 'c4', lifestyle: 'c5',
}

export function InterestUniverse({ s }: { s: SharedSession | null }) {
  const W = 640
  const H = 280
  const bubbles = universe(s, W, H)
  const byId = new Map(bubbles.map((b) => [b.id, b]))
  const links = (s?.pair ?? []).filter((c) => c.a && c.b && byId.has(c.a) && byId.has(c.b))
  return (
    <figure className="viz">
      <figcaption>Interest Universe <span className="viz-sub">원 크기 = 신뢰도 · 색 = 분야 · 굵은 테두리 = 지금 추천에 쓰임</span></figcaption>
      {bubbles.length === 0 ? (
        <p className="viz-empty">연결된 관심사 데이터가 없어요. 참가자에게 프로필을 연결하세요.</p>
      ) : (
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="참가자별 관심사">
          <text x={W * 0.25} y={18} className="viz-label" textAnchor="middle">A</text>
          <text x={W * 0.75} y={18} className="viz-label" textAnchor="middle">B</text>
          {links.map((c) => {
            const a = byId.get(c.a!)!
            const b = byId.get(c.b!)!
            return <line key={`${c.a}-${c.b}`} x1={a.x} y1={a.y} x2={b.x} y2={b.y} className={`viz-pair viz-pair--${c.kind}`}><title>{`${PAIR_LABEL[c.kind]}${c.bridge ? `: ${c.bridge}` : ''}`}</title></line>
          })}
          {bubbles.map((b) => (
            <g key={b.id} className={`viz-bubble ${CAT_CLASS[b.category] ?? 'c5'} ${b.active ? 'is-active' : ''}`}>
              <circle cx={b.x} cy={b.y} r={b.r}><title>{`${b.owner} · ${b.name} · ${CATEGORY_LABEL[b.category] ?? b.category} · 신뢰도 ${b.confidence.toFixed(2)} · 근거 ${b.evidence}개`}</title></circle>
              <text x={b.x} y={b.y + 4} textAnchor="middle">{b.name}</text>
            </g>
          ))}
        </svg>
      )}
    </figure>
  )
}

export function TopicRadar({ s }: { s: SharedSession | null }) {
  const turns = s?.turns ?? []
  const n = Math.max(turns.length, 1)
  const W = 640
  const H = 150
  const x = (t: number) => 20 + ((t - 0.5) / n) * (W - 40)
  const bands = topicBands(s)
  const marks = linkMarks(s)
  return (
    <figure className="viz">
      <figcaption>Live Topic Radar <span className="viz-sub">모델이 파악한 주제 구간 · 점 = 발화 · ◆ = 관심사 연결이 맞은 발화</span></figcaption>
      {turns.length === 0 ? (
        <p className="viz-empty">아직 발화가 없어요.</p>
      ) : (
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="대화 주제 변화">
          {bands.map((b) => (
            <g key={`${b.topic}-${b.from}`} className={`viz-band ${b.current ? 'is-current' : ''}`}>
              <rect x={x(b.from) - (W - 40) / n / 2} y={20} width={Math.max(8, x(b.to) - x(b.from) + (W - 40) / n)} height={40} rx={6} />
              <text x={x(b.from) - (W - 40) / n / 2 + 6} y={45}>{b.topic}</text>
            </g>
          ))}
          {turns.map((t, i) => (
            <g key={i}>
              <circle cx={x(i + 1)} cy={88} r={6} className={`viz-turn viz-turn--${t.speaker}`}><title>{`${i + 1}. ${t.speaker}: ${t.text}`}</title></circle>
              <text x={x(i + 1)} y={110} textAnchor="middle" className="viz-tick">{i + 1}</text>
            </g>
          ))}
          {marks.map((m, i) => (
            <text key={i} x={x(m.turn)} y={134} textAnchor="middle" className={`viz-mark viz-turn--${m.owner}`}>◆<title>{`${m.owner}의 '${m.name}' 연결`}</title></text>
          ))}
        </svg>
      )}
      {s?.context?.topic_transition && turns.length > 0 && <p className="viz-foot">최근 전환: {s.context.topic_transition} · 현재: {s.context.current_topic ?? '—'}</p>}
    </figure>
  )
}

export function DualReveal({ s, selected, onSelect }: { s: SharedSession | null; selected: string | null; onSelect: (id: string) => void }) {
  const W = 640
  const rowH = 34
  const col = (sp: Speaker) => s?.participants?.[sp]?.interests ?? []
  const A = col('A')
  const B = col('B')
  const cards = s?.suggestions ?? []
  const H = Math.max(120, 40 + rowH * Math.max(A.length, B.length, cards.length))
  const yA = new Map(A.map((i, k) => [i.id, 40 + k * rowH]))
  const yB = new Map(B.map((i, k) => [i.id, 40 + k * rowH]))
  const pairIds = new Set((s?.pair ?? []).filter((c) => c.kind !== 'category').flatMap((c) => [c.a, c.b]))
  return (
    <figure className="viz">
      <figcaption>Dual-Person Reveal <span className="viz-sub">관심사 → 추천 카드 연결 (검증된 근거만) · ★ = 상대와 같거나 연결되는 관심사</span></figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="두 사람의 관심사와 추천의 연결">
        <text x={70} y={20} textAnchor="middle" className="viz-label">A의 관심사</text>
        <text x={W / 2} y={20} textAnchor="middle" className="viz-label">지금 추천</text>
        <text x={W - 70} y={20} textAnchor="middle" className="viz-label">B의 관심사</text>
        {cards.map((c, k) => {
          const it = c.provenance?.verified.interest
          const id = it?.participant && it.interest_id ? `${it.participant}:${it.interest_id}` : null
          const y = 40 + k * rowH
          const from = id ? (it!.participant === 'A' ? yA.get(id) : yB.get(id)) : undefined
          return (
            <g key={c.id ?? c.topic}>
              {from !== undefined && <line x1={it!.participant === 'A' ? 130 : W - 130} y1={from} x2={it!.participant === 'A' ? W / 2 - 110 : W / 2 + 110} y2={y}
                className={`viz-flow viz-turn--${it!.participant}`} />}
              <g className={`viz-card ${selected === c.id ? 'is-selected' : ''}`} onClick={() => c.id && onSelect(c.id)} role="button" tabIndex={0}
                onKeyDown={(e) => { if (e.key === 'Enter' && c.id) onSelect(c.id) }}>
                <rect x={W / 2 - 110} y={y - 13} width={220} height={26} rx={6} />
                <text x={W / 2} y={y + 4} textAnchor="middle">{c.topic}{it ? '' : ' (대화)'}</text>
              </g>
            </g>
          )
        })}
        {[...A.map((i) => ({ i, sp: 'A' as const })), ...B.map((i) => ({ i, sp: 'B' as const }))].map(({ i, sp }) => (
          <g key={i.id} className="viz-int">
            <text x={sp === 'A' ? 70 : W - 70} y={(sp === 'A' ? yA : yB).get(i.id)! + 4} textAnchor="middle">
              {pairIds.has(i.id) ? '★ ' : ''}{i.name}
            </text>
          </g>
        ))}
      </svg>
    </figure>
  )
}
