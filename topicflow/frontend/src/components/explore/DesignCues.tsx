// Renderers for the Representation Design Lab: each family's validated specification -> React text or deterministic
// SVG. No HTML from the model, no network (icons are local lucide-react components from the fixed allowlist).
// Unsupported families render nothing but their reasons; invalid ones are drawn as generated, with the error shown.
// An uncertainty marker ("?") is a design convention whose interpretation has not been tested.

import { createElement } from 'react'
import { ArrowLeftRight, ArrowRight } from 'lucide-react'
import { errorKo, structuredLayout, type FamilyId, type RepresentationItem, type SVSpec } from '../../explore/design'
import { iconFor } from '../../explore/icons'
import { REL_H, REL_W } from '../../explore/relationalLayout'
import { Limitation } from './CueFormats'
import { ShapeView } from './StrategyFormats'

type Spec = Record<string, any> // eslint-disable-line @typescript-eslint/no-explicit-any


function Hedge({ on }: { on?: boolean }) {
  return on ? <span className="dl-hedge" title="불확실성 표지 (해석 미검증)" aria-label="불확실함">?</span> : null
}

function Icon({ id, size = 30 }: { id: string; size?: number }) {
  return createElement(iconFor(id), { size, strokeWidth: 1.8, 'aria-hidden': true })
}

export function SymbolicCue({ spec, variant = 'icon_label' }: { spec: Spec; variant?: 'icon_only' | 'icon_label' | 'icon_relation' }) {
  const v = spec.variants
  if (variant === 'icon_relation') {
    const r = v.icon_relation
    if (!r) return <Limitation title="관계가 없어 아이콘 관계 변형 없음" />
    const Arrow = r.direction === 'mutual' ? ArrowLeftRight : ArrowRight
    return (
      <div className="dl-symrel" aria-label={`${r.source.label} ${r.direction === 'mutual' ? '↔' : '→'} ${r.target.label}`}>
        <span className="dl-symrel__end">{r.source.icon ? <Icon id={r.source.icon} /> : null}<small>{r.source.label}</small></span>
        <Arrow size={22} aria-hidden /><span className="dl-symrel__glyph">{r.glyph}</span>
        <span className="dl-symrel__end">{r.target.icon ? <Icon id={r.target.icon} /> : null}<small>{r.target.label}</small></span>
        <Hedge on={spec.hedge} />
      </div>
    )
  }
  const icons = v.icon_only.icons as { id: string; role: string; gloss: string }[]
  return (
    <div className="dl-sym" aria-label={`아이콘: ${icons.map((i) => i.gloss).join(', ')}`}>
      <div className="dl-sym__icons">{icons.map((i) => <Icon key={i.id} id={i.id} size={variant === 'icon_only' ? 40 : 32} />)}<Hedge on={spec.hedge} /></div>
      {variant === 'icon_label' && <span className="dl-sym__label">{v.icon_label.label}</span>}
    </div>
  )
}

export function RelationCue({ spec }: { spec: Spec }) {
  return (
    <div className="dl-rel" aria-label={`관계: ${spec.source} ${spec.direction === 'mutual' ? '와' : '에서'} ${spec.target} (${spec.type_ko})`}>
      <span className="dl-rel__end">{spec.source}</span>
      <span className="dl-rel__link">
        <span className="dl-rel__arrow" aria-hidden>{spec.direction === 'mutual' ? '⟷' : '⟶'}</span>
        <small>{spec.label}</small>
      </span>
      <span className="dl-rel__end">{spec.target}</span>
      <Hedge on={spec.hedge} />
    </div>
  )
}

