// Social Cue Representation Explorer (#explore). Researcher-driven, offline exploration of how ONE social
// suggestion looks in different cue formats. Not a real-time intervention recommendation; it never touches the
// production Cue Engine except in Natural Mode, which only replays turns through the unchanged engine.
// Workflow: choose a scenario -> replay -> generate social suggestions -> compare representations (+ batch).

import { useLayoutEffect, useRef, useState } from 'react'
import { useExplorer } from '../../hooks/useExplorer'
import { ANNOTATION_TAGS, FORMATS, sourceLabel, type AnnotationTag, type FormatAnnotation, type FormatKey, type RepresentResult, type Speaker } from '../../explore/types'
import { BatchPanel } from './BatchPanel'
import { FormatView } from './CueFormats'
import { ScriptLoader } from './ScriptLoader'

const DECISION_KO: Record<string, string> = {
  NO_SUPPORT_NEEDED: '지원 불필요',
  HOLD_FOR_NEXT_TURN: '보류',
  SUPPORT_NOW: '지금 지원',
  SUPPRESS_AS_REDUNDANT: '중복 억제',
}

function yesNo(v: boolean | null | undefined): string {
  return v === true ? '예' : v === false ? '아니오' : '—'
}

function complexityText(c: Record<string, number> | undefined): string {
  if (!c) return '—'
  const names: Record<string, string> = { chars: '글자', words: '어절', icons: '아이콘', nodes: '노드', edges: '연결', elements: '요소' }
  return Object.entries(c).map(([k, v]) => `${names[k] ?? k} ${v}`).join(' · ')
}

/** Time from the response arriving to this cell being laid out (written to the DOM directly, no re-render). */
function RenderTime({ receivedAt }: { receivedAt?: number }) {
  const ref = useRef<HTMLSpanElement>(null)
  useLayoutEffect(() => {
    if (ref.current && receivedAt !== undefined) ref.current.textContent = `${Math.max(0, performance.now() - receivedAt).toFixed(1)} ms`
  }, [receivedAt])
  return <span ref={ref}>—</span>
}

