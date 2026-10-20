// Representation Design Lab (Explorer section ⑦): ONE locked social suggestion -> semantic decomposition ->
// rule-based representation plan -> encodings -> semantic-preservation checks, with an inspector per representation
// (A why this suggestion, B why this representation, C how it was encoded, D what might be misunderstood, E what ran)
// and a participant preview (cue only, simulated device frames, delivery behaviours, side-by-side).
// Model words, deterministic rules, heuristic checks, researcher corrections and model judgements are labelled as such.
// Nothing here measures comprehension, attention or agency: counts are counts, rules are design hypotheses.

import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import {
  BASIS_KO, COMPONENT_KO, DELIVERY_KO, EPISTEMIC_KO, FAMILY_ORDER, PLAN_KO, STATUS_KO, corrected, deliverySchedule, deliveryTimes,
  encodingMap, errorKo, essentialLost, layoutKo, progressiveLevels, type Component, type Decomposition, type Delivery, type DesignResult,
  type DeviceId, type FamilyId, type PreservationStatus, type RepresentationItem,
} from '../../explore/design'
import type { DesignLab as Lab } from '../../hooks/useDesignLab'
import type { Candidate, ScriptTurn, Speaker } from '../../explore/types'
import { DensityPanel } from './DensityLab'
import { DesignCue } from './DesignCues'
import { TraceView } from './Inspector'

const STATUSES: PreservationStatus[] = ['preserved', 'partial', 'omitted', 'contradicted', 'cannot_determine']
const DEVICES: { id: DeviceId; ko: string }[] = [
  { id: 'phone_overlay', ko: '스마트폰 오버레이' }, { id: 'near_eye', ko: '소형 근안 디스플레이 (모의)' }, { id: 'minimal', ko: '최소 흘끗 단서' },
]
const EVENT_KO: Record<string, string> = {
  hallucinated_evidence_id: '존재하지 않거나 미래의 발화 id를 근거로 씀 (제거됨)', observed_claim_without_valid_evidence: '근거 없는 "관찰" 주장 → 추정으로',
  observed_claim_not_in_cited_utterance: '인용한 발화에 없는 "관찰" 주장 → 추정으로', referent_not_in_conversation: '대상이 대화에 나오지 않음',
  referent_not_in_suggestion: '대상이 제안과 겹치지 않음', referent_truncated: '대상이 길이 제한에서 잘림', referent_multiple_concepts: '대상에 개념이 둘 이상',
  relation_endpoint_missing: '관계의 끝점이 비어 있음', relation_endpoint_not_in_conversation: '관계 끝점이 대화에 나오지 않음',
  relation_endpoints_identical: '관계의 두 끝점이 같음 (관계 무효)', action_differs_from_suggestion_category: '행동이 제안 유형과 다름',
  no_essential_meaning: '본질 의미가 없음', foreign_script: '외국 문자 섞임', question_focus_without_question_action: '묻기가 아닌데 질문 초점이 있음',
  question_focus_is_a_sentence: '질문 초점이 문장임', speaker_code_in_component: '요소에 화자 기호(A/B)', same_text_in_several_fields: '같은 문장을 여러 칸에 반복',
  uncertainty_essential_but_empty: '불확실성이 본질이라면서 비어 있음',
}

const reducedMotionQuery = () => typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches

/** Browser-measured: request sent -> response -> this layout. */
function DisplayLatency({ r }: { r: DesignResult }) {
  const ref = useRef<HTMLSpanElement>(null)
  useLayoutEffect(() => {
    if (ref.current && r.requested_at !== undefined && r.received_at !== undefined) {
      const now = performance.now()
      ref.current.textContent = `요청→응답 ${(r.received_at - r.requested_at).toFixed(0)} ms · 응답→화면 ${(now - r.received_at).toFixed(1)} ms`
    }
  }, [r])
  return <span ref={ref}>—</span>
}

function Chip({ s }: { s: string }) {
  return <span className={`dl-chip dl-chip--${s}`}>{STATUS_KO[s as PreservationStatus] ?? PLAN_KO[s as keyof typeof PLAN_KO] ?? s}</span>
}

// ---------------------------------------------------------------- A + B: the suggestion and its decomposition

