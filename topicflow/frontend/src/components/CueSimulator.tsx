// Cue Simulator: A/B text conversation -> the same Cue Engine as Live Voice (no STT/diarization in the loop).
// Left: conversation (manual input, scenarios, step / run / replay). Center + right: the shared CuePanel.

import { useState, type FormEvent } from 'react'
import { useCueSimulator } from '../hooks/useCueSimulator'
import { CuePanel } from './CuePanel'

export function CueSimulator() {
  const sim = useCueSimulator()
  const [speaker, setSpeaker] = useState<'A' | 'B' | 'unknown'>('A')
  const [text, setText] = useState('')
  const [gap, setGap] = useState(4)
  const m = sim.model
  const evidence = new Set(m.current?.evidence_utterance_ids ?? [])
  const sc = sim.scenario
  const unavailable = sim.status && !sim.status.available ? (sim.status.reason ?? '꺼짐') : null

  const submit = (e: FormEvent) => {
    e.preventDefault()
    const t = text.trim()
    if (!t) return
    void sim.addUtterance(speaker, t)
    setText('')
    setSpeaker((s) => (s === 'A' ? 'B' : s === 'B' ? 'A' : s)) // convenience only; any order is allowed
  }

  return (
    <div className="lab">
      {sim.error && (
        <div className="alert" role="alert">
          <span>{sim.error}</span>
          <button type="button" className="alert__close" onClick={sim.dismissError} aria-label="닫기">
            ×
          </button>
        </div>
      )}
      <div className="lab-grid3">
        <section className="lab-panel lab-panel--transcript" aria-label="시뮬레이션 대화">
          <div className="lab-panel__bar">
            <h2>대화 시뮬레이터</h2>
            <span className="hint">
              {sim.status?.available ? `${sim.status.model} · ${sim.status.endpoint} · LLM ${sim.status.llm}` : `단서 엔진 사용 불가 (${sim.status?.reason ?? '확인 중'})`}
            </span>
          </div>
          <div className="lab-row lab-row--fields">
            <label>
              시나리오
              <select value={sim.scenarioId} onChange={(e) => void sim.loadScenario(e.target.value)} disabled={sim.running}>
                <option value="">(직접 입력)</option>
                {sim.scenarios.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.title}
                  </option>
                ))}
              </select>
            </label>
            {sc && (
              <>
                <button type="button" className="btn btn--small" onClick={() => void sim.step()} disabled={sim.busy || sim.running || sim.cursor >= sc.turns.length}>
                  한 턴 진행 ({sim.cursor}/{sc.turns.length})
                </button>
                <button type="button" className="btn btn--small" onClick={() => void sim.runAll(gap * 1000)} disabled={sim.busy || sim.running || sim.cursor >= sc.turns.length}>
                  끝까지 자동 진행
                </button>
                <button type="button" className="btn btn--small btn--ghost" onClick={() => void sim.replay(gap * 1000)} disabled={sim.running}>
                  처음부터 다시 (Replay)
                </button>
                {sim.running && (
                  <button type="button" className="btn btn--small btn--danger" onClick={sim.stop}>
                    멈춤
                  </button>
                )}
                <label title="자동 진행 시 턴 사이 간격(실제 시간). 쿨다운·표시 시간이 실제 대화처럼 동작해요.">
                  간격
                  <input type="number" min={0} max={30} step={0.5} value={gap} onChange={(e) => setGap(Number(e.target.value))} style={{ width: 56 }} /> s
                </label>
              </>
            )}
          </div>
          {sc && (
            <p className="hint">
              기대: {sc.expect.cue === true ? '단서가 나올 만한 대화' : sc.expect.cue === false ? '단서가 필요 없는 대화' : String(sc.expect.cue)}
              {sc.expect.categories ? ` · ${sc.expect.categories.join(', ')}` : ''} · 지원 대상 {sc.assisted_speaker}. {sc.expect.note}
            </p>
          )}
          <div className="transcript" aria-live="polite">
            {m.utterances.length === 0 && <p className="empty">시나리오를 고르거나 아래에서 A/B 발화를 직접 입력해 보세요. 마이크·음성 인식 없이 같은 단서 엔진이 동작해요.</p>}
            {m.utterances.map((u) => (
              <div key={u.id} className={`utt utt--final utt--spk-${u.speaker === 'A' || u.speaker === 'B' ? u.speaker : 'unknown'}${evidence.has(u.id) ? ' utt--evidence' : ''}`}>
                <span className="utt__time">{u.id}</span>
                <span className="utt__body">
                  <span className={`spk spk--${u.speaker === 'A' || u.speaker === 'B' ? u.speaker : 'unknown'} spk--confirmed`}>{u.speaker === 'unknown' ? '?' : u.speaker}</span>
                  <span className="utt__text">{u.text}</span>
                </span>
                {u.is_question && <span className="utt__meta">질문</span>}
              </div>
            ))}
          </div>
          <form className="sim-composer" onSubmit={submit}>
            <select value={speaker} onChange={(e) => setSpeaker(e.target.value as 'A' | 'B' | 'unknown')} aria-label="화자">
              <option value="A">A</option>
              <option value="B">B</option>
              <option value="unknown">?</option>
            </select>
            <input value={text} onChange={(e) => setText(e.target.value)} placeholder="발화를 입력하고 Enter" maxLength={500} disabled={sim.running} />
            <button type="submit" className="btn btn--primary btn--small" disabled={sim.busy || sim.running || !text.trim()}>
              추가
            </button>
          </form>
        </section>
        <CuePanel
          model={m}
          unavailable={unavailable}
          onConfig={(u) => void sim.configure(u)}
          onTrigger={() => void sim.action('trigger')}
          onForce={sim.status?.allow_force ? () => void sim.action('force') : undefined}
          onDismiss={() => void sim.action('dismiss')}
          onReset={() => void sim.action('reset')}
          busy={sim.busy}
        />
      </div>
    </div>
  )
}
