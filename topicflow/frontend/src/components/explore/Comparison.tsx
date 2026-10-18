// Representation comparison: chosen formats side by side on design dimensions (categorical descriptions from the
// taxonomy, not scores), measured counts from the generated result, validation, and researcher annotations. Nothing
// here ranks formats; usability and agency effects need participants.

import { useState } from 'react'
import { DESIGN_BY_KEY, DESIGNS, DIMENSIONS, FAMILY_KO, complexityText } from '../../explore/taxonomy'
import { ANNOTATION_TAGS, type AnnotationTag, type AnyFormatKey, type FormatAnnotation, type RepresentResult, type Speaker, type StrategyKey, type StrategyResult } from '../../explore/types'
import { FormatView } from './CueFormats'
import { StrategyView } from './StrategyFormats'

export function AnnotationBox({ value, onChange }: { value: FormatAnnotation | undefined; onChange: (a: FormatAnnotation) => void }) {
  const a = value ?? { tags: [], note: '' }
  const toggle = (t: AnnotationTag) => onChange({ ...a, tags: a.tags.includes(t) ? a.tags.filter((x) => x !== t) : [...a.tags, t] })
  return (
    <div className="xg-annot">
      {ANNOTATION_TAGS.map(([t, label]) => (
        <label key={t} className={`xg-tag${a.tags.includes(t) ? ' is-on' : ''}`}>
          <input type="checkbox" checked={a.tags.includes(t)} onChange={() => toggle(t)} />
          {label}
        </label>
      ))}
      <input className="xg-note" value={a.note} placeholder="연구자 메모" maxLength={300} onChange={(e) => onChange({ ...a, note: e.target.value })} />
    </div>
  )
}

const STRATEGY_KEYS = new Set<string>(['semantic_anchor', 'social_action', 'relational', 'scaffold', 'ready_response', 'progressive'])
const DEFAULT: AnyFormatKey[] = ['keyword', 'semantic_anchor', 'social_action', 'relational', 'scaffold', 'ready_response']

export function Comparison({ rep, strat, assisted, annotations, onAnnotate }: {
  rep: RepresentResult | null
  strat: StrategyResult | null
  assisted: Speaker
  annotations: Partial<Record<AnyFormatKey, FormatAnnotation>>
  onAnnotate: (k: AnyFormatKey, a: FormatAnnotation) => void
}) {
  const [cols, setCols] = useState<AnyFormatKey[]>(DEFAULT)
  const keys = DESIGNS.filter((d) => d.key !== 'adaptive').map((d) => d.key as AnyFormatKey)
  const data = (k: AnyFormatKey): { status?: string; warnings?: string[]; complexity?: Record<string, number>; error?: string | null } | null =>
    STRATEGY_KEYS.has(k) ? (strat?.status === 'ok' ? strat.strategies[k as StrategyKey] : null) : rep?.status === 'ok' ? (rep.representations as unknown as Record<string, { status?: string }>)[k] : null
  return (
    <div className="cmp">
      <div className="xg-annot" role="group" aria-label="비교할 형식">
        {keys.map((k) => (
          <label key={k} className={`xg-tag${cols.includes(k) ? ' is-on' : ''}`}>
            <input type="checkbox" checked={cols.includes(k)} onChange={(e) => setCols((c) => (e.target.checked ? [...c, k].slice(-6) : c.filter((x) => x !== k)))} />
            {DESIGN_BY_KEY.get(k)?.label}
          </label>
        ))}
      </div>
      <div className="cmp__scroll">
        <table className="cmp__table">
          <thead>
            <tr><th />{cols.map((k) => <th key={k}>{DESIGN_BY_KEY.get(k)?.label}<br /><span className="hint">{FAMILY_KO[DESIGN_BY_KEY.get(k)!.family]}</span></th>)}</tr>
          </thead>
          <tbody>
            <tr>
              <th>단서</th>
              {cols.map((k) => (
                <td key={k} className="cmp__cue">
                  {STRATEGY_KEYS.has(k)
                    ? strat?.status === 'ok' ? <StrategyView k={k as StrategyKey} st={strat.strategies} /> : <span className="hint">—</span>
                    : rep?.status === 'ok' ? <FormatView k={k as Exclude<AnyFormatKey, StrategyKey>} reps={rep.representations} assisted={assisted} /> : <span className="hint">—</span>}
                </td>
              ))}
            </tr>
            {DIMENSIONS.map((dim) => (
              <tr key={dim.key}>
                <th>{dim.label}</th>
                {cols.map((k) => <td key={k}>{String(DESIGN_BY_KEY.get(k)?.[dim.key] ?? '—')}</td>)}
              </tr>
            ))}
            <tr>
              <th>측정된 시각·글자 복잡도</th>
              {cols.map((k) => <td key={k}>{complexityText(data(k)?.complexity)}</td>)}
            </tr>
            <tr>
              <th>검증 / 경고</th>
              {cols.map((k) => {
                const d = data(k)
                return <td key={k}>{d ? `${d.status}${d.error ? ` (${d.error})` : ''}${d.warnings?.length ? ` · ${d.warnings.join(' · ')}` : ''}` : '—'}</td>
              })}
            </tr>
            <tr>
              <th>연구자 주석</th>
              {cols.map((k) => <td key={k}><AnnotationBox value={annotations[k]} onChange={(a) => onAnnotate(k, a)} /></td>)}
            </tr>
          </tbody>
        </table>
      </div>
      <p className="hint">설계 차원은 연구자가 정한 범주형 서술이며 측정값이 아닙니다. 에이전시·인지 부하 점수는 매기지 않아요 (참가자 연구가 필요). 적응형 단서(M)는 Evolution Explorer의 F 보기에서 시간에 따라 비교하세요.</p>
    </div>
  )
}
