// Live Topic Radar for the dashboard: topic spans over turns + the turns where an interest link matched, drawn from the
// session state only (no decorative or simulated data). The interest views live in InterestMap (explanations).

import type { SharedSession } from '../../api/client'
import { linkMarks, topicBands } from '../../term/model'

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
