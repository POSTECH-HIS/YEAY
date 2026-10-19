// Social Cue Representation Explorer (#explore). Researcher-driven, offline exploration of how ONE social
// suggestion looks in different cue formats. Not a real-time intervention recommendation; it never touches the
// production Cue Engine except in Natural Mode, which only replays turns through the unchanged engine.
// Workflow: choose a scenario -> replay (Cached Replay or Fresh Inference) -> generate social suggestions -> compare
// representations of ONE suggestion (original seven formats + information-type strategies) -> inspect how each result
// was generated (Generation Inspector) -> lock one suggestion in the Representation Design Lab (⑦) (+ batch).

import { useCallback, useLayoutEffect, useRef, useState } from 'react'
import { useDesignLab } from '../../hooks/useDesignLab'
import { useExplorer } from '../../hooks/useExplorer'
import { useRunner, type StepContext } from '../../hooks/useRunner'
import { exportRun } from '../../explore/exportRun'
import { DETERMINISTIC, resultStatus } from '../../explore/inspect'
import { IDLE } from '../../explore/runner'
import { complexityText } from '../../explore/taxonomy'
import { FORMATS, STRATEGY_FORMATS, sourceLabel, type AnyFormatKey, type Candidate, type ExplainResult, type FormatAnnotation, type FormatKey, type RepresentResult, type Speaker, type StrategyResult } from '../../explore/types'
import { BatchPanel } from './BatchPanel'
import { DesignLabView } from './DesignLab'
import { AnnotationBox, Comparison } from './Comparison'
import { FormatView } from './CueFormats'
import { EvidencePanel, ExplanationBox, FormatDetails, GenerationInspector, StatusBadge } from './Inspector'
import { RunPanel, type ReplayMode } from './RunPanel'
import { ScriptLoader } from './ScriptLoader'
import { StrategyView } from './StrategyFormats'

const DECISION_KO: Record<string, string> = {
  NO_SUPPORT_NEEDED: '지원 불필요',
  HOLD_FOR_NEXT_TURN: '보류',
  SUPPORT_NOW: '지금 지원',
  SUPPRESS_AS_REDUNDANT: '중복 억제',
}

function yesNo(v: boolean | null | undefined): string {
  return v === true ? '예' : v === false ? '아니오' : '—'
}

/** Time from the response arriving to this cell being laid out (written to the DOM directly, no re-render). */
function RenderTime({ receivedAt }: { receivedAt?: number }) {
  const ref = useRef<HTMLSpanElement>(null)
  useLayoutEffect(() => {
    if (ref.current && receivedAt !== undefined) ref.current.textContent = `${Math.max(0, performance.now() - receivedAt).toFixed(1)} ms`
  }, [receivedAt])
  return <span ref={ref}>—</span>
}

interface DetailProps {
  suggestion: Candidate | null
  explanationFor: (k: AnyFormatKey) => ExplainResult | null
  explaining: string | null
  onExplain: (k: AnyFormatKey) => void
}

