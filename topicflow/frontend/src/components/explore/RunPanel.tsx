// Execution mode for scenario replay: Cached Replay (existing behaviour: shared server cache, fast visual exploration)
// or Fresh Inference / Live Scenario Replay (new run id = isolated cache namespace, clean conversation state, exactly
// one new utterance per step, new model inference each step, actual latency shown). Live microphone input is a
// different path (Live Voice Lab), linked here, not duplicated.

import { useState } from 'react'
import { modelMs, PHASE_KO, type RunState } from '../../explore/runner'
import { stageLabel } from '../../explore/inspect'
import type { useRunner } from '../../hooks/useRunner'

export type ReplayMode = 'cached' | 'fresh'

const STEP_KO = { processing: '처리 중', done: '완료', failed: '실패', cancelled: '취소됨' } as const
const STATUS_TONE: Record<string, string> = { ok: 'ok', none: 'ok', skipped: 'muted', insufficient_context: 'muted', error: 'warn', cancelled: 'warn' }

export function RunPanel({ mode, onMode, runner, total, onExport, perTurn }: {
  mode: ReplayMode
  onMode: (m: ReplayMode) => void
  runner: ReturnType<typeof useRunner>
  total: number
  onExport: (includePrompts: boolean) => void
  perTurn: string // what one step runs, e.g. "제안 → 첫 제안의 표현 7형식 → 정보 유형 전략"
}) {
  const s: RunState = runner.state
  const [prompts, setPrompts] = useState(false)
  const active = s.runId !== null
  const last = s.steps[s.steps.length - 1]
  return (
    <div className="rp">
      <div className="lab-row">
        <b>실행 방식</b>
        <span className="seg" role="group" aria-label="실행 방식">
          <button type="button" className={`seg__btn${mode === 'cached' ? ' is-active' : ''}`} onClick={() => onMode('cached')}>Cached Replay</button>
          <button type="button" className={`seg__btn${mode === 'fresh' ? ' is-active' : ''}`} onClick={() => onMode('fresh')}>Fresh Inference</button>
        </span>
        <a className="hint" href="#voice" title="마이크 입력 → 화자 분리 → 실시간 단서 엔진 (스크립트 재생과 별개)">실시간 마이크는 Live Voice Lab →</a>
      </div>
      {mode === 'cached' ? (
        <p className="hint">
          Cached Replay: 같은 대화·턴·지원 대상·모델 설정의 결과를 서버 캐시에서 재사용합니다 (빠른 시각 탐색). 각 결과에 <b>캐시된 결과</b> 또는 <b>새로 생성</b>이 표시돼요.
          모델 추론은 "후보 만들기"나 제안 선택 때만 일어나고, 형식·보기 전환은 모델을 다시 부르지 않아요.
        </p>
      ) : (
        <>
          <p className="hint">
            Fresh Inference / Live Scenario Replay: 대본은 미리 정해져 있지만 해석과 제안은 <b>새로 추론</b>합니다. 새 실행마다 깨끗한 상태에서 시작하고 (서버 캐시는 실행별로 분리),
            한 단계에 발화 하나만 공개한 뒤 <b>{perTurn}</b>을 실행합니다. 처리 중에는 다음 발화를 공개하지 않아요 (대기열 없음).
          </p>
          <div className="lab-row">
            <button type="button" className="btn btn--small btn--primary" onClick={runner.start}>{active ? '새 실행 시작 (처음부터)' : 'Fresh 실행 시작'}</button>
            <span className="seg" role="group" aria-label="진행 방식">
              <button type="button" className={`seg__btn${s.pacing === 'manual' ? ' is-active' : ''}`} onClick={() => runner.setPacing('manual', s.gapS)}>수동 (한 단계씩)</button>
              <button type="button" className={`seg__btn${s.pacing === 'timed' ? ' is-active' : ''}`} onClick={() => runner.setPacing('timed', s.gapS)}>시간 간격 자동</button>
            </span>
            {s.pacing === 'timed' && (
              <label className="hint">처리 후 간격 <input type="number" min={0} max={120} value={s.gapS} onChange={(e) => runner.setPacing('timed', Number(e.target.value))} style={{ width: 48 }} /> s</label>
            )}
            {active && s.pacing === 'manual' && <button type="button" className="btn btn--small" onClick={runner.step} disabled={s.phase !== 'waiting'}>다음 발화 공개 + 추론 ▶</button>}
            {active && s.pacing === 'timed' && (s.phase === 'paused' || s.pauseAfter
              ? <button type="button" className="btn btn--small" onClick={runner.resume}>▶ 재개</button>
              : <button type="button" className="btn btn--small" onClick={runner.pause} disabled={!['waiting', 'processing'].includes(s.phase)}>■ 일시정지</button>)}
            {active && <button type="button" className="btn btn--small btn--danger" onClick={runner.cancel} disabled={!['waiting', 'processing', 'paused'].includes(s.phase)}>취소</button>}
          </div>
          {active && (
            <p className="hint" aria-live="polite">
              실행 <code>{s.runId}</code> · <span className={`gi-badge gi-badge--${s.phase === 'processing' ? 'processing' : s.phase === 'cancelled' ? 'cancelled' : 'fresh'}`}>{PHASE_KO[s.phase]}</span>
              {' '}· 공개 t{s.turn}/{total}{s.pauseAfter ? ' · 이 단계가 끝나면 일시정지' : ''}
              {s.phase === 'processing' && ' · 모델이 처리하는 동안 다음 발화는 기다립니다'}
              {last?.status === 'failed' && ` · t${last.turn} 실패: ${last.error} (확인 후 재개하거나 새 실행)`}
            </p>
          )}
          {active && s.steps.length > 0 && (
            <details className="gi-sec">
              <summary>단계 기록 ({s.steps.length}) — 언제 실제 추론이 일어났나</summary>
              <table className="ev-table gi-pipe">
                <thead><tr><th>턴</th><th>상태</th><th>전체 ms</th><th>모델 ms</th><th>단계</th></tr></thead>
                <tbody>
                  {[...s.steps].reverse().map((st) => (
                    <tr key={st.turn}>
                      <td>t{st.turn}</td>
                      <td>{STEP_KO[st.status]}</td>
                      <td>{st.wall_ms ?? '—'}</td>
                      <td>{modelMs(st) || '—'}</td>
                      <td className="gi-pipe__detail">
                        {st.stages.map((x, i) => (
                          <span key={i} className={`rp-stage rp-stage--${STATUS_TONE[x.status] ?? 'muted'}`} title={[x.detail, x.trace_id ? `trace ${x.trace_id}` : '', x.generated_at ?? ''].filter(Boolean).join(' · ')}>
                            {stageLabel(x.name)} {x.status}{x.cache_status ? ` · ${x.cache_status === 'hit' ? '캐시' : '새 추론'}` : ''}{x.ms != null ? ` · ${x.ms}ms` : ''}
                          </span>
                        ))}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </details>
          )}
        </>
      )}
      <div className="lab-row">
        <button type="button" className="btn btn--small btn--ghost" onClick={() => onExport(prompts)} disabled={mode === 'fresh' && !s.steps.length}>
          {mode === 'fresh' ? '이 실행 내보내기 (JSON)' : '재생 결과 내보내기 (JSON)'}
        </button>
        <label className="lab-check lab-check--inline" title="실제 모델 요청(대화 내용 포함)과 원 출력을 함께 넣습니다">
          <input type="checkbox" checked={prompts} onChange={(e) => setPrompts(e.target.checked)} /> 프롬프트·원 출력 포함
        </label>
        <span className="hint">브라우저 다운로드만 (서버에 저장·업로드하지 않음). 대화 내용이 들어 있으니 git에 올리지 마세요.</span>
      </div>
    </div>
  )
}