export function StructuredCue({ spec }: { spec: Spec }) {
  const shapes = structuredLayout(spec as SVSpec)
  return (
    <div className="xs-rel">
      <svg viewBox={`0 0 ${REL_W} ${REL_H}`} role="img" aria-label={`구조 시각화 (${spec.layout}): ${[spec.source, spec.target, spec.center, ...(spec.steps ?? [])].filter(Boolean).join(', ')}`}>
        <defs>
          {shapes.map((s, i) => s.kind === 'arrow' && (
            <marker key={i} id={`xs-arrow-${i}`} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M0 0L10 5L0 10z" className="xf-diagram__arrow" />
            </marker>
          ))}
        </defs>
        {shapes.map((s, i) => <ShapeView key={i} s={s} i={i} />)}
      </svg>
    </div>
  )
}

const PLACE_X: Record<string, number> = { me: 110, between: 170, partner: 230 }

export function PictorialScene({ spec }: { spec: Spec }) {
  const x = PLACE_X[spec.placement] ?? 170
  return (
    <svg className="xf-pic dl-pic" viewBox="0 0 340 190" role="img" aria-label={`그림: ${spec.scene_gloss ?? ''}, 위치 ${spec.placement}`}>
      {[['나', 60], ['상대', 280]].map(([label, cx]) => (
        <g key={label} className="xf-pic__person">
          <circle cx={cx} cy={112} r={18} />
          <path d={`M ${Number(cx) - 24} 168 Q ${cx} 132 ${Number(cx) + 24} 168 Z`} />
          <text x={cx} y={184} textAnchor="middle" className="xf-pic__name">{label}</text>
        </g>
      ))}
      {spec.action_icon && (
        <g transform="translate(18 10)">
          <rect width={84} height={56} rx={12} className="xf-pic__bubble" />
          <path d="M 30 56 L 40 74 L 46 56 Z" className="xf-pic__bubble" />
          {createElement(iconFor(spec.action_icon), { x: 26, y: 12, width: 32, height: 32, className: 'xf-pic__kind' })}
        </g>
      )}
      {spec.scene && createElement(iconFor(spec.scene), { x: x - 24, y: 96, width: 48, height: 48, className: 'dl-pic__object' })}
      {spec.hedge && <text x={322} y={22} className="xs-rel__text xs-rel__text--strong">?</text>}
    </svg>
  )
}

/** One family's cue (participant-visible part only). */
export function DesignCue({ item, symbolicVariant }: { item: RepresentationItem; symbolicVariant?: 'icon_only' | 'icon_label' | 'icon_relation' }) {
  if (item.status === 'unsupported' || !item.spec) return <Limitation title="이 제안에는 이 형식을 쓰지 않음" detail={item.plan.reasons.join(' / ')} />
  const s = item.spec
  const f: FamilyId = item.family
  const cue = (() => {
    switch (f) {
      case 'semantic_anchor':
        return <p className="dl-text dl-text--anchor">{s.text}<Hedge on={s.hedge} /></p>
      case 'action_cue':
        return <p className="dl-text dl-text--action">{s.text}<Hedge on={s.hedge} /></p>
      case 'symbolic':
        return <SymbolicCue spec={s} variant={symbolicVariant} />
      case 'relational':
        return <RelationCue spec={s} />
      case 'question_direction':
        return <p className="dl-text dl-text--question">{s.topic}<small className="dl-text__sub">{s.intention_ko}</small></p>
      case 'scaffold':
        return <p className="dl-text dl-text--scaffold">{s.text}<span className="xs-scaffold__gap" aria-label="이어서 직접 말하기">…</span></p>
      case 'full_response':
        return <div className="xs-ready"><span className="xs-ready__badge">완성 응답 · 비교 기준</span><p>“{s.text}”</p></div>
      case 'structured_visual':
        return <StructuredCue spec={s} />
      case 'pictorial':
        return s.scene ? <PictorialScene spec={s} /> : <Limitation title="그릴 대상이 없음" />
    }
  })()
  return (
    <>
      {cue}
      {item.status === 'invalid' && <Limitation title="형식 규칙 위반 (생성된 그대로 표시)" detail={errorKo(item.error)} />}
    </>
  )
}
