// "Analyze Scenario": offline batch exploration of the loaded script, clearly separate from replay and from any
// real-time assistance. Results are reviewable per turn (click a row to open it in the main view) and exportable
// as JSON or CSV (local download).

import { useEffect, useState } from 'react'
import { useScenarioBatch, type BatchSettings } from '../../hooks/useScenarioBatch'
import { batchFileName, batchToCsv, download } from '../../explore/exportRecord'
import { eligibleTurns } from '../../explore/replay'
import type { LoadedScript, Speaker, SuggestResult } from '../../explore/types'

const DECISION_KO: Record<string, string> = { NO_SUPPORT_NEEDED: '지원 불필요', HOLD_FOR_NEXT_TURN: '보류', SUPPORT_NOW: '지금 지원', SUPPRESS_AS_REDUNDANT: '중복 억제' }

export function BatchPanel({ script, assisted, onInspect, onRunning }: {
  script: LoadedScript
  assisted: Speaker
  onInspect: (turn: number, suggest: SuggestResult | null) => void
  onRunning: (running: boolean) => void
}) {
  const b = useScenarioBatch(script, assisted)
  const [settings, setSettings] = useState<BatchSettings>({ mode: 'explore', eligible: 'partner_turns', reps: 'none', gapS: 2 })
  const { cancel } = b
  useEffect(() => onRunning(b.running), [b.running, onRunning])
  useEffect(() => () => cancel(), [cancel]) // unmount = a different script or speaker (the parent keys this panel)

  const steps = settings.mode === 'explore' ? eligibleTurns(script.turns, assisted, settings.eligible).length : script.turns.length
  const calls = settings.mode === 'explore' ? `LLM 호출 최대 ${steps * (1 + (settings.reps === 'none' ? 0 : settings.reps === 'first' ? 1 : 3))}회` : `실제 시간 약 ${Math.round((steps * settings.gapS) / 60)}분 이상`
  const r = b.result
  const set = (patch: Partial<BatchSettings>) => setSettings((s) => ({ ...s, ...patch }))

  return (
    <section className="lab-panel xb" aria-label="시나리오 일괄 분석">
      <div className="lab-panel__bar">
        <h2>시나리오 일괄 분석 (오프라인)</h2>
        <span className="hint">연구자용 사후 분석입니다. 실시간 지원이 아니며 참가자에게 보이지 않아요. 각 턴은 그 턴까지의 발화만 사용합니다.</span>
      </div>
      <div className="lab-row lab-row--fields">
        <label>
          모드
          <select value={settings.mode} onChange={(e) => set({ mode: e.target.value as BatchSettings['mode'] })} disabled={b.running}>
            <option value="explore">Exploration (후보 제안)</option>
            <option value="natural">Natural (단서 엔진 판단)</option>
          </select>
        </label>
        {settings.mode === 'explore' ? (
          <>
            <label>
              대상 턴
              <select value={settings.eligible} onChange={(e) => set({ eligible: e.target.value as BatchSettings['eligible'] })} disabled={b.running}>
                <option value="partner_turns">상대가 말한 직후 턴</option>
                <option value="all_turns">모든 턴 (2턴부터)</option>
              </select>
            </label>
            <label>
              표현 생성
              <select value={settings.reps} onChange={(e) => set({ reps: e.target.value as BatchSettings['reps'] })} disabled={b.running}>
                <option value="none">안 함 (제안만)</option>
                <option value="first">첫 번째 후보만</option>
                <option value="all">모든 후보</option>
              </select>
            </label>
          </>
        ) : (
          <label>
            턴 간격 (s)
            <input type="number" min={0} max={30} value={settings.gapS} onChange={(e) => set({ gapS: Math.max(0, Math.min(30, Number(e.target.value) || 0)) })} disabled={b.running} style={{ width: 56 }} />
          </label>
        )}
        <span className="hint">
          {steps}턴 · {calls}
        </span>
        {b.running ? (
          <button type="button" className="btn btn--small btn--danger" onClick={b.cancel}>
            ■ 취소
          </button>
        ) : (
          <button type="button" className="btn btn--small btn--primary" onClick={() => void b.start(settings)} disabled={steps === 0}>
            시나리오 분석 시작
          </button>
        )}
      </div>
      {settings.mode === 'natural' && <p className="hint">Natural 일괄 분석은 별도 단서 엔진 세션에 턴을 실제 시간 간격으로 넣습니다. 엔진의 쿨다운·표시 시간이 실제 시간 기준이라 간격에 따라 결과가 달라집니다.</p>}
      {b.progress && (
        <div className="xb-progress" aria-live="polite">
          <progress max={b.progress.total} value={b.progress.done} />
          <span className="hint">
            {b.progress.done}/{b.progress.total}
            {b.running && b.progress.current ? ` · 턴 ${b.progress.current} 처리 중` : ''}
            {!b.running && r && !r.completed ? ' · 취소됨 (완료된 턴만 기록)' : ''}
          </span>
        </div>
      )}
      {b.error && <p className="alert">{b.error}</p>}
      {r && (
        <>
          <div className="lab-row">
            <button type="button" className="btn btn--small btn--ghost" onClick={() => download(JSON.stringify(r, null, 2), batchFileName(r, 'json'), 'application/json')} disabled={b.running}>
              JSON 내보내기
            </button>
            <button type="button" className="btn btn--small btn--ghost" onClick={() => download(batchToCsv(r), batchFileName(r, 'csv'), 'text/csv;charset=utf-8')} disabled={b.running}>
              CSV 내보내기
            </button>
            <span className="hint">LLM이 만든 탐색용 후보이며 정답 레이블이 아닙니다. 내보낸 파일에는 대화 내용이 들어 있으니 git에 올리지 마세요.</span>
          </div>
          <div className="xb-table-wrap">
            <table className="xb-table">
              <thead>
                {r.explore ? (
                  <tr><th>턴</th><th>상태</th><th>후보 (유형 · 행동)</th><th>키워드 / 짧은 텍스트</th><th>지연</th></tr>
                ) : (
                  <tr><th>턴</th><th>화자</th><th>판단</th><th>결과</th><th>단서</th></tr>
                )}
              </thead>
              <tbody>
                {r.explore?.map((e) => (
                  <tr key={e.turn} onClick={() => onInspect(e.turn, e.suggest)} title="이 턴을 위에서 열기" className="xb-row">
                    <td>t{e.turn}</td>
                    <td>{e.suggest?.status ?? 'error'}{e.error ? ` (${e.error})` : e.suggest?.error ? ` (${e.suggest.error})` : ''}</td>
                    <td>
                      {e.suggest?.candidates.map((c) => (
                        <div key={c.id}>
                          <span className="cue-chip cue-chip--cat">{c.category_ko}</span> {c.action}
                        </div>
                      ))}
                    </td>
                    <td>
                      {e.representations.map((x) => (
                        <div key={x.candidate_id}>
                          {x.result?.status === 'ok' ? `${x.result.representations.keyword.text} / ${x.result.representations.short_text.text}` : `오류 ${x.error ?? x.result?.error ?? ''}`}
                        </div>
                      ))}
                    </td>
                    <td>{e.suggest ? (e.suggest.cached ? '캐시' : `${e.suggest.latency_ms ?? '—'} ms`) : '—'}</td>
                  </tr>
                ))}
                {r.natural?.map((e) => (
                  <tr key={e.turn} onClick={() => onInspect(e.turn, null)} className="xb-row">
                    <td>t{e.turn}</td>
                    <td>{e.speaker}{e.speaker === assisted ? ' (지원 대상)' : ''}</td>
                    <td>{e.decision ? `${DECISION_KO[e.decision.decision] ?? e.decision.decision} · ${e.decision.stage}` : e.error ? `오류 ${e.error}` : '판단 없음'}</td>
                    <td>{e.decision ? `${e.decision.outcome}${e.decision.suppression ? ` (${e.decision.suppression})` : ''}` : ''}</td>
                    <td>{e.cue ? <b>{e.cue.keyword}</b> : ''}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  )
}
