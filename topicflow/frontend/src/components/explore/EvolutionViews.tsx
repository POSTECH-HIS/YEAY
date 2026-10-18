// The six views of the Conversation Evolution Explorer. Each is a pure, memoized function of the SAME snapshot(s);
// none of them fetches anything. Layout is keyed by stable ids (append-only lanes / first-appearance order), and
// motion is limited to opacity/position transitions that the reduced-motion switch (and the OS setting) turns off.
// Visual grammar: solid = observed, dashed = inferred (model interpretation), dotted = uncertain or suggested.

import { memo } from 'react'
import {
  ACTION_KO, BRANCH_W, DIRECTION_KO, KIND_KO, STATUS_KO, actionOptions, branches, interestMap, river, topicLabel, trail,
  type ActionOption, type CueStep, type CueVariant, type Snapshot, type StateCandidate,
} from '../../explore/evolution'
import type { Speaker } from '../../explore/types'

const trunc = (s: string, n = 12) => (s.length > n ? `${s.slice(0, n - 1)}…` : s)

export interface ViewProps {
  s: Snapshot
  selected: string | null
  onSelect: (id: string) => void
}

// ---------------------------------------------------------------- A. trail

export const TrailView = memo(function TrailView({ s, selected, onSelect }: ViewProps) {
  const eps = trail(s)
  if (!eps.length) return <p className="empty">아직 주제가 없어요. 대화가 진행되면 주제 궤적이 나타납니다.</p>
  const status = new Map(s.topics.map((t) => [t.id, t.status]))
  return (
    <ol className="ev-trail" aria-label="주제 궤적">
      {eps.map((e, i) => (
        <li key={`${e.topic}-${e.turn}-${i}`} className="ev-trail__step">
          {e.kind !== 'start' && (
            <span className={`ev-trail__move ev-trail__move--${e.kind}`} title={`t${e.turn}에서 ${KIND_KO[e.kind]}`}>
              {e.kind === 'deepen' ? '↘' : e.kind === 'return' ? '↩' : '→'} {KIND_KO[e.kind]}
            </span>
          )}
          <button type="button" className={`ev-chip ev-chip--${status.get(e.topic) ?? 'dormant'}${selected === e.topic ? ' is-selected' : ''}`} onClick={() => onSelect(e.topic)}>
            <span className="ev-chip__turn">t{e.turn}</span> {topicLabel(s, e.topic)}
          </button>
        </li>
      ))}
    </ol>
  )
})

// ---------------------------------------------------------------- B. branches