function Gallery({ rep, assisted, inspect, annotations, onAnnotate, details, run }: {
  rep: RepresentResult
  assisted: Speaker
  inspect: boolean
  annotations: Partial<Record<AnyFormatKey, FormatAnnotation>>
  onAnnotate: (k: AnyFormatKey, a: FormatAnnotation) => void
  details: DetailProps
  run: string | null
}) {
  const visual = new Set<FormatKey>(['icon_only', 'icon_label', 'diagram', 'pictorial'])
  return (
    <div className="xg-grid">
      {FORMATS.map(({ key, label }) => {
        const f = rep.representations[key] as { status: string; complexity?: Record<string, number>; warnings: string[]; model_limitation?: string; topic_kept: boolean | null; action_kept: boolean | null }
        return (
          <section key={key} className={`xg-cell xg-cell--${f.status}`} aria-label={label}>
            <h3>{label} <StatusBadge status={visual.has(key) ? DETERMINISTIC : resultStatus(rep, run)} /></h3>
            <div className="xg-cue">
              <FormatView k={key} reps={rep.representations} assisted={assisted} />
            </div>
            <dl className="xg-meta">
              <dt>복잡도</dt>
              <dd>{complexityText(f.complexity)}</dd>
              <dt>생성 / 렌더</dt>
              <dd>
                {rep.cached ? '캐시' : `${rep.latency_ms ?? '—'} ms (7형식 한 번에)`} / <RenderTime receivedAt={rep.received_at} />
              </dd>
              <dt title="키워드 일치로 본 휴리스틱입니다. 이해 여부의 판정이 아닙니다.">개념 / 행동 유형 유지*</dt>
              <dd>
                {yesNo(f.topic_kept)} / {yesNo(f.action_kept)}
              </dd>
            </dl>
            {(f.warnings.length > 0 || f.model_limitation) && (
              <ul className="xg-warn">
                {f.warnings.map((w) => (
                  <li key={w}>⚠ {w}</li>
                ))}
                {f.model_limitation && <li className="xg-warn--model">모델 메모: {f.model_limitation}</li>}
              </ul>
            )}
            {inspect && <AnnotationBox value={annotations[key]} onChange={(a) => onAnnotate(key, a)} />}
            <FormatDetails k={key} data={f as unknown as Record<string, unknown>} suggestion={details.suggestion} explanation={details.explanationFor(key)}
              explaining={details.explaining === key} onExplain={() => details.onExplain(key)} />
          </section>
        )
      })}
    </div>
  )
}

/** The same suggestion as information-type strategies (strategy-v1): what kind of information, not how much. */
function StrategyGallery({ st, inspect, annotations, onAnnotate, details, run }: {
  st: StrategyResult
  inspect: boolean
  annotations: Partial<Record<AnyFormatKey, FormatAnnotation>>
  onAnnotate: (k: AnyFormatKey, a: FormatAnnotation) => void
  details: DetailProps
  run: string | null
}) {
  return (
    <div className="xg-grid">
      {STRATEGY_FORMATS.map(({ key, label }) => {
        const f = st.strategies[key] as { status: string; complexity?: Record<string, number>; warnings: string[]; model_limitation?: string; topic_kept: boolean | null; action_kept: boolean | null; structure_reason?: string }
        return (
          <section key={key} className={`xg-cell xg-cell--${f.status}`} aria-label={label}>
            <h3>{label} <StatusBadge status={key === 'relational' || key === 'progressive' ? DETERMINISTIC : resultStatus(st, run)} /></h3>
            <div className="xg-cue"><StrategyView k={key} st={st.strategies} /></div>
            <dl className="xg-meta">
              <dt>복잡도</dt>
              <dd>{complexityText(f.complexity)}</dd>
              <dt>생성 / 렌더</dt>
              <dd>{st.cached ? '캐시' : `${st.latency_ms ?? '—'} ms (6전략 한 번에)`} / <RenderTime receivedAt={st.received_at} /></dd>
              <dt title="키워드 일치 휴리스틱입니다. 이해 여부의 판정이 아닙니다.">개념 / 행동 유지*</dt>
              <dd>{yesNo(f.topic_kept)} / {yesNo(f.action_kept)}</dd>
              {f.structure_reason && <><dt>구조 선택 이유 (모델)</dt><dd>{f.structure_reason}</dd></>}
            </dl>
            {(f.warnings.length > 0 || f.model_limitation) && (
              <ul className="xg-warn">
                {f.warnings.map((w) => <li key={w}>⚠ {w}</li>)}
                {f.model_limitation && <li className="xg-warn--model">모델 메모: {f.model_limitation}</li>}
              </ul>
            )}
            {inspect && <AnnotationBox value={annotations[key]} onChange={(a) => onAnnotate(key, a)} />}
            <FormatDetails k={key} data={f as unknown as Record<string, unknown>} suggestion={details.suggestion} explanation={details.explanationFor(key)}
              explaining={details.explaining === key} onExplain={() => details.onExplain(key)} />
          </section>
        )
      })}
    </div>
  )
}