function SuggestionPanel({ lab, turns }: { lab: Lab; turns: ScriptTurn[] }) {
  const d = lab.decomp
  if (!d) return null
  const x = d.decomposition
  const text = (id: string) => turns.find((t) => t.id === id)?.text ?? '—'
  return (
    <div className="dl-two">
      <section className="dl-box" aria-label="근거 있는 사회적 제안">
        <h3>A. 고정된 사회적 제안 <span className="hint">id {d.decomposition_id.slice(0, 8)} · {d.cached ? '캐시' : `${d.latency_ms} ms`}</span></h3>
        <p><span className="cue-chip cue-chip--cat">{d.suggestion_category_ko}</span> {d.suggestion.action}</p>
        <p className="hint">근거 발화 (제안 단계에서 검증됨):</p>
        {(d.evidence ?? []).map((e) => <div key={e.id} className="cue-evidence__row"><span className="cue-chip">{e.id}</span> {e.role === 'user' ? '나' : '상대'}: {e.text}</div>)}
        {x && (
          <>
            <p className="hint">주장 (모델이 제시, 코드가 근거 확인):</p>
            <ul className="dl-claims">
              {x.claims.map((c, i) => (
                <li key={i}><span className={`dl-ep dl-ep--${c.status}`}>{EPISTEMIC_KO[c.status]}</span>{c.status !== c.model_status && <span className="hint"> (모델: {EPISTEMIC_KO[c.model_status]})</span>} {c.text}
                  {c.utterance_ids.map((u) => <span key={u} className="cue-chip" title={text(u)}>{u}</span>)}</li>
              ))}
            </ul>
            {x.does_not_prescribe.length > 0 && <p className="hint">제안이 정하지 않는 것: {x.does_not_prescribe.join(' · ')}</p>}
          </>
        )}
        {d.events.length > 0 && (
          <ul className="xg-warn">{d.events.map((e, i) => <li key={i}>{e.level === 'error' ? '⛔' : '⚠'} {EVENT_KO[e.code] ?? e.code}</li>)}</ul>
        )}
        {d.status !== 'ok' && <p className="alert">분해를 쓸 수 없음: {d.error}</p>}
      </section>
      {x && <DecompositionTable x={x} />}
    </div>
  )
}

function DecompositionTable({ x }: { x: Decomposition }) {
  const rel = x.relation
  const rows: [string, string][] = [
    ['action (행동)', [x.action_ko, x.secondary_action_ko].filter(Boolean).join(' · ')],
    ['referent (대상)', `${x.referent}${x.referent_grounding.length ? ` — 대화 ${x.referent_grounding.slice(0, 4).join(', ')}` : ' — 대화에 없음'}`],
    ['target (향하는 쪽)', x.target_ko],
    ['relation (관계)', rel.valid ? `${rel.ko} (${rel.direction === 'mutual' ? '양방향' : '한 방향'}): ${rel.source} ${rel.direction === 'mutual' ? '⟷' : '⟶'} ${rel.target}` : rel.type === 'none' ? '없음' : `무효 (${rel.type})`],
    ['question focus', x.question_focus || '—'],
    ['sequence', x.sequence.join(' → ') || '—'],
    ['essential (본질)', x.essential_meaning.join(' / ')],
    ['optional (선택)', x.optional_context.join(' / ') || '—'],
    ['constraints (제약)', [...x.constraint_flags.map((f, i) => `${x.constraint_flags_ko[i]}${x.constraint_sources?.[f] === 'policy' ? ' [정책]' : ''}`), ...x.constraints].join(' / ') || '—'],
    ['uncertainty (불확실)', `${x.uncertainty.join(' / ') || '—'}${x.uncertainty_essential ? ' — 본질' : ''}`],
  ]
  return (
    <section className="dl-box" aria-label="의미 분해">
      <h3>의미 분해 <span className="hint">모든 표현의 기준 (다시 생성해도 바뀌지 않음)</span></h3>
      <table className="ev-table dl-table"><tbody>{rows.map(([k, v]) => <tr key={k}><th>{k}</th><td>{v}</td></tr>)}</tbody></table>
      <p className="hint">관계 방향은 모델이 아니라 관계 유형 표가 정합니다: {rel.meaning}</p>
    </section>
  )
}

// ---------------------------------------------------------------- C: the plan

