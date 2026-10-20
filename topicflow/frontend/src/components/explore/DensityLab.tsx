// Encoding density × modality × linguistic granularity for the ONE locked suggestion of the Representation Design
// Lab. Three independent controls filter the server's matrix; only valid combinations are drawn, unsupported ones are
// listed with their reason (nothing is filled in for completeness). Each cell shows the participant-facing cue, its
// semantic coverage contract and a four-part inspector: why this density, why this modality, how the meaning is
// encoded, and what actually ran. System records (rules, checks, trace) are kept apart from model-written words.

import { useState } from 'react'
import {
  CELL_STATUS_KO, COVERAGE_KO, DENSITIES, DENSITY_KO, GRANULARITIES, GRANULARITY_KO, MODALITIES, MODALITY_KO, RULE_KIND_KO,
  cellTitle, checkKo, coverageRows, encodingRows, filterCells, isFlowSpec, isIconSpec, isTextSpec,
  type DensityCell, type DensityFilter, type DensityResult, type MeaningComponent,
} from '../../explore/density'
import type { Decomposition } from '../../explore/design'
import type { DesignLab as Lab } from '../../hooks/useDesignLab'
import { TraceView } from './Inspector'
import { IconOnlyCue, IconTextCue, PictoFlowCue } from './Pictographs'

const LIMIT_KEYS: { key: string; ko: string; def: number }[] = [
  { key: 'phrase_max_words', ko: '구 최대 어절', def: 6 },
  { key: 'sentence_max_words', ko: '한 문장 최대 어절', def: 25 },
  { key: 'two_sentences_max_words', ko: '두 문장 최대 어절', def: 40 },
]

function toggle<T>(list: T[], x: T): T[] {
  return list.includes(x) ? list.filter((y) => y !== x) : [...list, x]
}

/** Participant-facing part only. Text-free conditions render no text at all (tested). */
export function CellCue({ cell }: { cell: DensityCell }) {
  const s = cell.spec
  if (!s) return <p className="hint">{cell.reason || '표현 없음'}</p>
  if (isFlowSpec(s)) return <PictoFlowCue spec={s} />
  if (isIconSpec(s)) return cell.modality === 'icon_only' ? <IconOnlyCue spec={s} /> : <IconTextCue spec={s} />
  if (isTextSpec(s)) {
    if (cell.baseline) return <div className="xs-ready"><span className="xs-ready__badge">완성 응답 · 비교 기준</span><p>“{s.text}”</p></div>
    return s.sentences
      ? <div className="dc-text">{s.sentences.map((x, i) => <p key={i}>{x.text}</p>)}</div>
      : <p className={`dc-text dc-text--${s.form}`}>{s.text}</p>
  }
  return null
}

function Props({ c }: { c: DensityCell }) {
  const p = c.properties
  if (!p) return null
  return (
    <p className="hint dc-props" title="명세에서 센 값 (측정된 기술적 속성, 이해도가 아님)">
      보이는 글 {p.visible_text ? '있음' : '없음'} · 글자 {p.chars} · 어절 {p.words} · 문장 {p.sentence_count} · 아이콘 {p.icon_count}
      {' '}· 관계 {p.relationship_count}{p.relationships.length ? ` (${p.relationships.map((r) => `${r.op}${r.directed ? '→' : '—'}`).join(', ')})` : ''}
      {' '}· 묶음 {p.group_count}{p.ambiguity ? ' · 모호함 있음' : ''}
    </p>
  )
}