export const BranchView = memo(function BranchView({ s, selected, onSelect }: ViewProps) {
  const { nodes, height } = branches(s)
  if (!nodes.length) return <p className="empty">아직 주제가 없어요.</p>
  const at = new Map(nodes.map((n) => [n.id, n]))
  const active = s.active_topic ? at.get(s.active_topic) : undefined
  const links: { key: string; x1: number; y1: number; x2: number; y2: number; cls: string; title: string }[] = []
  for (const n of nodes) {
    if (n.role === 'context' || n.role === 'active') {
      const p = n.topic?.parent ? at.get(n.topic.parent) : undefined
      if (p) links.push({ key: `p-${n.id}`, x1: p.x, y1: p.y + 10, x2: n.x, y2: n.y - 12, cls: 'ev-link ev-link--parent', title: '상위 주제' })
    }
    if (n.role === 'direction' || n.role === 'leaving') {
      const from = (n.direction?.topics.map((t) => at.get(t)).find(Boolean)) ?? active
      if (from) links.push({ key: `d-${n.id}`, x1: from.x + 60, y1: from.y, x2: n.x - 70, y2: n.y, cls: `ev-link ev-link--direction ev-link--${n.direction?.strength}`, title: '가능한 방향 (제안)' })
    }
  }
  for (const c of s.connections) {
    if (c.status === 'removed') continue
    const a = at.get(c.source)
    const b = at.get(c.target)
    if (a && b) links.push({ key: c.id, x1: a.x + (a.x < b.x ? 60 : -60), y1: a.y, x2: b.x + (a.x < b.x ? -60 : 60), y2: b.y, cls: `ev-link ev-link--${c.status}`, title: `${c.id} ${c.label} (${c.status})` })
  }
  return (
    <svg className="ev-svg" viewBox={`0 0 ${BRANCH_W} ${height}`} role="img" aria-label="주제 가지">
      <text x={110} y={12} className="ev-axis" textAnchor="middle">지나온 주제</text>
      <text x={BRANCH_W / 2} y={12} className="ev-axis" textAnchor="middle">현재 주제 (위: 상위 맥락)</text>
      <text x={BRANCH_W - 120} y={12} className="ev-axis" textAnchor="middle">가능한 방향 (예측 아님)</text>
      {links.map((l) => (
        <line key={l.key} x1={l.x1} y1={l.y1} x2={l.x2} y2={l.y2} className={l.cls}>
          <title>{l.title}</title>
        </line>
      ))}
      {nodes.map((n) => (
        <g key={n.id} className={`ev-node ev-node--${n.role} ev-node--${n.topic?.status ?? n.direction?.strength ?? ''}${selected === n.id ? ' is-selected' : ''}`}
          style={{ transform: `translate(${n.x}px, ${n.y}px)` }} onClick={() => onSelect(n.id)} role="button" tabIndex={0}
          onKeyDown={(e) => (e.key === 'Enter' ? onSelect(n.id) : undefined)}>
          <title>{`${n.id} ${n.label}${n.topic ? ` · ${STATUS_KO[n.topic.status]} · ${n.topic.support === 'observed' ? '관찰' : '추정'}` : ''}${n.direction ? ` · ${DIRECTION_KO[n.direction.kind]} · ${n.direction.strength}` : ''}`}</title>
          <rect x={-62} y={-12} width={124} height={24} rx={n.role === 'direction' || n.role === 'leaving' ? 12 : 6} className={n.topic?.support === 'inferred' ? 'is-inferred' : ''} />
          <text textAnchor="middle" dy={4}>{trunc(n.label, n.role === 'active' ? 11 : 10)}</text>
          <text textAnchor="middle" dy={-15} className="ev-node__id">{n.id}</text>
        </g>
      ))}
    </svg>
  )
})

// ---------------------------------------------------------------- C. interest map

export const InterestView = memo(function InterestView({ s, selected, onSelect, assisted }: ViewProps & { assisted: Speaker }) {
  const m = interestMap(s, assisted)
  const partner = assisted === 'A' ? 'B' : 'A'
  const col = (items: { id: string; label: string; kind: string }[], x: number, anchor: 'start' | 'middle' | 'end') =>
    items.slice(-8).map((i, k) => (
      <text key={i.id} x={x} y={98 + k * 20} textAnchor={anchor} className={`ev-int ev-int--${i.kind}${selected === i.id ? ' is-selected' : ''}`} onClick={() => onSelect(i.id)} role="button">
        <title>{`${i.id} · ${i.kind === 'stated' ? '직접 말함' : '모델 추정'}`}</title>
        {trunc(i.label, 10)}{i.kind === 'inferred' ? ' ?' : ''}
      </text>
    ))
  return (
    <svg className="ev-svg" viewBox="0 0 720 330" role="img" aria-label="관심 지도">
      <circle cx={280} cy={160} r={150} className="ev-venn ev-venn--me" />
      <circle cx={440} cy={160} r={150} className="ev-venn ev-venn--them" />
      <text x={170} y={50} textAnchor="middle" className="ev-axis">나 ({assisted})</text>
      <text x={550} y={50} textAnchor="middle" className="ev-axis">상대 ({partner})</text>
      <text x={360} y={50} textAnchor="middle" className="ev-axis">함께 이야기된 관심</text>
      {col(m.mine, 190, 'middle')}
      {col(m.theirs, 530, 'middle')}
      {m.shared.slice(-8).map((x, k) => (
        <text key={`${x.entry.topic}-${k}`} x={360} y={98 + k * 20} textAnchor="middle" className={`ev-int ev-int--${x.entry.kind}`} onClick={() => x.entry.topic && onSelect(x.entry.topic)} role="button">
          <title>{`${x.entry.basis === 'same_topic' ? '같은 주제' : '같은 이름'} · 나: ${x.mine.map((i) => i.label).join(', ')} / 상대: ${x.theirs.map((i) => i.label).join(', ')}`}</title>
          {trunc(x.label, 11)}{x.entry.kind === 'inferred' ? ' ?' : ''}
        </text>
      ))}
      {m.possible.length > 0 && (
        <text x={360} y={318} textAnchor="middle" className="ev-int ev-int--possible" onClick={() => onSelect(m.possible[0].id)} role="button">
          <title>모델이 제안한 가능한 연결 (사실 아님)</title>
          가능한 연결(제안): {m.possible.slice(0, 3).map((x) => trunc(x.label, 12)).join(' · ')}
        </text>
      )}
    </svg>
  )
})