function AnnotationBox({ value, onChange }: { value: FormatAnnotation | undefined; onChange: (a: FormatAnnotation) => void }) {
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

function Gallery({ rep, assisted, inspect, annotations, onAnnotate }: {
  rep: RepresentResult
  assisted: Speaker
  inspect: boolean
  annotations: Partial<Record<FormatKey, FormatAnnotation>>
  onAnnotate: (k: FormatKey, a: FormatAnnotation) => void
}) {
  return (
    <div className="xg-grid">
      {FORMATS.map(({ key, label }) => {
        const f = rep.representations[key] as { status: string; complexity?: Record<string, number>; warnings: string[]; model_limitation?: string; topic_kept: boolean | null; action_kept: boolean | null }
        return (
          <section key={key} className={`xg-cell xg-cell--${f.status}`} aria-label={label}>
            <h3>{label}</h3>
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
          </section>
        )
      })}
    </div>
  )
}

function GlancePreview({ rep, assisted }: { rep: RepresentResult; assisted: Speaker }) {
  const [k, setK] = useState<FormatKey>('keyword')
  return (
    <section className="lab-panel xp" aria-label="참가자 화면 미리보기">
      <div className="lab-panel__bar">
        <h2>참가자 화면 미리보기</h2>
        <span className="hint">단서만 보입니다 (설명·근거 없음)</span>
      </div>
      <div className="xp__switch" role="group">
        {FORMATS.map(({ key, label }) => (
          <button key={key} type="button" className={`seg__btn${k === key ? ' is-active' : ''}`} onClick={() => setK(key)}>
            {label.split('. ')[1]}
          </button>
        ))}
      </div>
      <div className="xp__frame">
        <FormatView k={k} reps={rep.representations} assisted={assisted} />
      </div>
    </section>
  )
}

export function ExplorerView() {
  const x = useExplorer()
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
            onScenario={(id) => void x.loadScenario(id)}
            onServer={(name) => void x.loadScript(name)}
            onParse={(text, name, format, source) => void x.parsePreview(text, name, format, source)}
            onConfirm={x.confirmPreview}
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
              <select value={x.assisted} onChange={(e) => x.setAssisted(e.target.value as Speaker)} disabled={batchRunning}>
                <option value="A">A</option>
                <option value="B">B</option>
              </select>
            </label>
          </div>
          {!s && <p className="empty">위에서 대화를 고르세요.</p>}
          {s && (
            <>
              <div className="lab-row xe-replay">
                <button type="button" className="btn btn--small btn--ghost" onClick={x.reset} title="턴 0으로 돌아가고 Natural Mode 상태도 초기화">초기화</button>
                <button type="button" className="btn btn--small" onClick={() => x.setTurn(1)} disabled={x.turn === 1}>시작</button>
                <button type="button" className="btn btn--small" onClick={() => x.setTurn(x.turn - 1)} disabled={x.turn <= 0}>◀ 이전</button>
                <button type="button" className="btn btn--small" onClick={() => x.setTurn(x.turn + 1)} disabled={x.turn >= x.total}>다음 ▶</button>
                {x.playing ? (
                  <button type="button" className="btn btn--small btn--danger" onClick={() => x.setPlaying(false)}>■ 일시정지</button>
                ) : (
                  <button type="button" className="btn btn--small" onClick={() => x.setPlaying(true)} disabled={x.turn >= x.total}>▶ 자동 재생</button>
                )}
                <label className="hint">
                  간격 <input type="number" min={1} max={30} value={x.gapS} onChange={(e) => x.setGapS(Number(e.target.value))} style={{ width: 48 }} /> s
                </label>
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
                    className={`utt utt--final utt--spk-${t.speaker} xe-turn${evidence.has(t.id) ? ' utt--evidence' : ''}${t.index === x.turn ? ' is-current' : ''}`}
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
              <button type="button" className={`seg__btn${x.mode === 'natural' ? ' is-active' : ''}`} onClick={() => x.setMode('natural')}>Natural Mode</button>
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
              <button type="button" className="btn btn--primary btn--small" onClick={() => void x.generate()} disabled={!s || x.turn < 1 || !!x.busy || batchRunning}>
                후보 사회적 제안 만들기
              </button>
              {x.suggest && (
                <div className="xe-cands">
                  <p className="hint">
                    {x.suggest.status === 'none' && '이 시점에는 근거 있는 제안이 없다고 판단했어요. '}
                    {x.suggest.status === 'error' && `생성 오류: ${x.suggest.error}. `}
                    {x.suggest.cached ? '캐시된 결과' : `${x.suggest.latency_ms} ms`} · 모델이 본 발화 {x.suggest.context_ids.length}개
                    {x.suggest.dropped?.length ? ` · 버린 후보 ${x.suggest.dropped.length}개 (${x.suggest.dropped.map((d) => d.reason).join(', ')})` : ''}
                  </p>
                  {x.suggest.candidates.map((c) => (
                    <button key={c.id} type="button" className={`xe-cand${x.selected?.id === c.id ? ' is-selected' : ''}`} onClick={() => void x.select(c)} disabled={!!x.busy || batchRunning}>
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
          {x.represent?.status === 'ok' && <GlancePreview rep={x.represent} assisted={x.assisted} />}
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

      {x.mode === 'explore' && x.selected && (
        <section className="lab-panel" aria-label="표현 갤러리">
          <div className="lab-panel__bar">
            <h2>④ 표현 비교 — 같은 제안, 일곱 가지 표현</h2>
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
          {x.represent?.status === 'ok' && <Gallery rep={x.represent} assisted={x.assisted} inspect={inspect} annotations={x.annotations} onAnnotate={x.annotate} />}
          <p className="hint">* 개념/행동 유형 유지는 키워드 일치로 본 휴리스틱입니다. 참가자가 이해하는지에 대한 판정이 아니며, 어느 형식이 더 낫다는 평가도 아닙니다.</p>
        </section>
      )}

      {s && <BatchPanel key={`${s.id}:${x.assisted}`} script={s} assisted={x.assisted} onInspect={x.inspect} onRunning={setBatchRunning} />}
    </div>
  )
}