function CoverageTable({ c, comps }: { c: DensityCell; comps: MeaningComponent[] }) {
  const rows = coverageRows(c, comps)
  if (!rows.length) return null
  return (
    <table className="ev-table dl-table dc-cov">
      <thead><tr><th>의미 요소</th><th>이 표현</th><th>이유</th></tr></thead>
      <tbody>
        {rows.filter((r) => r.status !== 'not_intended').map((r) => (
          <tr key={r.component.id} className={r.component.essential ? 'dl-ess' : undefined}>
            <td>{r.component.text}{r.component.essential ? ' *' : ''} <span className="hint">{r.component.id}</span></td>
            <td><span className={`dc-cov__s dc-cov__s--${r.status}`}>{COVERAGE_KO[r.status]}</span></td>
            <td className="hint">{r.reason}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function RuleList({ ids, rules }: { ids: string[]; rules: DensityResult['config']['rules'] }) {
  return (
    <ul>{ids.map((id) => rules[id]
      ? <li key={id}><code>{id}</code> <span className={`dc-kind dc-kind--${rules[id].kind}`}>{RULE_KIND_KO[rules[id].kind] ?? rules[id].kind}</span> {rules[id].text} <span className="hint">{rules[id].refs.join(', ')}</span></li>
      : <li key={id}><code>{id}</code></li>)}</ul>
  )
}

function Inspector({ c, r, comps, lab }: { c: DensityCell; r: DensityResult; comps: MeaningComponent[]; lab: Lab }) {
  const name = (id: string) => comps.find((m) => m.id === id)?.text ?? id
  const cov = c.coverage
  const densityRules = c.rules.filter((x) => x.startsWith('DR'))
  const modalityRules = c.rules.filter((x) => !x.startsWith('DR'))
  return (
    <>
      <details className="gi-sec">
        <summary>왜 이 밀도인가</summary>
        {c.density ? (
          <>
            <p className="hint">밀도 {DENSITY_KO[c.density]} — 계획된 요소: {c.intended.map(name).join(' · ')}</p>
            <p className="hint">본질 요소: {(cov?.essential_components ?? []).filter((x) => c.intended.includes(x)).map(name).join(' · ') || '—'}
              {' '}/ 선택 요소: {(cov?.optional_components ?? []).filter((x) => c.intended.includes(x)).map(name).join(' · ') || '—'}</p>
            <p className="hint">담음: {cov?.included_components.map(name).join(' · ') || '—'} · 일부: {cov?.partially_included.map(name).join(' · ') || '—'}
              {' '}· 빠짐: {cov?.omitted_components.map((o) => name(o.component)).join(' · ') || '—'}</p>
          </>
        ) : <p className="hint">비교 기준 (밀도 조건이 아님): 사용자가 그대로 말할 완성 응답.</p>}
        <RuleList ids={densityRules} rules={r.config.rules} />
      </details>
      <details className="gi-sec">
        <summary>왜 이 양식인가</summary>
        <p className="hint">양식 {MODALITY_KO[c.modality]}{c.granularity ? ` · ${GRANULARITY_KO[c.granularity]}` : ''} · 생성 {c.generator ?? '—'}</p>
        <RuleList ids={modalityRules} rules={r.config.rules} />
        {isFlowSpec(c.spec) && c.spec.ambiguities.length > 0 && <ul>{c.spec.ambiguities.map((a) => <li key={a}>모호할 수 있음: {a}</li>)}</ul>}
        {cov && cov.omitted_components.length > 0 && <ul>{cov.omitted_components.map((o) => <li key={o.component}>이 양식이 담지 못함: {name(o.component)} — {o.reason}</li>)}</ul>}
        {cov && cov.contradicted_components.length > 0 && <p className="dl-lost">제약 위반 (휴리스틱): {cov.contradicted_components.join(', ')}</p>}
      </details>
      <details className="gi-sec">
        <summary>의미를 어떻게 부호화했나</summary>
        <table className="ev-table dl-table"><thead><tr><th>표현 요소</th><th>담는 의미</th><th>메모</th></tr></thead>
          <tbody>{encodingRows(c, comps).map((x, i) => <tr key={i}><td>{x.element}</td><td>{x.carries}</td><td className="hint">{x.note}</td></tr>)}</tbody></table>
        {c.granularity === 'two_sentences' && <p className="hint">둘째 문장이 필요한 이유: 계획상 둘째 문장 요소 {r.selection.high.sentence_2.map(name).join(' · ')} (첫 문장에 없는 의미)</p>}
        {isFlowSpec(c.spec) && <p className="hint">글 없이는 전할 수 없는 것: 이유, 조건, 본질 진술의 말뜻 — 생략으로 보고됨. 연산자 선택: {c.spec.operator_reason}</p>}
        <p className="hint">포함 여부는 어휘·허용 목록 휴리스틱입니다 ({cov?.basis ?? '—'}). 이해를 검증한 것이 아닙니다.</p>
      </details>
      <details className="gi-sec">
        <summary>실제 생성 기록</summary>
        <p className="hint">시스템 기록 — 프롬프트 {r.prompt_version} · 그림 문법 {r.config.picto_version} · 모델 {r.model} · 캐시 {r.cache_status ?? '—'}{r.run ? ` · 실행 ${r.run}` : ''}
          {' '}· 글 생성 {r.cached ? '캐시' : `${r.latency_ms ?? '—'} ms`} · 검사 {r.validation_ms ?? '—'} ms
          {r.requested_at !== undefined && r.received_at !== undefined ? ` · 요청→응답 ${(r.received_at - r.requested_at).toFixed(0)} ms` : ''}</p>
        {c.generator?.startsWith('deterministic') && <p className="hint">이 칸은 모델 호출 없이 고정 어휘·규칙으로 만들어졌습니다.</p>}
        {c.generator?.startsWith('model') && r.generated && (
          <>
            <p className="hint">모델이 쓴 글 (가공 전, 모델 출력):</p>
            <pre className="ev-pre">{JSON.stringify(r.generated, null, 1)}</pre>
          </>
        )}
        {(c.errors.length > 0 || c.warnings.length > 0) && <p className="hint">검사 결과: {[...c.errors, ...c.warnings].map(checkKo).join(' / ')}</p>}
        <TraceView traceId={r.trace_id} title="밀도 글 요청 (실제 전송 본문: 의미 분해 + 요소 계획)" />
        <TraceView traceId={lab.decomp?.trace_id} title="의미 분해 요청 (실제 전송 본문: 대화 맥락)" />
      </details>
    </>
  )
}

function CellCard({ c, r, comps, lab, pinned, onPin }: { c: DensityCell; r: DensityResult; comps: MeaningComponent[]; lab: Lab; pinned: boolean; onPin: () => void }) {
  return (
    <section className={`xg-cell dc-card dc-card--${c.status}`} aria-label={cellTitle(c)}>
      <h3>{cellTitle(c)} <span className={`dl-chip dc-st--${c.status}`}>{CELL_STATUS_KO[c.status]}</span>
        {c.baseline && <span className="xs-ready__badge">비교 기준</span>}</h3>
      <div className="xg-cue dc-cue"><CellCue cell={c} /></div>
      <Props c={c} />
      {(c.errors.length > 0 || c.warnings.length > 0 || (c.reason && c.status !== 'ok')) && (
        <ul className="xg-warn">
          {c.status !== 'ok' && c.reason && <li>{c.status === 'ambiguous' ? '⚠' : 'ℹ'} {c.reason}</li>}
          {c.errors.map((e) => <li key={e}>⛔ {checkKo(e)}</li>)}
          {c.warnings.map((w) => <li key={w}>⚠ {checkKo(w)}</li>)}
        </ul>
      )}
      <CoverageTable c={c} comps={comps} />
      <Inspector c={c} r={r} comps={comps} lab={lab} />
      <button type="button" className={`btn btn--small btn--ghost${pinned ? ' is-active' : ''}`} onClick={onPin}>{pinned ? '비교에서 빼기' : '나란히 비교에 고정'}</button>
    </section>
  )
}

export function DensityPanel({ lab, d }: { lab: Lab; d: Decomposition }) {
  const [filter, setFilter] = useState<DensityFilter>({ modalities: [...MODALITIES], densities: [...DENSITIES], granularities: [...GRANULARITIES] })
  const [limits, setLimits] = useState<Record<string, number>>(Object.fromEntries(LIMIT_KEYS.map((l) => [l.key, l.def])))
  const [pinned, setPinned] = useState<string[]>([])
  const r = lab.density
  const comps = r?.components ?? []
  const { shown, unsupported } = r ? filterCells(r.cells, filter) : { shown: [], unsupported: [] }
  const pinnedCells = r ? pinned.map((id) => r.cells.find((c) => c.id === id)).filter((c): c is DensityCell => !!c && !!c.spec) : []
  const canRun = lab.design?.status === 'ok' && !lab.densityBusy && !lab.busy
  return (
    <section className="lab-panel dc" aria-label="부호화 밀도와 양식">
      <div className="lab-panel__bar">
        <h2>⑧ 부호화 밀도 × 양식 × 언어 단위 — 같은 고정 제안 ({d.action_ko} · {d.referent})</h2>
        {lab.densityBusy && <span className="pill pill--warn">밀도별 글 생성 중</span>}
      </div>
      <p className="hint">밀도는 글 길이가 아니라 '어떤 의미 요소를 담으려 하는가'입니다 (낮음 ⊂ 중간 ⊂ 높음, 같은 의미 분해에서 선택). 문장 수와 어절 수는 따로 잰
        언어 변수입니다. 아이콘만·아이콘+글·글 없는 흐름은 서로 다른 비교 조건이며, 아이콘의 의미는 참가자에게 검증되지 않았습니다.
        Janaka 외(CHI 2023)의 'encoding density'(아이콘 하나가 대신하는 단어 수)와는 다른 개념입니다.</p>
      <div className="lab-row">
        {LIMIT_KEYS.map((l) => (
          <label key={l.key} className="hint">{l.ko} <input type="number" min={1} max={60} value={limits[l.key]} className="dc-num"
            onChange={(e) => setLimits((x) => ({ ...x, [l.key]: Number(e.target.value) || l.def }))} /></label>
        ))}
        <button type="button" className="btn btn--primary btn--small" disabled={!canRun} onClick={() => { setPinned([]); void lab.densify(limits) }}
          title="한 번의 모델 호출로 중간·높은 밀도 글을 쓰고, 낮은 밀도 글·아이콘·흐름은 규칙으로 만듭니다">
          {r ? '다시 생성 (현재 한도)' : '밀도·양식 비교 생성'}
        </button>
        {!lab.design && <span className="hint">먼저 제안을 고정하세요.</span>}
      </div>
      {r && (
        <>
          <div className="dc-filters">
            <fieldset><legend>부호화 양식</legend>{MODALITIES.map((m) => (
              <label key={m} className="lab-check lab-check--inline"><input type="checkbox" checked={filter.modalities.includes(m)}
                onChange={() => setFilter((f) => ({ ...f, modalities: toggle(f.modalities, m) }))} /> {MODALITY_KO[m]}</label>))}
              <span className="hint">다른 시각 형식(관계도·구조·그림 장면)은 위 ⑦의 카드에서</span></fieldset>
            <fieldset><legend>의미 밀도</legend>{DENSITIES.map((x) => (
              <label key={x} className="lab-check lab-check--inline"><input type="checkbox" checked={filter.densities.includes(x)}
                onChange={() => setFilter((f) => ({ ...f, densities: toggle(f.densities, x) }))} /> {DENSITY_KO[x]}</label>))}</fieldset>
            <fieldset><legend>언어 단위 (글·라벨에만 해당)</legend>{GRANULARITIES.map((g) => (
              <label key={g} className="lab-check lab-check--inline"><input type="checkbox" checked={filter.granularities.includes(g)}
                onChange={() => setFilter((f) => ({ ...f, granularities: toggle(f.granularities, g) }))} /> {GRANULARITY_KO[g]}</label>))}</fieldset>
          </div>
          {r.status === 'partial' && <p className="alert">밀도별 글 생성 실패 ({r.text_error}) — 규칙으로 만드는 칸만 표시합니다.</p>}
          {pinnedCells.length > 0 && (
            <div className="dc-compare" aria-label="나란히 비교">
              <p className="hint">나란히 비교 — 같은 고정 제안, 참가자에게 보이는 부분만</p>
              <div className="dl-side">
                {pinnedCells.map((c) => (
                  <figure key={c.id} className="dl-fig">
                    <div className="dl-frame dl-frame--phone_overlay"><div className="dl-frame__cue"><CellCue cell={c} /></div></div>
                    <figcaption className="hint">{cellTitle(c)} · 담음 {c.coverage?.included_components.length ?? 0} / 일부 {c.coverage?.partially_included.length ?? 0} / 빠짐 {c.coverage?.omitted_components.length ?? 0}</figcaption>
                  </figure>
                ))}
              </div>
            </div>
          )}
          <div className="xg-grid">
            {shown.map((c) => <CellCard key={c.id} c={c} r={r} comps={comps} lab={lab} pinned={pinned.includes(c.id)}
              onPin={() => setPinned((p) => p.includes(c.id) ? p.filter((x) => x !== c.id) : [...p, c.id].slice(-4))} />)}
          </div>
          {unsupported.length > 0 && (
            <details className="gi-sec" open>
              <summary>만들지 않은 조합 ({unsupported.length}) — 의미나 구조상 맞지 않음</summary>
              <ul>{unsupported.map((c) => <li key={c.id}><b>{cellTitle(c)}</b>: {c.reason}</li>)}</ul>
            </details>
          )}
        </>
      )}
    </section>
  )
}