// ---------------------------------------------------------------- D. river

export const RiverView = memo(function RiverView({ history, s, selected, onSelect }: ViewProps & { history: Snapshot[] }) {
  const { lanes, runs } = river(history)
  if (!lanes.length) return <p className="empty">아직 주제가 없어요.</p>
  const turns = s.turn
  const cw = Math.max(8, Math.min(26, 620 / Math.max(1, turns)))
  const lh = 22
  const left = 130
  const w = left + turns * cw + 12
  const h = 26 + lanes.length * lh
  const x = (t: number) => left + (t - 1) * cw
  const byId = new Map(s.topics.map((t) => [t.id, t]))
  return (
    <div className="ev-scroll">
      <svg className="ev-svg ev-svg--river" width={w} height={h} viewBox={`0 0 ${w} ${h}`} role="img" aria-label="주제 흐름">
        {Array.from({ length: turns }, (_, i) => i + 1).filter((t) => t === 1 || t % 5 === 0).map((t) => (
          <text key={t} x={x(t) + cw / 2} y={12} textAnchor="middle" className="ev-axis">t{t}</text>
        ))}
        {lanes.map((id, i) => {
          const t = byId.get(id)
          return (
            <text key={id} x={left - 6} y={26 + i * lh + lh / 2 + 4} textAnchor="end" className={`ev-lane${selected === id ? ' is-selected' : ''}`} onClick={() => onSelect(id)} role="button">
              {t?.parent ? '└ ' : ''}{trunc(t?.label ?? id, t?.parent ? 9 : 11)}
            </text>
          )
        })}
        {runs.map((r) => {
          const y = 26 + r.lane * lh + lh / 2
          const hh = r.status === 'active' ? 14 : r.status === 'context' ? 10 : r.status === 'recent' ? 6 : 2
          return <rect key={`${r.topic}-${r.from}`} x={x(r.from)} y={y - hh / 2} width={(r.to - r.from + 1) * cw} height={hh} className={`ev-run ev-run--${r.status}`}><title>{`${r.topic} t${r.from}–t${r.to} ${STATUS_KO[r.status]}`}</title></rect>
        })}
        {s.topics.flatMap((t) => [
          ...t.mentions.map((m) => <circle key={`${t.id}-m${m}`} cx={x(m) + cw / 2} cy={26 + lanes.indexOf(t.id) * lh + lh / 2} r={2.2} className="ev-mention" />),
          ...t.returns.map((m) => <text key={`${t.id}-r${m}`} x={x(m) + cw / 2} y={26 + lanes.indexOf(t.id) * lh + 5} textAnchor="middle" className="ev-return">↩</text>),
        ])}
        <line x1={x(turns) + cw} x2={x(turns) + cw} y1={16} y2={h} className="ev-now" />
      </svg>
    </div>
  )
})

// ---------------------------------------------------------------- E. social action paths

export const ActionView = memo(function ActionView({ s, selected, onSelect, assisted, candidates, onCandidate }: ViewProps & {
  assisted: Speaker
  candidates: StateCandidate[]
  onCandidate?: (c: StateCandidate) => void
}) {
  const opts = actionOptions(s, assisted, candidates)
  return (
    <div className="ev-actions">
      <div className="ev-actions__now">
        <b>지금 t{s.turn}</b>
        <span className="hint">현재 주제: {topicLabel(s, s.active_topic)}</span>
      </div>
      {!opts.length && <p className="empty">근거 있는 행동 후보가 아직 없어요. (상태에 열린 질문·가능한 방향이 없고, 생성된 제안도 없음)</p>}
      <ul className="ev-actions__list">
        {opts.map((o: ActionOption) => (
          <li key={o.key} className={`ev-action ev-action--${o.source}${selected === o.key ? ' is-selected' : ''}`}>
            <button type="button" className="ev-action__btn" onClick={() => (o.candidate && onCandidate ? onCandidate(o.candidate) : onSelect(o.refs[0] ?? o.key))}>
              <span className={`cue-chip ${o.source === 'model' ? 'cue-chip--cat' : ''}`}>{o.source === 'model' ? `모델 · ${o.candidate?.condition ?? ''}` : '상태 규칙'}</span>
              <b>{o.kind === 'model' ? o.title : ACTION_KO[o.kind]}</b>
              <span className="ev-action__detail">{o.detail}</span>
            </button>
            <span className="ev-action__refs">
              {o.refs.slice(0, 5).map((r) => (
                <button key={r} type="button" className="cue-chip" onClick={() => onSelect(r)}>{r}</button>
              ))}
            </span>
          </li>
        ))}
      </ul>
      <p className="hint">서로 대안이며 순서나 필수 행동이 아닙니다. 상태 규칙은 상태 항목 하나에서 결정적으로 만든 것이고, 모델 제안은 아래 ⑤에서 생성한 것입니다.</p>
    </div>
  )
})

