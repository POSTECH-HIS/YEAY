// Conversation Evolution & Adaptive Cue Explorer (#evolution). Research tool, not a live intervention.
// Three layers, inspectable separately: (A) the conversation evolution state after each turn (one incremental model
// call per utterance, deterministic merge, stable ids), (B) social suggestions under documented input conditions,
// (C) cue representations of ONE selected suggestion and its simulated single-cue lifecycle. All six views read the
// same snapshots; switching or comparing views never calls the model. Reuses the Explorer's script loading, replay
// cursor, Natural Mode (unchanged Cue Engine) and representation endpoint (useExplorer).

import { useCallback, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { useEvolution } from '../../hooks/useEvolution'
import { useExplorer } from '../../hooks/useExplorer'
import { useRunner, type StepContext } from '../../hooks/useRunner'
import {
  CONDITIONS, DEFAULT_POLICY, DIRECTION_KO, KIND_KO, STATUS_KO, VIEWS, cueTimeline, diffSnapshots, sameSuggestion, snapshotProvenance, suggestionTopics, topicLabel,
  type CueVariant, type Pin, type Snapshot, type StateCandidate, type ViewKey,
} from '../../explore/evolution'
import { exportRun } from '../../explore/exportRun'
import { DETERMINISTIC, resultStatus } from '../../explore/inspect'
import { IDLE } from '../../explore/runner'
import type { TurnResults } from '../../explore/runRecord'
import { STRATEGY_FORMATS, sourceLabel, type FormatKey, type Speaker } from '../../explore/types'
import { FormatView } from './CueFormats'
import { ActionView, BranchView, CueView, InterestView, RiverView, TrailView } from './EvolutionViews'
import { EvidencePanel, ExplanationBox, FormatDetails, GenerationInspector, StatusBadge } from './Inspector'
import { RunPanel, type ReplayMode } from './RunPanel'
import { ScriptLoader } from './ScriptLoader'
import { StrategyView } from './StrategyFormats'

const EVENT_KO: Record<string, string> = {
  topic_new: '새 주제', topic_shift: '주제 전환', topic_deepened: '주제 심화', topic_returned: '예전 주제로 복귀', topic_faded: '주제가 잠잠해짐',
  topic_observed: '주제가 발화로 확인됨', duplicate_label_merged: '같은 이름의 주제와 합침', interest_new: '새 관심', interest_reinforced: '관심 재확인',
  connection_new: '새 주제 연결', connection_reinforced: '연결 재확인', connection_restored: '연결 복원', connection_removed: '근거 없는 연결 제거',
  thread_opened: '열린 질문', thread_resolved: '질문에 답함', thread_stale: '답 없는 질문(오래됨)', direction_new: '새 가능한 방향',
  direction_refined: '방향이 구체화됨', direction_weakened: '방향이 약해짐', direction_dropped: '방향이 사라짐',
}

const SOURCE_KO: Record<string, string> = { model: '모델 호출', carry_forward: '모델 호출 없음(맞장구·짧은 발화)', invalid_output: '모델 출력 오류 → 상태 유지', start: '시작', error: '오류' }


/** Time from the last interaction / snapshot arrival to the views being laid out (written to the DOM, no re-render). */
function LayoutTime({ since }: { since: number }) {
  const ref = useRef<HTMLSpanElement>(null)
  useLayoutEffect(() => {
    if (ref.current && since > 0) ref.current.textContent = `${Math.max(0, performance.now() - since).toFixed(1)} ms`
  }, [since])
  return <span ref={ref}>—</span>
}

function Inspector({ s, id, textOf }: { s: Snapshot; id: string; textOf: (uid: string) => string }) {
  const item =
    s.topics.find((x) => x.id === id) ?? s.connections.find((x) => x.id === id) ?? s.interests.find((x) => x.id === id) ??
    s.threads.find((x) => x.id === id) ?? s.directions.find((x) => x.id === id)
  if (!item) {
    const text = textOf(id)
    return text ? <div className="cue-evidence__row"><span className="cue-chip">{id}</span> {text}</div> : <p className="hint">{id}: 이 시점의 상태에 없음</p>
  }
  const evidence = 'evidence' in item ? item.evidence : []
  const epistemic =
    'support' in item ? (item.support === 'observed' ? '관찰됨 (발화에 나온 말)' : '추정 (모델의 해석)')
      : 'basis_claimed' in item ? ({ observed: '관찰됨 (근거 발화 있음)', inferred: '추정 (모델 해석)', uncertain: '불확실 (근거 부족)', removed: '제거됨 (지지 없음)' } as const)[item.status]
        : 'kind' in item && 'speaker' in item ? (item.kind === 'stated' ? '직접 말함' : '모델 추정')
          : 'streak' in item ? '제안 (가능성, 사실 아님)' : ''
  return (
    <div className="ev-inspect">
      <div><b>{item.id}</b> {'label' in item ? item.label : ''} <span className="pill">{epistemic}</span></div>
      <pre className="ev-pre">{JSON.stringify(item, null, 1)}</pre>
      {evidence.map((uid) => (
        <div key={uid} className="cue-evidence__row"><span className="cue-chip">{uid}</span> {textOf(uid)}</div>
      ))}
    </div>
  )
}

function Diagnostics({ s, prev }: { s: Snapshot; prev: Snapshot | null }) {
  const d = diffSnapshots(prev ?? undefined, s)
  const u = s.update
  return (
    <div className="ev-diag">
      <dl className="lab-metrics">
        <div className="lab-metric"><dt>갱신 방식</dt><dd>{SOURCE_KO[u.source] ?? u.source}</dd></div>
        <div className="lab-metric"><dt>모델 지연 / 토큰</dt><dd>{u.latency_ms != null ? `${u.latency_ms} ms · ${u.prompt_tokens ?? '—'} → ${u.output_tokens ?? '—'}` : '—'}</dd></div>
        <div className="lab-metric"><dt>요청 결과</dt><dd>{s.cached ? '캐시' : `새로 계산 ${s.computed_steps}단계`}</dd></div>
        <div className="lab-metric"><dt>모델 / 프롬프트</dt><dd>{String(s.config?.model ?? '—')} · {String(s.config?.prompt_version ?? '—')}</dd></div>
        <div className="lab-metric"><dt>질문 휴리스틱</dt><dd>{u.question_heuristic ? '질문 형태' : '—'}</dd></div>
      </dl>
      <h3>이 턴에서 바뀐 것 (왜 화면이 바뀌었나)</h3>
      <ul className="ev-events">
        {s.events.length === 0 && <li className="hint">변화 없음</li>}
        {s.events.map((e, i) => (
          <li key={i}><b>{EVENT_KO[e.type] ?? e.type}</b> {e.ids.join(' → ')} {Object.entries(e).filter(([k]) => !['type', 'ids'].includes(k)).map(([k, v]) => `${k}=${String(v)}`).join(' ')}</li>
        ))}
      </ul>
      {(d.added.length > 0 || d.changed.length > 0) && (
        <p className="hint">추가: {d.added.join(', ') || '—'} · 변경: {d.changed.map((c) => `${c.id}.${c.field} ${String(c.from)}→${String(c.to)}`).join(', ') || '—'}</p>
      )}
      {u.dropped && u.dropped.length > 0 && (
        <>
          <h3>버리거나 고친 모델 출력</h3>
          <ul className="ev-events">
            {u.dropped.map((x, i) => <li key={i}>{x.item}: {x.reason}{x.value ? ` (${x.value})` : ''}</li>)}
          </ul>
        </>
      )}
      {u.error && <p className="alert">오류: {u.error}</p>}
      {u.note && <p className="hint">모델 메모: {u.note}</p>}
      <details>
        <summary>모델 원 출력 (이 턴의 변경분)</summary>
        <pre className="ev-pre">{JSON.stringify(u.model_output ?? null, null, 1)}</pre>
      </details>
      <details>
        <summary>상태 ID 표 ({s.topics.length} 주제 · {s.connections.length} 연결 · {s.interests.length} 관심 · {s.threads.length} 질문 · {s.directions.length} 방향)</summary>
        <table className="ev-table">
          <tbody>
            {s.topics.map((t) => <tr key={t.id}><td>{t.id}</td><td>{t.label}</td><td>{STATUS_KO[t.status]}</td><td>{t.support}</td><td>{t.parent ?? ''}</td><td>t{t.mentions.join(',')}</td></tr>)}
            {s.connections.map((c) => <tr key={c.id}><td>{c.id}</td><td>{c.source}–{c.target} {c.label}</td><td>{c.status}</td><td>{c.evidence.join(',')}</td><td /><td>t{c.created_turn}</td></tr>)}
            {s.interests.map((i) => <tr key={i.id}><td>{i.id}</td><td>{i.speaker}: {i.label}</td><td>{i.kind}</td><td>{i.topic ?? ''}</td><td /><td>{i.evidence.join(',')}</td></tr>)}
            {s.threads.map((q) => <tr key={q.id}><td>{q.id}</td><td>{q.speaker}: {q.label}</td><td>{q.status}</td><td>{q.topic ?? ''}</td><td /><td>t{q.opened_turn}</td></tr>)}
            {s.directions.map((x) => <tr key={x.id}><td>{x.id}</td><td>{x.label}</td><td>{x.status}/{x.strength}</td><td>{DIRECTION_KO[x.kind]}</td><td>{x.topics.join(',')}</td><td>t{x.first_turn}</td></tr>)}
          </tbody>
        </table>
      </details>
    </div>
  )
}

export function EvolutionView() {
  const x = useExplorer()
  const evo = useEvolution(x.script, x.turn, x.assisted, x.run)
  const s = x.script
  const [replayMode, setReplayMode] = useState<ReplayMode>('cached')
  const { reveal, selectAt, setRun } = x
  const { build, suggest } = evo
  // Fresh Inference step: reveal one utterance -> new state update for it (clean state, isolated namespace) -> social
  // suggestions under the evolution condition -> first candidate in the seven formats and the strategies.
  const pipeline = useCallback(async (t: number, { runId, signal, stage }: StepContext) => {
    reveal(t)
    const snap = await build(t, { signal })
    if (!snap) throw new Error('superseded')
    const u = snap.update
    stage({ name: u.source === 'carry_forward' ? 'skip:carry_forward' : 'llm:state_update', status: snap.status === 'error' ? 'error' : u.source === 'carry_forward' ? 'skipped' : 'ok',
            ms: u.latency_ms ?? null, cache_status: snap.cache_status, trace_id: u.trace_id, generated_at: u.generated_at, detail: `${u.source} · 변화 ${snap.events.length}` })
    if (snap.status === 'error') throw new Error(u.error ?? 'error')
    const cond = await suggest('evolution', { turn: t, signal })
    if (!cond) throw new Error('superseded')
    stage({ name: 'llm:suggestion', status: cond.status, ms: cond.latency_ms ?? null, cache_status: cond.cache_status, trace_id: cond.trace_id, generated_at: cond.generated_at,
            detail: `상태 조건 · 후보 ${cond.candidates.length}` })
    if (cond.status === 'error') throw new Error(cond.error ?? 'error')
    if (!cond.candidates.length) return
    const r = await selectAt(cond.candidates[0], t, { run: runId, signal })
    if (!r) throw new Error('superseded')
    for (const [name, res] of [['llm:representation', r.represent], ['llm:strategies', r.strategies]] as const) {
      if (!res) continue
      stage({ name, status: res.status, ms: res.latency_ms ?? null, cache_status: res.cache_status, trace_id: res.trace_id, generated_at: res.generated_at, detail: res.error })
      if (res.status === 'error') throw new Error(res.error ?? 'error')
    }
  }, [reveal, build, suggest, selectAt])
  const runner = useRunner(x.total, pipeline, setRun)
  const fresh = replayMode === 'fresh'
  const endRun = () => {
    if (runner.state.runId) {
      runner.reset()
      setRun(null)
    }
  }
  const changeReplayMode = (m: ReplayMode) => {
    runner.reset()
    setRun(null)
    setReplayMode(m)
    if (m === 'fresh') x.setMode('explore')
  }
  const turnResults = (): Map<number, TurnResults> => {
    const out = new Map<number, TurnResults>()
    const turns = new Set([...evo.snapshots.keys(), ...x.turnResults.keys()])
    for (const t of [...turns].sort((a, b) => a - b)) {
      out.set(t, { ...(x.turnResults.get(t) ?? {}), state: evo.snapshots.get(t) ?? null, suggest: evo.conditions.get(`${t}:${x.assisted}:evolution`) ?? x.turnResults.get(t)?.suggest ?? null })
    }
    return out
  }
  const doExport = (prompts: boolean) => {
    if (!s) return
    const results = turnResults()
    const scenario = x.library.find((m) => m.id === s.scenario_id)
    void exportRun({ explorer: 'evolution', script: s, scenarioChecksum: scenario?.checksum ?? null, assisted: x.assisted, mode: replayMode,
                     run: fresh ? runner.state : { ...IDLE, turn: Math.max(x.turn, ...results.keys()), total: x.total }, results }, prompts)
  }
  const [view, setView] = useState<ViewKey>('trail')
  const [compare, setCompare] = useState<ViewKey[]>([])
  const [selected, setSelected] = useState<string | null>(null)
  const [still, setStill] = useState(false)
  const [loaderOpen, setLoaderOpen] = useState(true)
  const [pins, setPins] = useState<Pin[]>([])
  const [dismissed, setDismissed] = useState<Set<number>>(() => new Set())
  const [dynamic, setDynamic] = useState(true)
  const [expanded, setExpanded] = useState(false)
  const [variant, setVariant] = useState<CueVariant>('topic')
  const [autoDirections, setAutoDirections] = useState(true)
  const [loadedKey, setLoadedKey] = useState<string | null>(null)
  const cueKey = s ? `${s.id}:${x.assisted}` : null
  if (cueKey !== loadedKey) {
    // a new script or assisted speaker: pins and dismissals belong to the previous one (state adjusted during render)
    setLoadedKey(cueKey)
    setPins([])
    setDismissed(new Set())
    if (s && loadedKey?.split(':')[0] !== s.id) setLoaderOpen(false)
  }

  const cur = evo.current
  const textOf = (uid: string) => s?.turns.find((t) => t.id === uid)?.text ?? ''
  const evidence = useMemo(() => {
    if (!cur || !selected) return new Set<string>()
    const t = cur.topics.find((z) => z.id === selected)
    if (t) return new Set(t.mentions.map((m) => `t${m}`))
    const item = [...cur.connections, ...cur.interests, ...cur.threads].find((z) => z.id === selected)
    return new Set(item?.evidence ?? (selected.startsWith('t') ? [selected] : []))
  }, [cur, selected])
  const steps = useMemo(() => cueTimeline(evo.history, pins, dismissed, { ...DEFAULT_POLICY, dynamic, autoDirections }), [evo.history, pins, dismissed, dynamic, autoDirections])
  const candidates = useMemo(() => evo.conditionResults.flatMap((r) => r.candidates), [evo.conditionResults])
  const naturalCue = useMemo(() => {
    const shown = x.natural.filter((n) => n.turn <= x.turn && n.cue).sort((a, b) => b.turn - a.turn)[0]
    return shown?.cue ? { keyword: shown.cue.keyword, brief_text: shown.cue.brief_text, turn: shown.turn } : null
  }, [x.natural, x.turn])

  const [mark, setMark] = useState(0) // performance.now() of the last view/turn interaction (event handlers only)
  const stamp = () => setMark(performance.now())
  const go = (t: number) => {
    stamp()
    x.setTurn(t)
  }
  const shown: ViewKey[] = compare.length ? compare : [view]
  const renderView = (k: ViewKey) => {
    if (!cur) return <p className="empty">{x.turn === 0 ? '턴 0: 아직 공개된 발화가 없어요.' : evo.progress ? '대화 상태를 만드는 중…' : '이 턴의 상태가 아직 없어요. "상태 만들기"를 누르세요.'}</p>
    const props = { s: cur, selected, onSelect: setSelected }
    switch (k) {
      case 'trail': return <TrailView {...props} />
      case 'branches': return <BranchView {...props} />
      case 'interests': return <InterestView {...props} assisted={x.assisted} />
      case 'river': return <RiverView {...props} history={evo.history} />
      case 'actions': return <ActionView {...props} assisted={x.assisted} candidates={candidates} onCandidate={(c) => void x.select(c)} />
      case 'cue': return (
        <>
          <CueView steps={steps} s={cur} variant={variant} expanded={expanded} onDismiss={() => setDismissed((d) => new Set(d).add(x.turn))}
            natural={x.mode === 'natural' ? naturalCue : undefined} onEvidence={setSelected} />
          <div className="lab-row ev-cue__opts">
            <span className="seg" role="group" aria-label="단서 출처">
              <button type="button" className={`seg__btn${x.mode === 'explore' ? ' is-active' : ''}`} onClick={() => x.setMode('explore')}>탐색(시뮬레이션)</button>
              <button type="button" className={`seg__btn${x.mode === 'natural' ? ' is-active' : ''}`} onClick={() => x.setMode('natural')} disabled={fresh}>Natural Mode (실제 엔진)</button>
            </span>
            <label className="lab-check lab-check--inline"><input type="checkbox" checked={dynamic} onChange={(e) => setDynamic(e.target.checked)} /> 동적(구체화·만료)</label>
            <label className="lab-check lab-check--inline"><input type="checkbox" checked={expanded} onChange={(e) => setExpanded(e.target.checked)} /> 확장 맥락</label>
            <label className="lab-check lab-check--inline"><input type="checkbox" checked={autoDirections} onChange={(e) => setAutoDirections(e.target.checked)} /> 방향 자동 단서</label>
            <span className="seg" role="group" aria-label="단서 기반">
              <button type="button" className={`seg__btn${variant === 'topic' ? ' is-active' : ''}`} onClick={() => setVariant('topic')}>주제 기반</button>
              <button type="button" className={`seg__btn${variant === 'action' ? ' is-active' : ''}`} onClick={() => setVariant('action')}>행동 기반</button>
            </span>
          </div>
          {x.mode === 'natural' && <p className="hint">Natural Mode: 기존 개입 정책(변경 없음)이 실제로 표시한 마지막 단서입니다. 엔진의 표시 시간·쿨다운은 실제 시간 기준이라 턴 재생 속도에 따라 달라집니다.{x.busy ? ` (${x.busy})` : ''}</p>}
          {x.mode === 'explore' && <p className="hint">시뮬레이션: 고정한 제안 또는 2번 이상 연속 제안된 방향만 단서가 됩니다. 실제 개입 정책이 아닙니다.</p>}
        </>
      )
    }
  }

  const rep = x.represent?.status === 'ok' ? x.represent : null
  const consistent = rep && x.selected ? sameSuggestion(x.selected, rep.suggestion) : null
  const pinSelected = () => {
    if (!cur || !x.selected || !rep) return
    const c = x.selected as StateCandidate
    const refs = suggestionTopics(cur, c)
    const kw = rep.representations.keyword.text
    const st = rep.representations.short_text.text
    setPins((p) => [...p.filter((q) => q.turn !== x.turn), { turn: x.turn, key: `pin-${x.turn}-${c.id}`, short: kw, specific: st, topicText: refs.map((r) => topicLabel(cur, r)).join(' · ') || kw, actionText: st, refs }])
    setView('cue')
    setCompare([])
  }

  return (
    <div className={`lab ev${still ? ' ev--still' : ' ev--anim'}`}>
      {(x.error || evo.error) && (
        <div className="alert" role="alert">
          <span>{x.error ?? evo.error}</span>
          <button type="button" className="alert__close" onClick={() => { x.dismissError(); evo.dismissError() }} aria-label="닫기">×</button>
        </div>
      )}
      <p className="xe-banner">
        <b>Conversation Evolution Explorer</b> — 대화가 여러 턴에 걸쳐 어떻게 전개되는지(주제·관심·질문·가능한 방향)와, 그것이 사회적 제안과 단서 표현으로 어떻게 이어질 수 있는지 탐색합니다.
        모델이 만든 해석은 사실이 아니며(실선=발화로 관찰, 점선=모델 추정, 점점선=불확실·제안), 가능한 방향은 예측이 아닙니다. 연구용이며 실시간 개입이 아닙니다.
        {x.status && ` 모델: ${x.status.model ?? '—'}`}
      </p>

      <section className="lab-panel xl-panel" aria-label="시나리오 선택">
        <div className="lab-panel__bar">
          <h2>① 대화 선택</h2>
          {s && <span className="xl-current"><b>{s.title || s.name}</b> <span className="hint">{sourceLabel(s)} · {s.turns.length}턴 · id {s.id.slice(0, 8)}</span></span>}
          <button type="button" className="btn btn--small btn--ghost" onClick={() => setLoaderOpen((o) => !o)}>{loaderOpen || !s ? '접기' : '다른 대화 선택'}</button>
        </div>
        {(loaderOpen || !s || x.preview) && (
          <ScriptLoader library={x.library} scripts={x.scripts} current={s} preview={x.preview} disabled={false}
            onScenario={(id) => { endRun(); void x.loadScenario(id) }} onServer={(name) => { endRun(); void x.loadScript(name) }}
            onParse={(text, name, format, source) => void x.parsePreview(text, name, format, source)}
            onConfirm={() => { endRun(); x.confirmPreview() }} onDiscard={x.discardPreview} onError={x.showError} />
        )}
      </section>

      {s && (
        <section className="lab-panel" aria-label="재생">
          <RunPanel mode={replayMode} onMode={changeReplayMode} runner={runner} total={x.total} onExport={doExport}
            perTurn="대화 상태 갱신 → 상태 조건 사회적 제안 → 첫 제안의 7형식과 정보 유형 전략" />
          <div className="lab-row xe-replay">
            <b>② 재생</b>
            {!fresh && <button type="button" className="btn btn--small btn--ghost" onClick={x.reset}>초기화</button>}
            <button type="button" className="btn btn--small" onClick={() => go(x.turn - 1)} disabled={x.turn <= 0}>◀ 이전</button>
            <button type="button" className="btn btn--small" onClick={() => go(x.turn + 1)} disabled={x.turn >= x.total || (fresh && x.turn >= runner.state.turn)}>다음 ▶</button>
            {!fresh && (x.playing
              ? <button type="button" className="btn btn--small btn--danger" onClick={() => x.setPlaying(false)}>■ 일시정지</button>
              : <button type="button" className="btn btn--small" onClick={() => x.setPlaying(true)} disabled={x.turn >= x.total}>▶ 자동 재생</button>)}
            {!fresh && <label className="hint">간격 <input type="number" min={1} max={30} value={x.gapS} onChange={(e) => x.setGapS(Number(e.target.value))} style={{ width: 48 }} /> s</label>}
            <label className="hint">턴 <input type="number" min={0} max={x.total} value={x.turn} onChange={(e) => go(Number(e.target.value))} style={{ width: 56 }} /> / {x.total}</label>
            <input type="range" min={0} max={x.total} value={x.turn} onChange={(e) => go(Number(e.target.value))} aria-label="턴으로 이동" className="ev-range" />
            <label className="hint">지원 대상 <select value={x.assisted} onChange={(e) => { endRun(); x.setAssisted(e.target.value as Speaker) }}><option value="A">A</option><option value="B">B</option></select></label>
          </div>
          {!fresh && <div className="lab-row">
            <span className="hint">상태: t1–t{evo.known} 준비됨{evo.progress ? ` · 만드는 중 ${evo.progress.done}/${evo.progress.target}` : ''}</span>
            <label className="lab-check lab-check--inline"><input type="checkbox" checked={evo.follow} onChange={(e) => evo.setFollow(e.target.checked)} /> 재생 위치까지 자동으로 만들기</label>
            {evo.progress
              ? <button type="button" className="btn btn--small btn--ghost" onClick={evo.cancel}>중지</button>
              : <>
                  <button type="button" className="btn btn--small" onClick={() => void evo.build(x.turn)} disabled={x.turn <= evo.known}>이 턴까지 상태 만들기</button>
                  <button type="button" className="btn btn--small btn--ghost" onClick={() => void evo.build(x.total)} disabled={evo.known >= x.total}>전체 미리 만들기</button>
                </>}
            <label className="lab-check lab-check--inline"><input type="checkbox" checked={still} onChange={(e) => setStill(e.target.checked)} /> 움직임 줄이기</label>
          </div>}
          {fresh && <p className="hint">상태: t1–t{evo.known} (이 실행에서 새로 만듦){evo.progress ? ` · 만드는 중 ${evo.progress.done}/${evo.progress.target}` : ''} · 상태 출처 <StatusBadge status={resultStatus(snapshotProvenance(cur), x.run)} /></p>}
        </section>
      )}

      {s && (
        <div className="ev-grid">
          <section className="lab-panel lab-panel--transcript" aria-label="대화">
            <h2>대화 (t{x.turn}까지)</h2>
            <div className="transcript xe-transcript">
              {s.turns.slice(0, x.turn).map((t) => (
                <button key={t.id} type="button" onClick={() => go(t.index)}
                  className={`utt utt--final utt--spk-${t.speaker} xe-turn${evidence.has(t.id) ? ' utt--evidence' : ''}${t.index === x.turn ? ' is-current' : ''}`}>
                  <span className="utt__time">{t.id}</span>
                  <span className="utt__body"><span className={`spk spk--${t.speaker} spk--confirmed`}>{t.speaker}</span><span className="utt__text">{t.text}</span></span>
                </button>
              ))}
              {x.turn === 0 && <p className="empty">다음 ▶ 으로 진행하세요. 지금 시점까지의 발화만 모델에 전달돼요.</p>}
            </div>
          </section>

          <section className="lab-panel ev-main" aria-label="시각화">
            <div className="lab-panel__bar">
              <h2>③ 대화 진화 보기 {cur ? `— t${cur.turn}` : ''}</h2>
              <span className="hint" title="마지막 조작(턴 이동·보기 전환) 또는 상태 도착부터 화면 반영까지">반영 <LayoutTime since={Math.max(mark, evo.arrivedAt)} /></span>
            </div>
            <div className="ev-tabs" role="tablist">
              {VIEWS.map((v) => (
                <button key={v.key} type="button" role="tab" aria-selected={!compare.length && view === v.key} title={v.hint}
                  className={`seg__btn${!compare.length && view === v.key ? ' is-active' : ''}`} onClick={() => { stamp(); setView(v.key); setCompare([]) }}>{v.label}</button>
              ))}
              <span className="hint">비교:</span>
              {VIEWS.map((v) => (
                <label key={v.key} className="lab-check lab-check--inline" title={`${v.label} 비교에 추가`}>
                  <input type="checkbox" checked={compare.includes(v.key)} onChange={(e) => { stamp(); setCompare((c) => (e.target.checked ? [...c, v.key].slice(-3) : c.filter((k) => k !== v.key))) }} />
                  {v.label.split('.')[0]}
                </label>
              ))}
            </div>
            <div className={`ev-views ev-views--${shown.length}`}>
              {shown.map((k) => (
                <div key={k} className="ev-view">
                  {shown.length > 1 && <h3>{VIEWS.find((v) => v.key === k)?.label}</h3>}
                  {renderView(k)}
                </div>
              ))}
            </div>
            <p className="hint ev-legend">
              실선 = 발화로 관찰 · 점선 = 모델 추정 · 점점선 = 불확실/제안 · 굵기·빈도는 중요도가 아닙니다 · 주제 상태: 현재 / 상위 맥락 / 최근({String(cur?.config?.recent_turns ?? 3)}턴 이내) / 잠잠함
            </p>
          </section>

          <aside className="lab-side">
            <section className="lab-panel" aria-label="선택 항목">
              <h2>④ 근거 살펴보기</h2>
              {!selected && <p className="hint">시각화에서 주제·관심·연결·방향을 누르면 근거 발화와 상태가 여기 나와요.</p>}
              {cur && selected && <Inspector s={cur} id={selected} textOf={textOf} />}
            </section>
            <section className="lab-panel" aria-label="연구 진단">
              <h2>연구 진단</h2>
              {cur ? <Diagnostics s={cur} prev={evo.previous} /> : <p className="hint">상태가 준비되면 표시돼요.</p>}
            </section>
          </aside>
        </div>
      )}

      {s && (
        <section className="lab-panel" aria-label="사회적 제안과 단서">
          <div className="lab-panel__bar">
            <h2>⑤ 사회적 제안 → 단서 표현 {x.turn ? `(t${x.turn}, 지원 대상 ${x.assisted})` : ''}</h2>
            {x.busy && <span className="pill pill--warn">{x.busy}</span>}
          </div>
          <p className="hint">
            세 입력 조건은 서로 독립적으로 생성됩니다(입력이 다르므로 같은 입력인 척 비교하지 않음). 근거가 부족하면 제안을 만들지 않아요. 표현 비교는 아래에서 고른 제안 하나를 고정하고 형식만 바꿉니다.
          </p>
          <div className="ev-conds">
            {CONDITIONS.map((c) => {
              const r = evo.conditionResults.find((z) => z.condition === c.key)
              return (
                <div key={c.key} className="ev-cond">
                  <div className="lab-row">
                    <b>{c.label}</b>
                    <button type="button" className="btn btn--small" disabled={x.turn < 1 || !!evo.pending || !!r || runner.state.phase === 'processing'} onClick={() => void evo.suggest(c.key)}>
                      {evo.pending === c.key ? '생성 중…' : r ? '생성됨' : '생성'}
                    </button>
                  </div>
                  <p className="hint">{c.detail}</p>
                  {r && (
                    <>
                      <p className="hint">
                        <StatusBadge status={resultStatus(r, x.run)} />{' '}
                        입력: {r.input.turn_ids.length ? `${r.input.turn_ids[0]}–${r.input.turn_ids[r.input.turn_ids.length - 1]}` : '—'}
                        {r.input.state ? ` + 상태 t${r.input.state.turn} (${r.input.state.ids.length} id)` : ''} · {r.cached ? '캐시' : `${r.latency_ms ?? '—'} ms`}
                        {r.status === 'insufficient_context' && ' · 맥락 부족: 제안하지 않음'}
                        {r.status === 'none' && ' · 근거 있는 제안 없음'}
                        {r.status === 'error' && ` · 오류 ${r.error}`}
                        {r.dropped?.length ? ` · 버린 후보 ${r.dropped.length} (${r.dropped.map((d) => d.reason).join(', ')})` : ''}
                      </p>
                      {r.candidates.map((cand) => (
                        <button key={cand.id} type="button" className={`xe-cand${x.selected === cand ? ' is-selected' : ''}`} onClick={() => void x.select(cand)} disabled={!!x.busy}>
                          <span className="cue-chip cue-chip--cat">{cand.category_ko}</span>
                          <span className="xe-cand__action">{cand.action}</span>
                          <span className="xe-cand__meta">
                            근거 {cand.evidence_utterance_ids.join(', ')}
                            {cand.state_refs ? ` · 상태 ${cand.state_refs.join(', ') || '없음(불확실)'}` : ''}
                            {cand.state_refs_dropped?.length ? ` · 없는 id 제거 ${cand.state_refs_dropped.join(', ')}` : ''} · {cand.rationale}
                          </span>
                        </button>
                      ))}
                    </>
                  )}
                </div>
              )
            })}
          </div>
          {x.selected && (
            <div className="ev-rep">
              <div className="xg-source">
                <b>기반 제안 (고정)</b> [{x.selected.category_ko}] {x.selected.action}
                {cur && (x.selected as StateCandidate).state_refs && (
                  <div className="hint">
                    상태 근거: {((x.selected as StateCandidate).state_refs ?? []).map((r) => (
                      <button key={r} type="button" className="cue-chip" onClick={() => setSelected(r)}>{r} {topicLabel(cur, r) !== r ? topicLabel(cur, r) : ''}</button>
                    ))}
                  </div>
                )}
              </div>
              {!rep && <p className="hint">{x.busy ?? '표현을 기다리는 중'}</p>}
              {x.represent?.status === 'error' && <p className="alert">표현 생성 오류: {x.represent.error}</p>}
              {rep && (
                <>
                  <p className="hint">{consistent ? '✓ 모든 형식이 같은 제안에서 만들어졌어요.' : '⚠ 표현이 다른 제안에 대한 것입니다.'} {rep.cached ? '(캐시)' : `${rep.latency_ms} ms`}</p>
                  <div className="ev-formats">
                    {(['keyword', 'short_text', 'full_sentence', 'icon_label', 'diagram'] as FormatKey[]).map((k) => (
                      <div key={k} className="ev-format">
                        <span className="hint">{k} <StatusBadge status={k === 'diagram' || k === 'icon_label' ? DETERMINISTIC : resultStatus(rep, x.run)} /></span>
                        <FormatView k={k} reps={rep.representations} assisted={x.assisted} />
                        <FormatDetails k={k} data={rep.representations[k] as unknown as Record<string, unknown>} suggestion={x.selected} explanation={x.explanationFor(k)}
                          explaining={x.explaining === k} onExplain={() => void x.explain(k)} />
                      </div>
                    ))}
                  </div>
                  {x.strategies?.status === 'ok' && (
                    <>
                      <p className="hint">
                        정보 유형 전략 (같은 제안 {sameSuggestion(x.selected, x.strategies.suggestion) ? '✓' : '⚠ 다름'}) · {x.strategies.cached ? '캐시' : `${x.strategies.latency_ms} ms`} <StatusBadge status={resultStatus(x.strategies, x.run)} />
                      </p>
                      <div className="ev-formats">
                        {STRATEGY_FORMATS.map(({ key, label }) => (
                          <div key={key} className="ev-format">
                            <span className="hint">{label}</span>
                            <StrategyView k={key} st={x.strategies!.strategies} />
                            <FormatDetails k={key} data={x.strategies!.strategies[key] as unknown as Record<string, unknown>} suggestion={x.selected} explanation={x.explanationFor(key)}
                              explaining={x.explaining === key} onExplain={() => void x.explain(key)} />
                          </div>
                        ))}
                      </div>
                    </>
                  )}
                  {x.strategies?.status === 'error' && <p className="alert">전략 생성 오류: {x.strategies.error}</p>}
                  <button type="button" className="btn btn--primary btn--small" onClick={pinSelected} disabled={!cur}>F. 적응형 단일 단서로 미리보기 (t{x.turn}에 고정)</button>
                </>
              )}
            </div>
          )}
          {pins.length > 0 && <p className="hint">고정한 제안: {pins.map((p) => `t${p.turn} "${p.short}"`).join(', ')} <button type="button" className="spk-btn" onClick={() => setPins([])}>모두 해제</button></p>}
          <p className="hint">전환 표시: {Object.values(KIND_KO).join(' / ')} · 방향 종류: {Object.values(DIRECTION_KO).join(' / ')}</p>
        </section>
      )}

      {s && x.turn > 0 && (
        <GenerationInspector
          status={<StatusBadge status={resultStatus(x.strategies ?? x.represent ?? snapshotProvenance(cur), x.run)} busy={!!x.busy || !!evo.progress || !!evo.pending} />}
          parts={[
            { part: `대화 상태 갱신 (t${x.turn})`, result: snapshotProvenance(cur) },
            ...evo.conditionResults.map((r) => ({ part: `사회적 제안 · ${CONDITIONS.find((c) => c.key === r.condition)?.label ?? r.condition}`, result: r })),
            { part: '표현 7형식', result: x.represent },
            { part: '정보 유형 전략', result: x.strategies },
            { part: '모델 설명 (제안)', result: x.explanationFor('suggestion') },
          ]}
          evidence={
            <EvidencePanel turns={s.turns} turn={x.turn} assisted={x.assisted} candidate={x.selected}
              contextIds={evo.conditionResults.find((r) => r.condition === (x.selected as StateCandidate | null)?.condition)?.input.turn_ids ?? []}
              extra={cur && (
                <div className="gi-state">
                  <b>이전 대화 상태</b>{' '}
                  {(x.selected as StateCandidate | null)?.state_refs?.length
                    ? <>t{cur.turn} 상태에서 인용: {(x.selected as StateCandidate).state_refs!.map((r) => (
                        <button key={r} type="button" className="cue-chip" onClick={() => setSelected(r)}>{r} {topicLabel(cur, r) !== r ? topicLabel(cur, r) : ''}</button>
                      ))} <span className="hint">(T=주제 · I=관심 · R=연결 · Q=질문 · D=가능한 방향 — 관찰/추정/제안 구분은 ④ 근거 살펴보기)</span></>
                    : <span className="hint">{x.selected ? '이 제안은 상태를 인용하지 않음 (입력 조건이 상태를 쓰지 않거나 인용 없음)' : '제안을 고르면 인용한 상태 항목이 표시돼요'}</span>}
                </div>
              )} />
          }
          explanation={x.selected
            ? <ExplanationBox result={x.explanationFor('suggestion')} busy={x.explaining === 'suggestion'} onRequest={() => void x.explain('suggestion')} label="선택한 제안에 대한 모델 설명 요청" />
            : <p className="hint">제안을 하나 고르면 설명을 요청할 수 있어요.</p>}
        />
      )}
    </div>
  )
}
