// Conversation flow (topic radar) for the dashboard: topic spans over turns + the turns where an interest link matched, drawn from the
// session state only (no decorative or simulated data). The interest views live in InterestMap (explanations).

import type { SharedSession } from '../../api/client'
import { linkMarks, topicBands } from '../../term/model'
import { B } from '../Tx'
import { bi, koOf, parts, plain } from '../../i18n'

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
      <figcaption><B ko="대화 흐름" en="Conversation flow" /> <span className="viz-sub"><B ko="주제 구간 · 점 = 발화 · ◆ = 관심사와 이어진 발화" en="Topic spans · dot = turn · ◆ = turn linked to an interest" inline /></span></figcaption>
      {turns.length === 0 ? (
        <p className="viz-empty"><B ko="아직 발화가 없어요." en="No turns yet." /></p>
      ) : (
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={plain(bi('대화 주제 변화', 'Topic changes'))}>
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
            <text key={i} x={x(m.turn)} y={134} textAnchor="middle" className={`viz-mark viz-turn--${m.owner}`}>◆<title>{plain(bi(`${m.owner}의 '${koOf(m.name)}' 연결`, `${m.owner}'s '${parts(m.name).en || m.name}' link`))}</title></text>
          ))}
        </svg>
      )}
      {s?.context?.topic_transition && turns.length > 0 && <p className="viz-foot"><B ko="최근 전환" en="Last shift" inline />: {s.context.topic_transition} · <B ko="현재" en="Now" inline />: {s.context.current_topic ?? '—'}</p>}
    </figure>
  )
}
