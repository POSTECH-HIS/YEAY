// Generation Inspector: collapsible research panels (closed by default). A: conversation evidence, B: the exact model
// requests (fetched on demand from the in-memory trace store; formatted, raw JSON, copy), C: executed pipeline stages,
// D: model-generated explanation (clearly separated from the execution trace), E: per-representation details.
// All text is rendered as React text (never HTML).

import { useState, type ReactNode } from 'react'
import { call } from '../../explore/api'
import { EPISTEMIC_KO, evidenceTurns, pipelineRows, stageLabel, suggestionLayers, type PipelineRow, type ResultStatus } from '../../explore/inspect'
import { DESIGN_BY_KEY, complexityText } from '../../explore/taxonomy'
import type { AnyFormatKey, Candidate, ExplainResult, FullTrace, Provenance, ScriptTurn, Speaker } from '../../explore/types'

export function StatusBadge({ status, busy }: { status: ResultStatus | null; busy?: boolean }) {
  if (busy) return <span className="gi-badge gi-badge--processing">처리 중</span>
  if (!status) return null
  return <span className={`gi-badge gi-badge--${status.kind}`} title={status.detail}>{status.label}</span>
}

function CopyButton({ text, label = '복사' }: { text: string; label?: string }) {
  const [done, setDone] = useState(false)
  return (
    <button type="button" className="spk-btn" onClick={(e) => {
      e.preventDefault() // inside a <summary>: copy without toggling the panel
      e.stopPropagation()
      void navigator.clipboard?.writeText(text).then(() => { setDone(true); window.setTimeout(() => setDone(false), 1200) }).catch(() => undefined)
    }}>{done ? '복사됨' : label}</button>
  )
}

/** Exact model requests of one result, fetched when opened (traces live only in the server's memory, bounded). */
export function TraceView({ traceId, title }: { traceId?: string; title: string }) {
  const [trace, setTrace] = useState<FullTrace | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [raw, setRaw] = useState(false)
  const load = () => {
    if (!traceId || trace || error) return
    call<FullTrace>('GET', `/api/explore/traces/${traceId}`).then(setTrace, (e: Error) => setError(e.message))
  }
  if (!traceId) return <p className="hint">{title}: 이 결과에는 실행 기록이 없어요 (이전 버전 서버의 결과).</p>
  return (
    <details className="gi-trace" onToggle={(e) => (e.currentTarget as HTMLDetailsElement).open && load()}>
      <summary>{title} <span className="hint">trace {traceId}</span></summary>
      {error && <p className="alert">실행 기록을 불러오지 못했어요: {error}</p>}
      {!trace && !error && <p className="hint">불러오는 중…</p>}
      {trace && (
        <>
          <div className="lab-row">
            <span className="seg" role="group" aria-label="보기 형식">
              <button type="button" className={`seg__btn${!raw ? ' is-active' : ''}`} onClick={() => setRaw(false)}>정리된 보기</button>
              <button type="button" className={`seg__btn${raw ? ' is-active' : ''}`} onClick={() => setRaw(true)}>원본 JSON</button>
            </span>
            <CopyButton text={JSON.stringify(trace, null, 2)} label="JSON 복사" />
            {!trace.prompts_captured && <span className="hint">프롬프트 저장이 꺼져 있어요 (EXPLORE_TRACE_PROMPTS=false)</span>}
          </div>
          {raw ? <pre className="ev-pre gi-pre">{JSON.stringify(trace, null, 2)}</pre> : (
            trace.calls.length === 0 ? <p className="hint">모델 호출 없음 (결정적 단계만 실행됨)</p> : trace.calls.map((c, i) => (
              <div key={i} className="gi-call">
                <p><b>{stageLabel(c.stage)}</b> · 프롬프트 {c.prompt_version} · 출력 스키마 {c.schema_id} · 시도 {c.attempts.length}회</p>
                {c.attempts.map((a) => (
                  <div key={a.n} className="gi-attempt">
                    <dl className="xg-meta">
                      <dt>시도</dt><dd>{a.n} · {a.sent_at} · {a.ms ?? '—'} ms{a.error ? ` · 오류 ${a.error}` : ''}</dd>
                      <dt>모델</dt><dd>{a.model}</dd>
                      <dt>파라미터</dt><dd>{Object.entries(a.options).map(([k, v]) => `${k}=${String(v)}`).join(' · ')}{a.keep_alive !== undefined ? ` · keep_alive=${String(a.keep_alive)}` : ''}</dd>
                      <dt>토큰</dt><dd>{a.stats ? `입력 ${a.stats.prompt_tokens ?? '—'} → 출력 ${a.stats.output_tokens ?? '—'}` : '—'}</dd>
                      <dt>스키마 검증</dt><dd>{a.schema_valid === undefined ? '—' : a.schema_valid ? '통과' : `실패: ${(a.validation_errors ?? []).map((v) => `${v.loc ?? ''} ${v.type ?? ''}`).join(', ')}`}</dd>
                    </dl>
                    {a.request?.messages.map((m, j) => (
                      <details key={j} className="gi-msg" open={j === a.request!.messages.length - 1}>
                        <summary>{m.role === 'system' ? '시스템 지시 (프롬프트 템플릿 채움)' : '사용자 메시지 (대화 데이터·구조화 입력)'} · {m.content.length}자 <CopyButton text={m.content} /></summary>
                        <pre className="ev-pre gi-pre">{m.content}</pre>
                      </details>
                    ))}
                    {a.request && (
                      <details className="gi-msg">
                        <summary>출력 스키마 (format) <CopyButton text={JSON.stringify(a.request.format, null, 2)} /></summary>
                        <pre className="ev-pre gi-pre">{JSON.stringify(a.request.format, null, 2)}</pre>
                      </details>
                    )}
                    {a.raw_output !== undefined && (
                      <details className="gi-msg">
                        <summary>모델 원 출력{a.raw_output_truncated ? ' (일부)' : ''} <CopyButton text={a.raw_output} /></summary>
                        <pre className="ev-pre gi-pre">{a.raw_output}</pre>
                      </details>
                    )}
                  </div>
                ))}
              </div>
            ))
          )}
        </>
      )}
    </details>
  )
}