function PlanPanel({ lab, r }: { lab: Lab; r: DesignResult }) {
  const p = r.plan
  return (
    <details className="gi-sec dl-plan">
      <summary><b>표현 계획 ({p.version})</b> — 후보 {p.eligible.length}개 · 지원 안 함 {FAMILY_ORDER.length - p.eligible.length}개 · 규칙은 모두 설계 가설</summary>
      <div className="dl-two">
        <div>
          <p className="hint">규칙 (끄면 결정적으로 다시 계획, 모델 호출 없음):</p>
          <ul className="dl-rules">
            {Object.entries(p.rules).map(([id, rule]) => (
              <li key={id}>
                <label className="lab-check"><input type="checkbox" checked={rule.enabled} disabled={!!lab.busy}
                  onChange={(e) => lab.replan({ rules: { ...lab.rules, [id]: e.target.checked } })} /> <code>{id}</code></label>
                <span>{rule.text}</span> <span className="hint">가설 {rule.refs.join(', ')}</span>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <p className="hint">규칙이 읽은 분해의 특징:</p>
          <pre className="ev-pre">{JSON.stringify(p.features, null, 1)}</pre>
        </div>
      </div>
      <table className="ev-table dl-table">
        <thead><tr><th>형식</th><th>판단</th><th>규칙 → 이유</th><th>예상 손실</th><th>필요</th></tr></thead>
        <tbody>
          {FAMILY_ORDER.map((f) => {
            const x = p.families[f]
            return (
              <tr key={f}><td>{x.ko}{x.variant ? ` (${layoutKo(x.variant)})` : ''}</td><td><Chip s={x.status} /></td>
                <td>{x.rules.map((rid, i) => <div key={i}><code>{rid}</code> {x.reasons[i]}</div>)}</td>
                <td>{x.expected_loss.join(' / ') || '—'}</td><td>{x.requirements.join(' / ') || '—'}</td></tr>
            )
          })}
        </tbody>
      </table>
    </details>
  )
}

// ---------------------------------------------------------------- a representation card with inspector A–E

function PreservationTable({ lab, item }: { lab: Lab; item: RepresentationItem }) {
  if (!item.preservation) return null
  const rows = corrected(item.preservation, lab.corrections[item.family])
  const lost = essentialLost(item.preservation, lab.corrections[item.family])
  return (
    <div className="dl-pres">
      <table className="ev-table dl-table">
        <thead><tr><th>요소</th><th>자동 검사</th><th>근거</th><th>연구자 판정</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.component} className={item.preservation!.essential.includes(r.component) ? 'dl-ess' : undefined}>
              <td>{COMPONENT_KO[r.component]}{item.preservation!.essential.includes(r.component) ? ' *' : ''}</td>
              <td><Chip s={r.automatic} /></td>
              <td className="hint">{BASIS_KO[r.basis] ?? r.basis}{r.note ? ` — ${r.note}` : ''}</td>
              <td>
                <select value={lab.corrections[item.family]?.[r.component] ?? ''} aria-label={`${COMPONENT_KO[r.component]} 연구자 판정`}
                  onChange={(e) => lab.correct(item.family, r.component, (e.target.value || null) as PreservationStatus | null)}>
                  <option value="">(자동 그대로)</option>
                  {STATUSES.map((s) => <option key={s} value={s}>{STATUS_KO[s]}</option>)}
                </select>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className={lost.length ? 'dl-lost' : 'hint'}>
        {lost.length ? `⚠ 본질 의미 손실: ${lost.map((c) => COMPONENT_KO[c as Component]).join(', ')}` : '본질 요소 손실 없음 (휴리스틱 기준)'}
        {item.preservation.constraints_violated.length > 0 && ` · 제약 위반: ${item.preservation.constraints_violated.join(', ')}`}
      </p>
    </div>
  )
}

function FamilyCard({ lab, item, r, d, turns }: { lab: Lab; item: RepresentationItem; r: DesignResult; d: Decomposition; turns: ScriptTurn[] }) {
  const [variant, setVariant] = useState<'icon_only' | 'icon_label' | 'icon_relation'>('icon_label')
  const verification = lab.verifications.find((v) => v.family === item.family && (v.run ?? null) === (r.run ?? null))
  const unsupported = item.status === 'unsupported'
  const p = item.properties
  return (
    <section className={`xg-cell dl-card dl-card--${item.plan.status}${item.status === 'invalid' ? ' xg-cell--invalid' : ''}`} aria-label={item.ko}>
      <h3>{item.ko} <Chip s={item.plan.status} />{item.plan.baseline && <span className="xs-ready__badge">비교 기준</span>}</h3>
      {item.family === 'symbolic' && !unsupported && (
        <span className="seg" role="group" aria-label="기호 변형">
          {(['icon_only', 'icon_label', 'icon_relation'] as const).map((v) => (
            <button key={v} type="button" className={`seg__btn${variant === v ? ' is-active' : ''}`} onClick={() => setVariant(v)}>
              {v === 'icon_only' ? '아이콘만' : v === 'icon_label' ? '아이콘+라벨' : '아이콘+관계'}
            </button>
          ))}
        </span>
      )}
      <div className="xg-cue"><DesignCue item={item} symbolicVariant={variant} /></div>
      {!unsupported && p && (
        <dl className="xg-meta">
          <dt title="명세에서 센 값 (측정된 기술적 속성)">측정 속성</dt>
          <dd>어절 {p.words} · 글자 {p.chars} · 시각 요소 {p.visual_elements} · 관계 {p.relationships} · 배치 {p.spatial}{p.dictated_words ? ` · 대신 정해 주는 어절 ${p.dictated_words}` : ''}</dd>
        </dl>
      )}
      {(item.issues.length > 0 || item.error) && (
        <ul className="xg-warn">
          {item.error && <li>⛔ {errorKo(item.error)}</li>}
          {item.issues.map((w) => <li key={w}>⚠ {w}</li>)}
        </ul>
      )}
      {!unsupported && <PreservationTable lab={lab} item={item} />}
      <details className="gi-sec">
        <summary>설명·근거 살펴보기 (A–E)</summary>
        <h4>A. 왜 이 제안인가</h4>
        <p className="hint">행동 {d.action_ko}{d.secondary_action_ko ? ` · ${d.secondary_action_ko}` : ''} · 근거 {r.suggestion.evidence_utterance_ids.join(', ')}
          {' '}· 주장 관찰 {d.claim_counts.observed} / 추정 {d.claim_counts.inferred} / 가설 {d.claim_counts.hypothetical} · 불확실 {d.uncertainty.join(' / ') || '—'}</p>
        {r.suggestion.evidence_utterance_ids.map((id) => <div key={id} className="cue-evidence__row"><span className="cue-chip">{id}</span> {turns.find((t) => t.id === id)?.text}</div>)}
        <h4>B. 왜 이 표현을 고려했나 (설계 가설)</h4>
        <ul>{item.plan.rules.map((rid, i) => <li key={i}><code>{rid}</code> {item.plan.reasons[i]} <span className="hint">— {r.plan.rules[rid]?.text}</span></li>)}</ul>
        <p className="hint">본질 의미: {d.essential_meaning.join(' / ')} · 생성 방식: {item.plan.generator}{item.plan.familiarity ? ` · 기호 친숙도: 검증 안 됨` : ''}</p>
        <h4>C. 어떻게 부호화했나</h4>
        {unsupported ? <p className="hint">부호화하지 않음 (지원 안 함).</p> : (
          <table className="ev-table dl-table"><thead><tr><th>의미 요소</th><th>표현 요소</th><th>출처</th></tr></thead>
            <tbody>{encodingMap(item, d).map((row, i) => <tr key={i}><td>{row.component}</td><td>{row.element}</td><td className="hint">{row.source}</td></tr>)}</tbody></table>
        )}
        <p className="hint">설계상 생략·단순화: {item.plan.expected_loss.join(' / ') || '—'}</p>
        <h4>D. 무엇을 오해할 수 있나</h4>
        <ul>
          {item.preservation?.essential_lost.map((c) => <li key={c}>본질 요소 빠짐: {COMPONENT_KO[c]}</li>)}
          {item.family === 'symbolic' && <li>아이콘 의미는 참가자에게 검증되지 않았음 (허용 목록의 고정 대응일 뿐)</li>}
          {(item.family === 'scaffold' || item.family === 'full_response') && <li>사용자의 말을 {p?.dictated_words ?? 0}어절 정해 줌 — 그대로 따라 말할 가능성은 측정되지 않음</li>}
          {item.spec?.hedge && <li>'?' 표지가 불확실성으로 읽힐지 검증되지 않음</li>}
          {item.model_fit_note && <li>모델의 가설 (검증 안 됨): {item.model_fit_note}</li>}
          {item.issues.map((w) => <li key={w}>{w}</li>)}
        </ul>
        <h4>E. 실제로 무엇이 실행되었나</h4>
        <p className="hint">모델 {r.model} · 부호화 프롬프트 {r.prompt_version} · 계획 규칙 {r.plan.version} · 캐시 {r.cache_status ?? '—'}{r.run ? ` · 실행 ${r.run}` : ''} ·
          부호화 {r.cached ? '캐시' : `${r.latency_ms ?? '—'} ms`} · 검증 {r.validation_ms ?? '—'} ms · <DisplayLatency r={r} /></p>
        <TraceView traceId={r.trace_id} title="부호화 요청 (실제 전송 본문)" />
        <TraceView traceId={lab.decomp?.trace_id} title="의미 분해 요청 (실제 전송 본문)" />
        {!unsupported && (
          <div className="dl-verify">
            <button type="button" className="btn btn--small btn--ghost" disabled={!!lab.busy} onClick={() => void lab.verify(item.family)}>모델에게 의미 보존 검토 요청 (verify-v1)</button>
            {verification && (
              <div className="dl-verify__out">
                <p className="hint">{verification.disclaimer} {verification.described_as && `모델이 본 묘사: "${verification.described_as}"`}</p>
                {verification.status === 'ok' ? (
                  <ul>{verification.verdicts.map((v, i) => <li key={i}>{COMPONENT_KO[v.component]}: <Chip s={v.status} /> {v.note}</li>)}</ul>
                ) : <p className="alert">검토 실패: {verification.error}</p>}
                <TraceView traceId={verification.trace_id} title="검토 요청" />
              </div>
            )}
          </div>
        )}
      </details>
      <textarea className="xg-note" rows={2} maxLength={800} placeholder="연구자 메모 (이 형식)" value={lab.notes[item.family] ?? ''}
        onChange={(e) => lab.setNotes((n) => ({ ...n, [item.family]: e.target.value }))} />
    </section>
  )
}

// ---------------------------------------------------------------- participant preview

function MeasuredFrame({ device, children, onMeasure }: { device: DeviceId; children: ReactNode; onMeasure?: (px: number, pct: number) => void }) {
  const frame = useRef<HTMLDivElement>(null)
  const inner = useRef<HTMLDivElement>(null)
  const [m, setM] = useState<string>('—')
  useLayoutEffect(() => {
    const measure = () => {
      if (!frame.current || !inner.current) return
      const f = frame.current.getBoundingClientRect()
      const c = inner.current.getBoundingClientRect()
      const px = Math.round(c.width * c.height)
      const pct = f.width * f.height ? (100 * px) / (f.width * f.height) : 0
      setM(`단서 영역 ${Math.round(c.width)}×${Math.round(c.height)} px (프레임의 ${pct.toFixed(0)}%)${c.height > f.height + 1 ? ' · 넘침' : ''}`)
      onMeasure?.(px, pct)
    }
    measure()
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(measure) : null
    if (ro && inner.current) ro.observe(inner.current)
    return () => ro?.disconnect()
  }, [children, device, onMeasure])
  return (
    <figure className="dl-fig">
      <div ref={frame} className={`dl-frame dl-frame--${device}`}><div ref={inner} className="dl-frame__cue">{children}</div></div>
      <figcaption className="hint">{m} (브라우저 측정)</figcaption>
    </figure>
  )
}

function DeliveryPreview({ item, previous, delivery, reduced, levels, device, onMeasure }: {
  item: RepresentationItem; previous: RepresentationItem | null; delivery: Delivery; reduced: boolean
  levels: { level: number; text: string }[]; device: DeviceId; onMeasure?: (px: number, pct: number) => void
}) {
  const [state, setState] = useState<{ show: 'current' | 'previous' | 'none'; opacity: number; transition: number }>({ show: 'current', opacity: 1, transition: 0 })
  const [open, setOpen] = useState(1)
  const [play, setPlay] = useState(0)
  useEffect(() => {
    const steps = deliverySchedule(delivery, { reducedMotion: reduced })
    const timers = steps.map((s) => window.setTimeout(() => setState({ show: s.show, opacity: s.opacity, transition: s.transition_ms }), s.at_ms))
    return () => timers.forEach((t) => window.clearTimeout(t))
  }, [delivery, reduced, play, item])
  const shown = state.show === 'previous' ? previous : state.show === 'current' ? item : null
  const times = deliveryTimes(deliverySchedule(delivery, { reducedMotion: reduced }))
  return (
    <div className="dl-deliv">
      <MeasuredFrame device={device} onMeasure={onMeasure}>
        <div style={{ opacity: state.opacity, transition: `opacity ${state.transition}ms ease` }}>
          {delivery === 'progressive' ? (
            <div className="xs-prog">{levels.filter((l) => l.level <= open).map((l) => <p key={l.level} className={`xs-prog__level${l.level === 1 ? ' xs-prog__level--compact' : ' xs-prog__level--context'}`}>{l.text}</p>)}</div>
          ) : shown ? <DesignCue item={shown} /> : state.show === 'previous' ? <span className="hint">(이전 단서 없음)</span> : null}
        </div>
      </MeasuredFrame>
      <div className="lab-row">
        <button type="button" className="spk-btn" onClick={() => { setOpen(1); setPlay((p) => p + 1) }}>▶ 다시 재생</button>
        {delivery === 'progressive' && open < levels.length && <button type="button" className="spk-btn" onClick={() => setOpen((o) => o + 1)}>더 보기 ▾</button>}
        <span className="hint">애니메이션 {times.animation_ms} ms · 표시 {times.display_ms === null ? '계속' : `${(times.display_ms / 1000).toFixed(1)} s`} (설계 값){reduced ? ' · 동작 줄이기' : ''}</span>
      </div>
    </div>
  )
}

export function ParticipantPreview({ lab, r, d, onMeasure }: { lab: Lab; r: DesignResult; d: Decomposition; onMeasure: (f: FamilyId, px: number, pct: number) => void }) {
  const available = FAMILY_ORDER.filter((f) => r.representations[f]?.spec)
  const [picked, setPicked] = useState<FamilyId[]>(() => available.slice(0, 2))
  const [delivery, setDelivery] = useState<Delivery>('static')
  const [simReduced, setSimReduced] = useState(false)
  const reduced = simReduced || reducedMotionQuery()
  const levels = progressiveLevels(r, d)
  const prevOf = (f: FamilyId) => lab.previous?.representations[f] ?? null
  return (
    <section className="lab-panel dl-preview" aria-label="참가자 미리보기">
      <div className="lab-panel__bar">
        <h2>참가자 미리보기 — 단서만</h2>
        <span className="hint">모의 화면입니다. 실제 AR 기기 조건을 검증한 것이 아닙니다.</span>
      </div>
      <div className="lab-row">
        <label className="hint">화면 <select value={lab.device} onChange={(e) => lab.replan({ device: e.target.value as DeviceId })}>{DEVICES.map((x) => <option key={x.id} value={x.id}>{x.ko}</option>)}</select></label>
        <label className="hint">나타나는 방식 <select value={delivery} onChange={(e) => setDelivery(e.target.value as Delivery)}>{(Object.keys(DELIVERY_KO) as Delivery[]).map((k) => <option key={k} value={k}>{DELIVERY_KO[k]}</option>)}</select></label>
        <label className="lab-check lab-check--inline"><input type="checkbox" checked={simReduced} onChange={(e) => setSimReduced(e.target.checked)} /> 동작 줄이기 흉내{reducedMotionQuery() ? ' (시스템 설정 켜짐)' : ''}</label>
      </div>
      <div className="xp__switch" role="group" aria-label="비교할 형식">
        {available.map((f) => (
          <button key={f} type="button" className={`seg__btn${picked.includes(f) ? ' is-active' : ''}`}
            onClick={() => setPicked((p) => p.includes(f) ? p.filter((x) => x !== f) : [...p, f].slice(-3))}>{r.representations[f]!.ko.split('. ')[1] ?? f}</button>
        ))}
      </div>
      {delivery === 'contextual' && <p className="hint">맥락 갱신: 이전에 고정했던 제안의 같은 형식 단서가 먼저 보이고, 새 단서로 교체됩니다{lab.previous ? '' : ' (이전 제안이 아직 없음)'}.</p>}
      <div className="dl-side">
        {picked.filter((f) => r.representations[f]?.spec).map((f) => (
          <div key={f}>
            <p className="hint">{r.representations[f]!.ko}</p>
            <DeliveryPreview item={r.representations[f]!} previous={prevOf(f)} delivery={delivery} reduced={reduced} levels={levels} device={lab.device}
              onMeasure={(px, pct) => onMeasure(f, px, pct)} />
          </div>
        ))}
      </div>
    </section>
  )
}

// ---------------------------------------------------------------- the lab

export function DesignLabView({ lab, scriptId, turn, assisted, selected, turns }: {
  lab: Lab; scriptId: string; turn: number; assisted: Speaker; selected: Candidate | null; turns: ScriptTurn[]
}) {
  const [view, setView] = useState<'research' | 'participant'>('research')
  const areas = useRef(new Map<FamilyId, { px: number; pct: number }>())
  const r = lab.design?.status === 'ok' ? lab.design : null
  const d = lab.decomp?.decomposition ?? null
  const lockedHere = lab.target && lab.target.script === scriptId && lab.target.turn === turn && lab.target.assisted === assisted
    && selected !== null && lab.target.suggestion.action === selected.action
  return (
    <section className="lab-panel dl" aria-label="표현 설계 공간">
      <div className="lab-panel__bar">
        <h2>⑦ 표현 설계 공간 — 의미 분해 → 표현 계획 → 부호화 → 의미 보존 검사</h2>
        {lab.busy && <span className="pill pill--warn">{lab.busy}</span>}
      </div>
      <p className="hint">같은 제안 하나를 고정하고, 그 의미를 요소로 나눈 뒤 형식마다 무엇이 남고 빠지는지 봅니다. 규칙은 검증된 원칙이 아니라 설계 가설이며,
        검사는 휴리스틱입니다. 이해·주의·주도권은 참가자 연구 없이는 알 수 없습니다.</p>
      {lab.error && <p className="alert" role="alert">{lab.error} <button type="button" className="alert__close" onClick={lab.dismissError}>×</button></p>}
      <div className="lab-row">
        <button type="button" className="btn btn--primary btn--small" disabled={!selected || !!lab.busy || turn < 1}
          onClick={() => selected && void lab.lock({ script: scriptId, turn, assisted, suggestion: selected })}>
          {lockedHere ? '다시 고정 (같은 제안)' : '선택한 제안 고정 → 의미 분해'}
        </button>
        <button type="button" className="btn btn--small" disabled={!lab.decomp || lab.decomp.status !== 'ok' || !!lab.busy} onClick={lab.regenerate}
          title="같은 제안, 같은 의미 분해로 표현만 새로 생성 (새 실행 namespace)">표현 다시 생성</button>
        {lab.target && !lockedHere && <span className="pill">다른 시점·제안이 고정되어 있음 (t{lab.target.turn})</span>}
        <span className="seg" role="group" aria-label="보기">
          <button type="button" className={`seg__btn${view === 'research' ? ' is-active' : ''}`} onClick={() => setView('research')}>연구자 보기</button>
          <button type="button" className={`seg__btn${view === 'participant' ? ' is-active' : ''}`} onClick={() => setView('participant')}>참가자 미리보기</button>
        </span>
        <button type="button" className="btn btn--small btn--ghost" disabled={!lab.decomp}
          onClick={() => lab.exportJson([...areas.current.entries()].map(([family, a]) => ({ family, device: lab.device, area_px: a.px, area_pct: a.pct })))}>JSON 내보내기</button>
      </div>
      {!selected && <p className="hint">③에서 사회적 제안을 하나 고르세요.</p>}
      {view === 'research' && <SuggestionPanel lab={lab} turns={turns} />}
      {r && d && view === 'research' && (
        <>
          <PlanPanel lab={lab} r={r} />
          <p className="hint">설계 #{lab.history.length + 1}{r.run ? ` (다시 생성: ${r.run})` : ''} · 화면 {r.plan.device_profile.ko} · 부호화 {r.cached ? '캐시' : `${r.latency_ms} ms`} · <DisplayLatency r={r} /></p>
          <div className="xg-grid">
            {FAMILY_ORDER.map((f) => r.representations[f] && <FamilyCard key={`${f}-${r.trace_id}`} lab={lab} item={r.representations[f]!} r={r} d={d} turns={turns} />)}
          </div>
          <textarea className="xg-note" rows={2} maxLength={2000} placeholder="연구자 메모 (이 제안 전체)" value={lab.notes.general ?? ''}
            onChange={(e) => lab.setNotes((n) => ({ ...n, general: e.target.value }))} />
          <DensityPanel lab={lab} d={d} />
        </>
      )}
      {r && d && view === 'participant' && <ParticipantPreview lab={lab} r={r} d={d} onMeasure={(f, px, pct) => areas.current.set(f, { px, pct })} />}
      {lab.design?.status === 'error' && <p className="alert">표현 생성 오류: {lab.design.error}</p>}
    </section>
  )
}