function GlancePreview({ rep, st, assisted }: { rep: RepresentResult; st: StrategyResult | null; assisted: Speaker }) {
  const [k, setK] = useState<AnyFormatKey>('keyword')
  const strategy = STRATEGY_FORMATS.find((f) => f.key === k)
  return (
    <section className="lab-panel xp" aria-label="참가자 화면 미리보기">
      <div className="lab-panel__bar">
        <h2>참가자 화면 미리보기</h2>
        <span className="hint">단서만 보입니다 (설명·근거 없음)</span>
      </div>
      <div className="xp__switch" role="group">
        {[...FORMATS, ...(st?.status === 'ok' ? STRATEGY_FORMATS : [])].map(({ key, label }) => (
          <button key={key} type="button" className={`seg__btn${k === key ? ' is-active' : ''}`} onClick={() => setK(key)}>
            {label.split('. ')[1]}
          </button>
        ))}
      </div>
      <div className="xp__frame">
        {strategy && st?.status === 'ok' ? <StrategyView k={strategy.key} st={st.strategies} /> : <FormatView k={k as FormatKey} reps={rep.representations} assisted={assisted} />}
      </div>
    </section>
  )
}

export function ExplorerView() {
  const x = useExplorer()
  const lab = useDesignLab()
  const [replayMode, setReplayMode] = useState<ReplayMode>('cached')
  const { generateAt, selectAt, reveal, setRun } = x
  // Fresh Inference step: reveal exactly one utterance, then new inference for it (suggestions -> first candidate in
  // the seven formats -> the same candidate as strategies). Errors fail the step (the runner pauses for inspection).
  const pipeline = useCallback(async (t: number, { runId, signal, stage }: StepContext) => {
    reveal(t)
    const t0 = performance.now()
    const sg = await generateAt(t, { run: runId, signal })
    if (!sg) throw new Error('superseded')
    stage({ name: 'llm:suggestion', status: sg.status, ms: sg.latency_ms ?? null, wall_ms: Math.round(performance.now() - t0), cache_status: sg.cache_status,
            trace_id: sg.trace_id, generated_at: sg.generated_at, detail: `후보 ${sg.candidates.length}개` })
    if (sg.status === 'error') throw new Error(sg.error ?? 'error')
    if (!sg.candidates.length) return // no grounded suggestion: a valid outcome, nothing to represent
    const r = await selectAt(sg.candidates[0], t, { run: runId, signal })
    if (!r) throw new Error('superseded')
    for (const [name, res] of [['llm:representation', r.represent], ['llm:strategies', r.strategies]] as const) {
      if (!res) continue
      stage({ name, status: res.status, ms: res.latency_ms ?? null, cache_status: res.cache_status, trace_id: res.trace_id, generated_at: res.generated_at, detail: res.error })
      if (res.status === 'error') throw new Error(res.error ?? 'error')
    }
  }, [reveal, generateAt, selectAt])
  const runner = useRunner(x.total, pipeline, setRun)
  const changeReplayMode = (m: ReplayMode) => {
    runner.reset()
    setRun(null)
    setReplayMode(m)
    if (m === 'fresh') x.setMode('explore')
  }
  /** A run belongs to one script and one assisted speaker: changing either ends it. */
  const endRun = () => {
    if (runner.state.runId) {
      runner.reset()
      setRun(null)
    }
  }
  const fresh = replayMode === 'fresh'
  const runActive = fresh && runner.state.runId !== null
  const doExport = (prompts: boolean) => {
    if (!s) return
    const revealed = Math.max(x.turn, ...[...x.turnResults.keys()])
    const scenario = x.library.find((m) => m.id === s.scenario_id)
    void exportRun({ explorer: 'cue', script: s, scenarioChecksum: scenario?.checksum ?? null, assisted: x.assisted, mode: replayMode,
                     run: fresh ? runner.state : { ...IDLE, turn: revealed, total: x.total }, results: x.turnResults }, prompts)
  }
  const details: DetailProps = { suggestion: x.selected, explanationFor: x.explanationFor, explaining: x.explaining, onExplain: (k) => void x.explain(k) }
  const [inspect, setInspect] = useState(true)
  const [batchRunning, setBatchRunning] = useState(false)
  const [loaderOpen, setLoaderOpen] = useState(true)
  const [note, setNote] = useState('')
  const s = x.script
  const visible = s ? s.turns.slice(0, x.turn) : []
  const evidence = new Set(x.selected?.evidence_utterance_ids ?? [])
  const naturalAt = x.natural.find((n) => n.turn === x.turn)
  const textOf = (id: string) => s?.turns.find((t) => t.id === id)?.text ?? ''
  const current = s && x.turn > 0 ? s.turns[x.turn - 1] : null
  const ctxWindow = x.suggest?.config?.context_window_turns ?? 16
  const inContext = new Set(x.suggest?.context_ids ?? [])
  const [loadedKey, setLoadedKey] = useState<string | null>(null)
  if (s && loadedKey !== `${s.id}:${s.source}`) {
    setLoadedKey(`${s.id}:${s.source}`) // a newly loaded script: collapse the chooser (state adjusted during render)
    setLoaderOpen(false)
  }

  return (
    <div className="lab">
      {x.error && (
        <div className="alert" role="alert">
          <span>{x.error}</span>
          <button type="button" className="alert__close" onClick={x.dismissError} aria-label="닫기">
            ×
          </button>
        </div>
      )}
      <p className="xe-banner">
        <b>Social Cue Representation Explorer</b> — 연구자가 오프라인에서 사회적 제안의 표현 방식을 탐색하는 도구입니다. 실시간 개입 추천이 아니며, 표현 방식의 우열을 판정하지 않습니다.
        {x.status && ` 모델: ${x.status.model ?? '—'} (${x.status.endpoint ?? '—'})`}
      </p>

      <section className="lab-panel xl-panel" aria-label="시나리오 선택">
        <div className="lab-panel__bar">
          <h2>① 대화 선택</h2>
          {s && (
            <span className="xl-current">
              <b>{s.title || s.name}</b> <span className="hint">{sourceLabel(s)} · {s.turns.length}턴 · id {s.id.slice(0, 8)}</span>
            </span>
          )}
          <button type="button" className="btn btn--small btn--ghost" onClick={() => setLoaderOpen((o) => !o)} aria-expanded={loaderOpen || !s}>
            {loaderOpen || !s ? '접기' : '다른 대화 선택'}
          </button>
        </div>
        {(loaderOpen || !s || x.preview) && (
          <ScriptLoader
            library={x.library}
            scripts={x.scripts}
            current={s}
            preview={x.preview}
            disabled={batchRunning}
            onScenario={(id) => { endRun(); void x.loadScenario(id) }}
            onServer={(name) => { endRun(); void x.loadScript(name) }}
            onParse={(text, name, format, source) => void x.parsePreview(text, name, format, source)}
            onConfirm={() => { endRun(); x.confirmPreview() }}
            onDiscard={x.discardPreview}
            onError={x.showError}
          />
        )}
      </section>

      <div className="lab-grid3">
        {/* left: replay */}
        <section className="lab-panel lab-panel--transcript" aria-label="대화 재생">
          <div className="lab-panel__bar">
            <h2>② 대화 재생</h2>
            <label className="hint">
              지원 대상{' '}
              <select value={x.assisted} onChange={(e) => { endRun(); x.setAssisted(e.target.value as Speaker) }} disabled={batchRunning}>
                <option value="A">A</option>
                <option value="B">B</option>
              </select>
            </label>
          </div>
          {!s && <p className="empty">위에서 대화를 고르세요.</p>}
          {s && (
            <>
              <RunPanel mode={replayMode} onMode={changeReplayMode} runner={runner} total={x.total} onExport={doExport} perTurn="사회적 제안 → 첫 제안의 7형식 → 같은 제안의 정보 유형 전략" />
              {fresh && <p className="hint">Fresh 실행 중에는 공개된 턴까지만 되돌아가 볼 수 있어요 (다시 보기는 이 실행에서 만든 결과를 보여 주며 모델을 다시 부르지 않음).</p>}
              <div className="lab-row xe-replay">
                {!fresh && <button type="button" className="btn btn--small btn--ghost" onClick={x.reset} title="턴 0으로 돌아가고 Natural Mode 상태도 초기화">초기화</button>}
                <button type="button" className="btn btn--small" onClick={() => x.setTurn(1)} disabled={x.turn === 1}>시작</button>
                <button type="button" className="btn btn--small" onClick={() => x.setTurn(x.turn - 1)} disabled={x.turn <= 0}>◀ 이전</button>
                <button type="button" className="btn btn--small" onClick={() => x.setTurn(x.turn + 1)} disabled={x.turn >= x.total || (fresh && x.turn >= runner.state.turn)}>다음 ▶</button>
                {!fresh && (x.playing ? (
                  <button type="button" className="btn btn--small btn--danger" onClick={() => x.setPlaying(false)}>■ 일시정지</button>
                ) : (
                  <button type="button" className="btn btn--small" onClick={() => x.setPlaying(true)} disabled={x.turn >= x.total}>▶ 자동 재생</button>
                ))}
                {!fresh && (
                  <label className="hint">
                    간격 <input type="number" min={1} max={30} value={x.gapS} onChange={(e) => x.setGapS(Number(e.target.value))} style={{ width: 48 }} /> s
                  </label>
                )}
                <label className="hint">
                  턴으로 이동 <input type="number" min={0} max={x.total} value={x.turn} onChange={(e) => x.setTurn(Number(e.target.value))} style={{ width: 56 }} /> / {x.total}
                </label>
              </div>
              <p className="xe-now" aria-live="polite">
                {current ? (
                  <>
                    턴 <b>{x.turn}</b> / {x.total} · 화자 <span className={`spk spk--${current.speaker} spk--confirmed`}>{current.speaker}</span>{' '}
                    {current.speaker === x.assisted ? '(지원 대상)' : '(상대)'} · 모델 맥락: t{Math.max(1, x.turn - ctxWindow + 1)}–t{x.turn}
                    {x.turn > ctxWindow ? ` (최근 ${ctxWindow}턴)` : ''}
                  </>
                ) : (
                  <>턴 0 / {x.total} · 아직 공개된 발화 없음</>
                )}
              </p>
              <div className="transcript xe-transcript" aria-live="polite">
                {visible.length === 0 && <p className="empty">다음 ▶ 으로 대화를 한 턴씩 진행하세요. 지금 시점까지의 발화만 모델에 전달돼요.</p>}
                {visible.map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    className={`utt utt--final utt--spk-${t.speaker} xe-turn${evidence.has(t.id) ? ' utt--evidence' : ''}${inContext.has(t.id) ? ' utt--ctx' : ''}${t.index === x.turn ? ' is-current' : ''}`}
                    onClick={() => x.setTurn(t.index)}
                    title="이 턴으로 이동"
                  >
                    <span className="utt__time">{t.id}</span>
                    <span className="utt__body">
                      <span className={`spk spk--${t.speaker} spk--confirmed`}>{t.speaker}</span>
                      <span className="utt__text">{t.text}</span>
                    </span>
                  </button>
                ))}
              </div>
            </>
          )}
        </section>

        {/* center: mode + candidates */}
        <section className="lab-panel" aria-label="모드와 후보">
          <div className="lab-panel__bar">
            <h2>③ {x.turn ? `턴 ${x.turn} 시점의 사회적 제안` : '사회적 제안 (시점을 고르세요)'}</h2>
            <span className="seg" role="group" aria-label="모드">
              <button type="button" className={`seg__btn${x.mode === 'natural' ? ' is-active' : ''}`} onClick={() => x.setMode('natural')} disabled={fresh} title={fresh ? 'Fresh 실행은 Exploration Mode에서만' : undefined}>Natural Mode</button>
              <button type="button" className={`seg__btn${x.mode === 'explore' ? ' is-active' : ''}`} onClick={() => x.setMode('explore')}>Exploration Mode</button>
            </span>
            {x.busy && <span className="pill pill--warn">{x.busy}</span>}
          </div>
          {x.mode === 'natural' ? (
            <>
              <p className="hint">
                실제 단서 엔진(정책 변경 없음)에 이 시점까지의 턴을 순서대로 넣은 결과입니다. 엔진은 실제 시간 기준 쿨다운·표시 시간을 쓰므로 진행 속도에 따라 결과가 달라질 수 있어요.
              </p>
              <ol className="cue-log">
                {[...x.natural].sort((a, b) => b.turn - a.turn).map((n) => (
                  <li key={n.turn} className={`cue-log__row${n.turn === x.turn ? ' cue-log__row--displayed' : ''}`}>
                    <span className="cue-log__time">t{n.turn}</span>
                    <span className={`cue-badge cue-badge--${n.decision?.decision ?? 'NO_SUPPORT_NEEDED'}`}>{n.decision ? DECISION_KO[n.decision.decision] : '판단 없음'}</span>
                    <span className="cue-log__meta">{n.decision ? `${n.decision.stage} · ${n.decision.outcome}${n.decision.suppression ? ` (${n.decision.suppression})` : ''}` : ''}</span>
                    {n.cue ? <b>단서: {n.cue.keyword}</b> : <span className="hint">제안이 만들어지지 않음</span>}
                    {n.decision?.stage === 'llm' && <span className="cue-log__reason">{n.decision.reason}</span>}
                  </li>
                ))}
              </ol>
              {!naturalAt && x.turn > 0 && <p className="hint">이 턴은 아직 판단 중이에요.</p>}
            </>
          ) : (
            <>
              <p className="hint">Exploration Mode는 개입 판단을 건너뛰고 지금 시점에서 가능한 사회적 행동 후보를 모읍니다(최대 3개, 근거가 없으면 더 적거나 0개). 단서 엔진 통계에는 섞이지 않아요.</p>
              <button type="button" className="btn btn--primary btn--small" onClick={() => void x.generate()} disabled={!s || x.turn < 1 || !!x.busy || batchRunning || runActive}
                title={runActive ? 'Fresh 실행이 각 턴의 추론을 실행합니다' : undefined}>
                후보 사회적 제안 만들기
              </button>
              {x.suggest && (
                <div className="xe-cands">
                  <p className="hint">
                    <StatusBadge status={resultStatus(x.suggest, x.run)} />{' '}
                    {x.suggest.status === 'none' && '이 시점에는 근거 있는 제안이 없다고 판단했어요. '}
                    {x.suggest.status === 'error' && `생성 오류: ${x.suggest.error}. `}
                    {x.suggest.cached ? '캐시된 결과' : `${x.suggest.latency_ms} ms`} · 모델이 본 발화 {x.suggest.context_ids.length}개
                    {x.suggest.dropped?.length ? ` · 버린 후보 ${x.suggest.dropped.length}개 (${x.suggest.dropped.map((d) => d.reason).join(', ')})` : ''}
                  </p>
                  {x.suggest.candidates.map((c) => (
                    <button key={c.id} type="button" className={`xe-cand${x.selected?.id === c.id ? ' is-selected' : ''}`} onClick={() => void x.select(c)} disabled={!!x.busy || batchRunning || runner.state.phase === 'processing'}>
                      <span className="cue-chip cue-chip--cat">{c.category_ko}</span>
                      <span className="xe-cand__action">{c.action}</span>
                      {inspect && (
                        <span className="xe-cand__meta">
                          근거 {c.evidence_utterance_ids.join(', ')} · 개념 {c.key_terms.join(', ') || '—'} · {c.rationale}
                        </span>
                      )}
                    </button>
                  ))}
                </div>
              )}
            </>
          )}
        </section>

        {/* right: preview + collection */}
        <div className="lab-side">
          {x.represent?.status === 'ok' && <GlancePreview rep={x.represent} st={x.strategies} assisted={x.assisted} />}
          <section className="lab-panel" aria-label="예시 모음">
            <h2>예시 모음 ({x.collection.length})</h2>
            <p className="hint">연구자 관찰용입니다. 내보낸 JSON에는 대화 내용이 들어 있으니 git에 올리지 마세요.</p>
            <input className="xg-note" value={note} onChange={(e) => setNote(e.target.value)} placeholder="이 예시에 대한 메모" maxLength={500} />
            <div className="lab-row">
              <button type="button" className="btn btn--small" onClick={() => { x.saveExample(note); setNote('') }} disabled={!x.selected || !x.represent}>
                현재 예시 저장
              </button>
              <button type="button" className="btn btn--small btn--ghost" onClick={() => x.exportJson(x.collection)} disabled={!x.collection.length}>
                JSON 내보내기
              </button>
            </div>
            <ol className="cue-log">
              {x.collection.map((r, i) => (
                <li key={i} className="cue-log__row">
                  <span className="cue-log__time">t{r.turn_index}</span>
                  <span className="cue-chip cue-chip--cat">{r.suggestion.category}</span>
                  <span className="cue-log__reason">{r.suggestion.action}</span>
                  <button type="button" className="spk-btn" onClick={() => x.removeExample(i)}>삭제</button>
                </li>
              ))}
            </ol>
          </section>
        </div>
      </div>

      {x.mode === 'explore' && s && x.turn > 0 && (x.suggest || x.busy) && (
        <GenerationInspector
          status={<StatusBadge status={resultStatus(x.strategies ?? x.represent ?? x.suggest, x.run)} busy={!!x.busy} />}
          parts={[
            { part: '사회적 제안', result: x.suggest },
            { part: '표현 7형식', result: x.represent },
            { part: '정보 유형 전략', result: x.strategies },
            { part: '모델 설명 (제안)', result: x.explanationFor('suggestion') },
          ]}
          renderRow={x.represent?.received_at !== undefined ? <tr><td>화면</td><td>브라우저 렌더링</td><td>ok</td><td><RenderTime receivedAt={x.represent.received_at} /></td><td className="gi-pipe__detail">7형식 응답 도착 → 레이아웃 (이 브라우저에서 측정)</td></tr> : undefined}
          evidence={<EvidencePanel turns={s.turns} turn={x.turn} assisted={x.assisted} contextIds={x.suggest?.context_ids ?? []} candidate={x.selected} />}
          explanation={x.selected
            ? <ExplanationBox result={x.explanationFor('suggestion')} busy={x.explaining === 'suggestion'} onRequest={() => void x.explain('suggestion')} label="선택한 제안에 대한 모델 설명 요청" />
            : <p className="hint">제안을 하나 고르면 그 제안에 대한 설명을 요청할 수 있어요. 각 표현의 설명은 표현 카드의 "표현 상세"에서 요청합니다.</p>}
        />
      )}

      {x.mode === 'explore' && x.selected && (
        <section className="lab-panel" aria-label="표현 갤러리">
          <div className="lab-panel__bar">
            <h2>④ 표현 비교 — 같은 제안, 일곱 가지 표현 (기존 형식)</h2>
            <label className="lab-check lab-check--inline">
              <input type="checkbox" checked={inspect} onChange={(e) => setInspect(e.target.checked)} /> 연구자 상세 (제안·근거·메모)
            </label>
          </div>
          {inspect && (
            <div className="xg-source">
              <div>
                <b>기반 제안</b> [{x.selected.category_ko}] {x.selected.action}
              </div>
              <div className="hint">이유: {x.selected.rationale}</div>
              {x.selected.evidence_utterance_ids.map((id) => (
                <div key={id} className="cue-evidence__row">
                  <span className="cue-chip">{id}</span> {textOf(id)}
                </div>
              ))}
            </div>
          )}
          {!x.represent && <p className="hint">{x.busy ?? '표현을 기다리는 중'}</p>}
          {x.represent?.status === 'error' && <p className="alert">표현 생성 오류: {x.represent.error}</p>}
          {x.represent?.status === 'ok' && <Gallery rep={x.represent} assisted={x.assisted} inspect={inspect} annotations={x.annotations} onAnnotate={x.annotate} details={details} run={x.run} />}
          <p className="hint">* 개념/행동 유형 유지는 키워드 일치로 본 휴리스틱입니다. 참가자가 이해하는지에 대한 판정이 아니며, 어느 형식이 더 낫다는 평가도 아닙니다.</p>
        </section>
      )}

      {x.mode === 'explore' && x.selected && (
        <section className="lab-panel" aria-label="정보 유형 전략">
          <div className="lab-panel__bar">
            <h2>⑤ 정보 유형 전략 — 같은 제안을 다른 종류의 정보로</h2>
            {x.strategies && x.represent && <span className="hint">{JSON.stringify(x.strategies.suggestion) === JSON.stringify(x.represent.suggestion) ? '✓ ④와 같은 제안' : '⚠ ④와 다른 제안'}</span>}
          </div>
          <p className="hint">길이가 아니라 전달하는 정보의 종류가 다릅니다: 개념만(G), 행동만(H), 관계의 모양(I), 말의 첫머리(J), 그대로 말할 문장(K, 비교 기준), 단계적 펼침(L, 상호작용 전략). 제안을 충실히 담지 못하면 바꾸지 않고 한계로 표시해요.</p>
          {!x.strategies && <p className="hint">{x.busy ?? (x.represent ? '전략을 기다리는 중' : '④ 다음에 생성돼요')}</p>}
          {x.strategies?.status === 'error' && <p className="alert">전략 생성 오류: {x.strategies.error}</p>}
          {x.strategies?.status === 'ok' && <StrategyGallery st={x.strategies} inspect={inspect} annotations={x.annotations} onAnnotate={x.annotate} details={details} run={x.run} />}
        </section>
      )}

      {x.mode === 'explore' && x.selected && (x.represent?.status === 'ok' || x.strategies?.status === 'ok') && (
        <section className="lab-panel" aria-label="표현 비교표">
          <details className="gi-sec">
            <summary><b>⑥ 표현 비교표 — 설계 차원과 연구자 주석</b></summary>
            <Comparison rep={x.represent} strat={x.strategies} assisted={x.assisted} annotations={x.annotations} onAnnotate={x.annotate} />
          </details>
        </section>
      )}

      {x.mode === 'explore' && s && x.turn > 0 && (
        <DesignLabView lab={lab} scriptId={s.id} turn={x.turn} assisted={x.assisted} selected={x.selected} turns={s.turns.slice(0, x.turn)} />
      )}

      {s && <BatchPanel key={`${s.id}:${x.assisted}`} script={s} assisted={x.assisted} onInspect={x.inspect} onRunning={setBatchRunning} />}
    </div>
  )
}
