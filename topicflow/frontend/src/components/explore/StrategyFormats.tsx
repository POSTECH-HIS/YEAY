// Renderers for the information-type strategies of ONE suggestion (strategy-v1). Pure presentation from validated
// structured output: React text only, deterministic SVG for relational structures. Invalid or not-applicable
// strategies show their limitation instead of a picture; nothing is silently replaced.

import { useState } from 'react'
import { relationalLayout, REL_H, REL_W, type Shape } from '../../explore/relationalLayout'
import type { ProgressiveStrategy, RelationalStrategy, Speaker, Strategies, StrategyKey, TextStrategy, ActionStrategy } from '../../explore/types'
import { Limitation } from './CueFormats'

const ERROR_KO: Record<string, string> = {
  keyword_not_1_to_3_word_phrase: '1~3어절 명사구가 아님',
  scaffold_too_long: '첫머리로는 너무 김',
  scaffold_is_complete_sentence: '완성된 문장임 (첫머리가 아님)',
  ready_response_too_short: '응답이 너무 짧음',
  relational_needs_2_to_3_options: '선택지 2~3개 규칙 위반',
  relational_label_truncated: '칸 이름이 스키마 길이 제한에서 잘림',
  empty_or_foreign_text: '비어 있거나 외국 문자 섞임',
  template_placeholder: '형식 틀을 그대로 씀',
}

const errorKo = (e: string | null) => (e ? ERROR_KO[e] ?? (e.startsWith('relational_missing_') ? `필요한 칸이 비어 있음: ${e.slice(19).replace(/_/g, ', ')}` : e) : null)

function Anchor({ f }: { f: TextStrategy }) {
  return (
    <div className="xf-text xf-text--keyword">
      <p className="xs-anchor">{f.text}</p>
      {f.status === 'invalid' && <Limitation title="형식 규칙 위반 (그대로 표시)" detail={errorKo(f.error)} />}
    </div>
  )
}

function Action({ f }: { f: ActionStrategy }) {
  return (
    <div className="xs-acts" aria-label={`행동: ${f.labels.join(', ')}`}>
      {f.labels.map((l, i) => (
        <span key={l} className="xs-act">{i > 0 && <span className="xs-act__dot" aria-hidden>·</span>}{l}</span>
      ))}
    </div>
  )
}

export function ShapeView({ s, i }: { s: Shape; i: number }) {
  switch (s.kind) {
    case 'box':
      return (
        <g className={`xs-rel__box xs-rel__box--${s.tone}`}>
          <rect x={s.x} y={s.y} width={s.w} height={s.h} rx={s.round ? s.h / 2 : 8} />
          {s.lines.map((l, j) => (
            <text key={j} x={s.x + s.w / 2} y={s.y + 7 + 15 * j + 8} textAnchor="middle" dominantBaseline="central">{l}</text>
          ))}
        </g>
      )
    case 'circle':
      return <circle cx={s.cx} cy={s.cy} r={s.r} className={`xs-rel__circle xs-rel__circle--${s.tone}`} />
    case 'text':
      return (
        <text x={s.x} y={s.y} textAnchor="middle" className={`xs-rel__text xs-rel__text--${s.tone}`}>
          {s.lines.map((l, j) => <tspan key={j} x={s.x} dy={j === 0 ? 0 : 14}>{l}</tspan>)}
        </text>
      )
    case 'arrow': {
      const d = s.curve ? `M ${s.x1} ${s.y1} Q ${(s.x1 + s.x2) / 2} ${(s.y1 + s.y2) / 2 + s.curve} ${s.x2} ${s.y2}` : `M ${s.x1} ${s.y1} L ${s.x2} ${s.y2}`
      return <path d={d} className={`xs-rel__arrow${s.dashed ? ' is-dashed' : ''}`} markerEnd={`url(#xs-arrow-${i})`} markerStart={s.both ? `url(#xs-arrow-${i})` : undefined} />
    }
  }
}

export function RelationalCue({ f }: { f: RelationalStrategy }) {
  if (f.status === 'not_applicable') return <Limitation title="관계 구조로 표현하지 않음" detail={f.model_limitation} />
  const shapes = relationalLayout(f)
  return (
    <div className="xs-rel">
      <svg viewBox={`0 0 ${REL_W} ${REL_H}`} role="img" aria-label={`관계 구조 (${f.structure_ko}): ${[f.left, f.center, f.right, f.relation, ...f.options].filter(Boolean).join(', ')}`}>
        <defs>
          {shapes.map((s, i) => s.kind === 'arrow' && (
            <marker key={i} id={`xs-arrow-${i}`} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M0 0L10 5L0 10z" className="xf-diagram__arrow" />
            </marker>
          ))}
        </defs>
        {shapes.map((s, i) => <ShapeView key={i} s={s} i={i} />)}
      </svg>
      <span className="xs-rel__kind">{f.structure_ko}</span>
      {f.status === 'invalid' && <Limitation title="구조 규칙 위반 (가능한 부분만 표시)" detail={errorKo(f.error)} />}
    </div>
  )
}

function Scaffold({ f }: { f: TextStrategy }) {
  return (
    <div className="xs-scaffold">
      <p><span className="xs-scaffold__text">{f.text}</span><span className="xs-scaffold__gap" aria-label="이어서 직접 말하기">…</span></p>
      <span className="hint">나머지는 사용자가 직접 이어 말함</span>
      {f.status === 'invalid' && <Limitation title="첫머리 규칙 위반 (그대로 표시)" detail={errorKo(f.error)} />}
    </div>
  )
}

function Ready({ f }: { f: TextStrategy }) {
  return (
    <div className="xs-ready">
      <span className="xs-ready__badge">그대로 말할 문장 · 비교 기준 (권장 기본값 아님)</span>
      <p>“{f.text}”</p>
      {f.status === 'invalid' && <Limitation title="형식 규칙 위반" detail={errorKo(f.error)} />}
    </div>
  )
}

export function ProgressiveCue({ f }: { f: ProgressiveStrategy }) {
  const [open, setOpen] = useState(1)
  const levels = f.levels.filter((l) => l.level <= open)
  const KIND: Record<string, string> = { compact: '단서', context: '맥락', action: '가능한 행동' }
  return (
    <div className="xs-prog">
      {levels.map((l) => (
        <p key={l.level} className={`xs-prog__level xs-prog__level--${l.kind}`}>
          {l.level > 1 && <span className="xs-prog__tag">{KIND[l.kind]}</span>}{l.text}
          {l.evidence && <span className="hint"> ({l.evidence.join(', ')})</span>}
        </p>
      ))}
      <div className="lab-row">
        {open < f.levels.length && <button type="button" className="spk-btn" onClick={() => setOpen((o) => o + 1)}>더 보기 ▾</button>}
        {open > 1 && <button type="button" className="spk-btn" onClick={() => setOpen(1)}>접기</button>}
        <span className="hint">{open}/{f.levels.length}단계</span>
      </div>
    </div>
  )
}

/** One strategy of a result; `participant` = the cue only (for the glance preview). */
export function StrategyView({ k, st }: { k: StrategyKey; st: Strategies; assisted?: Speaker }) {
  switch (k) {
    case 'semantic_anchor':
      return <Anchor f={st.semantic_anchor} />
    case 'social_action':
      return <Action f={st.social_action} />
    case 'relational':
      return <RelationalCue f={st.relational} />
    case 'scaffold':
      return <Scaffold f={st.scaffold} />
    case 'ready_response':
      return <Ready f={st.ready_response} />
    case 'progressive':
      return <ProgressiveCue f={st.progressive} />
  }
}