// ---------------------------------------------------------------- F. adaptive single cue

const PHASE_KO: Record<CueStep['phase'], string> = {
  none: '단서 없음', appear: '나타남', remain: '유지', specific: '구체화', redirect: '방향 전환', replaced: '교체', expired: '만료', dismissed: '닫힘',
}

export const CueView = memo(function CueView({ steps, s, variant, expanded, onDismiss, natural, onEvidence }: {
  steps: CueStep[]
  s: Snapshot
  variant: CueVariant
  expanded: boolean
  onDismiss: () => void
  natural?: { keyword: string; brief_text: string; turn: number } | null
  onEvidence?: (id: string) => void // show a state item or utterance behind a transition
}) {
  const step = steps[steps.length - 1]
  const cue = step?.cue
  const text = !cue ? '' : step.level === 'specific' ? cue.specific : variant === 'topic' ? cue.topicText : cue.short
  return (
    <div className="ev-cue">
      <div className={`ev-cue__frame ev-cue__frame--${step?.phase ?? 'none'}`} aria-live="polite">
        {natural !== undefined ? (
          natural ? <p key={natural.turn} className="ev-cue__text">{natural.keyword}</p> : <p className="ev-cue__empty">단서 없음</p>
        ) : cue ? (
          <>
            <p key={`${cue.key}-${step.level}-${variant}`} className="ev-cue__text">{variant === 'action' && step.level === 'short' ? cue.actionText : text}</p>
            {expanded && (
              <p className="ev-cue__context">
                {cue.refs.map((r) => topicLabel(s, r)).join(' · ')}
                {s.active_topic && !cue.refs.includes(s.active_topic) ? ` → 지금: ${topicLabel(s, s.active_topic)}` : ''}
              </p>
            )}
            <button type="button" className="ev-cue__close" onClick={onDismiss} aria-label="단서 닫기">×</button>
          </>
        ) : (
          <p className="ev-cue__empty">단서 없음</p>
        )}
      </div>
      {natural === undefined && (
        <>
          <p className="hint">
            t{step?.turn ?? 0}: <b>{PHASE_KO[step?.phase ?? 'none']}</b>{step?.reason ? ` — ${step.reason}` : ''}
            {cue ? ` · 출처: ${cue.source === 'pin' ? '연구자가 고정한 제안' : `방향 ${cue.key}`}` : ''}
          </p>
          {step && step.evidence.length > 0 && (
            <p className="hint">
              이 변화의 근거:{' '}
              {step.evidence.map((id) => (
                <button key={id} type="button" className="cue-chip" onClick={() => onEvidence?.(id)} title="근거 살펴보기">{id}{topicLabel(s, id) !== id ? ` ${topicLabel(s, id)}` : ''}</button>
              ))}
            </p>
          )}
          <ol className="ev-strip" aria-label="단서 생애 주기">
            {steps.map((x) => (
              <li key={x.turn} className={`ev-strip__cell ev-strip__cell--${x.phase}${x.cue ? ' has-cue' : ''}`}
                title={`t${x.turn} ${PHASE_KO[x.phase]}${x.cue ? `: ${x.cue.short}` : ''}${x.reason ? ` — ${x.reason}` : ''}${x.evidence.length ? ` [근거 ${x.evidence.join(', ')}]` : ''}`}>
                {x.phase === 'none' || x.phase === 'remain' ? '' : PHASE_KO[x.phase][0]}
              </li>
            ))}
          </ol>
        </>
      )}
    </div>
  )
})