export function PipelineTable({ rows, extra }: { rows: PipelineRow[]; extra?: ReactNode }) {
  if (!rows.length) return <p className="hint">아직 실행된 단계가 없어요.</p>
  return (
    <table className="ev-table gi-pipe">
      <thead><tr><th>결과</th><th>단계</th><th>상태</th><th>ms</th><th>내용</th></tr></thead>
      <tbody>
        {rows.map((r, i) => (
          <tr key={i} className={r.original ? 'gi-pipe__original' : undefined}>
            <td>{r.part}</td>
            <td>{stageLabel(r.stage)}{r.original ? ' (원래 생성 시)' : ''}</td>
            <td><span className={`gi-st gi-st--${r.status}`}>{r.status}</span></td>
            <td>{r.ms ?? '—'}</td>
            <td className="gi-pipe__detail">{r.detail}</td>
          </tr>
        ))}
        {extra}
      </tbody>
    </table>
  )
}

export function EvidencePanel({ turns, turn, assisted, contextIds, candidate, extra }: {
  turns: ScriptTurn[]
  turn: number
  assisted: Speaker
  contextIds: string[]
  candidate: Candidate | null
  extra?: ReactNode // e.g. the evolution state used
}) {
  const view = evidenceTurns(turns, turn, assisted, contextIds, candidate?.evidence_utterance_ids ?? [])
  const cur = view[view.length - 1]
  return (
    <div className="gi-evidence">
      <dl className="xg-meta">
        <dt>현재 턴</dt><dd>t{turn}{cur ? ` · ${cur.speaker} (${cur.role === 'user' ? '지원 대상' : '상대'})` : ''}</dd>
        <dt>지원 대상</dt><dd>{assisted}</dd>
        <dt>모델에 보낸 맥락</dt><dd>{contextIds.length ? `${contextIds[0]}–${contextIds[contextIds.length - 1]} (${contextIds.length}개 발화)` : '—'} · 이후 발화는 보내지 않음</dd>
        <dt>근거 발화 id</dt><dd>{candidate?.evidence_utterance_ids.join(', ') || '—'}</dd>
      </dl>
      {candidate && (
        <ul className="gi-layers">
          {suggestionLayers(candidate).map((l, i) => (
            <li key={i}><span className={`gi-ep gi-ep--${l.epistemic}`}>{EPISTEMIC_KO[l.epistemic]}</span> <b>{l.label}</b> {l.text}</li>
          ))}
        </ul>
      )}
      {view.filter((t) => t.evidence).map((t) => (
        <div key={t.id} className="cue-evidence__row"><span className="cue-chip">{t.id}</span> <span className={`spk spk--${t.speaker} spk--confirmed`}>{t.speaker}</span> {t.text}</div>
      ))}
      {extra}
    </div>
  )
}

const EXPLAIN_KO: Record<string, string> = {
  observed_evidence: '관찰된 근거', interpretation: '해석 (말 이상의 가정)', why_now: '왜 지금', uncertainty: '불확실한 점',
  communicates: '전달하는 정보', preserves: '유지한 것', omits: '빠진 것', ambiguity: '모호함', agency_note: '사용자 말 주도권',
}

export function ExplanationBox({ result, busy, onRequest, label = '모델에게 설명 요청' }: { result: ExplainResult | null; busy: boolean; onRequest: () => void; label?: string }) {
  return (
    <div className="gi-explain">
      {!result && <button type="button" className="btn btn--small btn--ghost" onClick={onRequest} disabled={busy}>{busy ? '설명 생성 중…' : label}</button>}
      {result && result.status === 'error' && <p className="alert">설명 생성 오류: {result.error}</p>}
      {result?.explanation && (
        <>
          <p className="gi-explain__note">⚠ {result.disclaimer}</p>
          <dl className="xg-meta">
            {Object.entries(result.explanation).map(([k, v]) => (
              <div key={k} className="gi-explain__row"><dt>{EXPLAIN_KO[k] ?? k}</dt><dd>{v || '—'}</dd></div>
            ))}
          </dl>
          <p className="hint">{result.cached ? '캐시된 설명' : `${result.latency_ms ?? '—'} ms`} · {result.prompt_version} · trace {result.trace_id ?? '—'}</p>
        </>
      )}
    </div>
  )
}

/** E. Details of one representation: the suggestion it carries, design description, validation, rendering data. */
export function FormatDetails({ k, data, suggestion, explanation, explaining, onExplain }: {
  k: AnyFormatKey
  data: Record<string, unknown> & { status?: string; error?: string | null; warnings?: string[]; model_limitation?: string; topic_kept?: boolean | null; action_kept?: boolean | null; complexity?: Record<string, number> }
  suggestion: Candidate | null
  explanation: ExplainResult | null
  explaining: boolean
  onExplain: () => void
}) {
  const d = DESIGN_BY_KEY.get(k)
  const yn = (v: boolean | null | undefined) => (v === true ? '예' : v === false ? '아니오' : '해당 없음')
  const { status, error, warnings, model_limitation, topic_kept, action_kept, complexity, ...render } = data
  return (
    <details className="gi-format">
      <summary>표현 상세</summary>
      <dl className="xg-meta">
        <dt>기반 제안</dt><dd>{suggestion ? `[${suggestion.category_ko}] ${suggestion.action}` : '—'}</dd>
        {d && <><dt>의도한 기능</dt><dd>{d.function}</dd><dt>표현 전략</dt><dd>{d.strategy}</dd><dt>설계상 유지</dt><dd>{d.preserves}</dd><dt>설계상 생략</dt><dd>{d.omits}</dd></>}
        <dt>원천 개념</dt><dd>{suggestion?.key_terms.join(', ') || '—'}</dd>
        <dt>검증</dt><dd>{String(status ?? '—')}{error ? ` · ${error}` : ''}</dd>
        <dt title="키워드 일치 휴리스틱 (이해 여부 판정 아님)">개념 / 행동 유지*</dt><dd>{yn(topic_kept)} / {yn(action_kept)}</dd>
        <dt>측정된 복잡도</dt><dd>{complexityText(complexity)}</dd>
        <dt>모호함·한계</dt><dd>{[...(warnings ?? []), model_limitation ? `모델 메모: ${model_limitation}` : ''].filter(Boolean).join(' · ') || '표시된 경고 없음'}</dd>
      </dl>
      <details className="gi-msg">
        <summary>렌더링 데이터 (화면을 그린 구조화 데이터)</summary>
        <pre className="ev-pre gi-pre">{JSON.stringify(render, null, 1)}</pre>
      </details>
      <ExplanationBox result={explanation} busy={explaining} onRequest={onExplain} label="이 표현에 대한 모델 설명 요청" />
    </details>
  )
}

/** A-D for one turn. `parts` = the results of this turn in pipeline order. */
export function GenerationInspector({ parts, renderRow, evidence, explanation, status }: {
  parts: { part: string; result: (Provenance & { status?: string }) | null | undefined }[]
  renderRow?: ReactNode // a table row measuring the browser rendering of this result
  evidence: ReactNode
  explanation: ReactNode
  status?: ReactNode
}) {
  const rows = pipelineRows(parts)
  const present = parts.filter((p) => p.result)
  return (
    <section className="lab-panel gi" aria-label="생성 과정 살펴보기">
      <div className="lab-panel__bar">
        <h2>생성 과정 살펴보기 (Generation Inspector)</h2>
        {status}
      </div>
      <p className="hint">실제 실행 기록만 보여 줍니다. 프롬프트는 모델 호출 직전에 보낸 요청 그대로이며, 서버 메모리에만 잠시 보관돼요 (디스크·로그에 저장하지 않음).</p>
      <details className="gi-sec">
        <summary>A. 대화 근거 — 어떤 발화를 근거로 썼나</summary>
        {evidence}
      </details>
      <details className="gi-sec">
        <summary>B. 모델 입력과 프롬프트 — 단계별 실제 요청 ({present.length}개 결과)</summary>
        {present.length === 0 && <p className="hint">아직 생성된 결과가 없어요.</p>}
        {present.map((p) => <TraceView key={p.part} traceId={p.result?.trace_id} title={p.part} />)}
      </details>
      <details className="gi-sec">
        <summary>C. 생성 파이프라인 — 실행된 단계, 시간, 캐시</summary>
        <PipelineTable rows={rows} extra={rows.length ? renderRow : undefined} />
        <p className="hint">실행되지 않은 단계는 표시하지 않아요. 캐시 적중이면 이번 요청의 조회와, 결과를 처음 만든 생성 과정(흐리게)을 함께 보여 줍니다.</p>
      </details>
      <details className="gi-sec">
        <summary>D. 모델이 생성한 설명 — 실행 기록과 별개</summary>
        {explanation}
      </details>
    </section>
  )
}
