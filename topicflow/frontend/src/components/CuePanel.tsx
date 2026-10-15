// Conversational Cue Engine panel, shared by Live Voice Lab (WebSocket) and the Cue Simulator (REST).
// Renders two grid cells: the cue stage (controls + current cue) and the research side (decision, evidence,
// conversation state, latency, decision log, cue history).

import { useEffect, useState } from 'react'
import { median, type CueConfig, type CueModel, type DecisionRecord, type Representation } from '../voice/cueModel'
import { CueView } from './CueView'

const CATEGORY_KO: Record<string, string> = {
  concept_connection: '개념 연결',
  analogy: '비유·번역',
  interest_alignment: '관심 교차',
  question_direction: '질문 방향',
  topic_transition: '주제 전환',
}
const DECISION_KO: Record<string, string> = {
  NO_SUPPORT_NEEDED: '지원 불필요',
  HOLD_FOR_NEXT_TURN: '다음 턴까지 보류',
  SUPPORT_NOW: '지금 지원',
  SUPPRESS_AS_REDUNDANT: '중복이라 억제',
}
const REASON_KO: Record<string, string> = {
  insufficient_context: '맥락 부족',
  cue_visible: '단서 표시 중',
  cooldown: '쿨다운',
  user_awaiting_answer: '사용자가 질문하고 답을 기다리는 중',
  disabled: '엔진 꺼짐',
  llm_unavailable: 'LLM 없음',
  llm_timeout: 'LLM 시간 초과',
  llm_busy: 'LLM 사용 중',
  llm_invalid_output: 'LLM 출력 형식 오류',
  internal_error: '내부 오류',
}
const SUPPRESS_KO: Record<string, string> = {
  duplicate_cue: '이미 보여 준 단서',
  near_duplicate_cue: '거의 같은 단서',
  is_current_topic: '현재 주제와 같음',
  already_discussed: '이미 다룬 주제',
  unsupported_evidence: '근거 발화 없음',
  keyword_too_long: '키워드가 너무 김',
  keyword_is_sentence: '키워드가 문장/질문',
  keyword_symbolic: '기호로 이은 키워드',
  keyword_repeats_source: '연결이 아니라 원래 개념 반복',
  invalid_brief_text: '설명 문장 오류',
  invalid_source: '시각 단서 개념 오류',
  empty_or_foreign_keyword: '빈/외국 문자 키워드',
}

function ms(v: number | null | undefined): string {
  return v == null ? '—' : `${v} ms`
}

interface Props {
  model: CueModel
  unavailable?: string | null
  onConfig: (update: Partial<CueConfig>) => void
  onTrigger: () => void
  onForce?: () => void // only when the server allows it (development)
  onDismiss: () => void
  onReset: () => void
  busy?: boolean
  clientDisplayMs?: number | null // browser-measured: final transcript received -> cue displayed (voice only)
  note?: string
}

function DecisionLine({ d, text }: { d: DecisionRecord; text: (id: string) => string }) {
  const time = d.at.slice(11, 23)
  const evidence = d.evidence_utterance_ids
  return (
    <li className={`cue-log__row cue-log__row--${d.outcome}`}>
      <span className="cue-log__time">{time}</span>
      <span className={`cue-badge cue-badge--${d.decision}`}>{DECISION_KO[d.decision] ?? d.decision}</span>
      <span className="cue-log__meta">
        {d.trigger} · {d.stage}
        {d.outcome !== 'no_cue' ? ` · ${d.outcome}` : ''}
        {d.suppression ? ` (${SUPPRESS_KO[d.suppression] ?? d.suppression})` : ''}
        {d.category ? ` · ${CATEGORY_KO[d.category] ?? d.category}` : ''}
        {d.decision_ms != null ? ` · 판단 ${d.decision_ms} ms` : ''}
        {d.generation_ms != null ? ` · 생성 ${d.generation_ms} ms` : ''}
        {d.event_to_display_ms != null ? ` · 발화→표시 ${d.event_to_display_ms} ms` : ''}
      </span>
      <span className="cue-log__reason">{d.stage === 'llm' ? d.reason : (REASON_KO[d.reason] ?? d.reason)}</span>
      {evidence.length > 0 && (
        <span className="cue-log__evidence">
          근거:{' '}
          {evidence.map((id) => (
            <span key={id} className="cue-chip" title={text(id)}>
              {id}
            </span>
          ))}
        </span>
      )}
    </li>
  )
}

export function CuePanel({ model, unavailable, onConfig, onTrigger, onForce, onDismiss, onReset, busy, clientDisplayMs, note }: Props) {
  const [now, setNow] = useState(() => performance.now())
  const showing = model.current !== null
  useEffect(() => {
    if (!showing) return
    const t = window.setInterval(() => setNow(performance.now()), 250) // drives the remaining-time bar only
    return () => window.clearInterval(t)
  }, [showing])

  const c = model.current
  const cfg = model.config
  const displayS = model.timing?.display_s ?? 20
  const elapsed = c && model.shownAt != null ? Math.max(0, (now - model.shownAt) / 1000) : 0
  const left = Math.max(0, displayS - elapsed)
  const byId = new Map(model.utterances.map((u) => [u.id, u]))
  const text = (id: string) => {
    const u = byId.get(id)
    return u ? `${u.speaker}: ${u.text}` : '(화면 기록 밖의 발화)'
  }
  const last = model.decisions[model.decisions.length - 1]
  const llm = model.decisions.filter((d) => d.stage === 'llm')
  const st = model.state
  const disabled = !!unavailable

  return (
    <>
      <section className="lab-panel cue-stage" aria-label="대화 단서">
        <div className="lab-panel__bar">
          <h2>F. 대화 단서</h2>
          <span className={`pill pill--${disabled ? 'bad' : cfg.enabled ? 'ok' : 'off'}`}>{disabled ? `사용 불가 (${unavailable})` : cfg.enabled ? '켜짐' : '꺼짐'}</span>
          {busy && <span className="pill pill--warn">분석 중</span>}
        </div>
        <div className="cue-controls">
          <label className="lab-check lab-check--inline">
            <input type="checkbox" checked={cfg.enabled} disabled={disabled} onChange={(e) => onConfig({ enabled: e.target.checked })} /> Cue Engine
          </label>
          <span className="seg" role="group" aria-label="지원 대상">
            지원 대상
            {(['A', 'B'] as const).map((s) => (
              <button key={s} type="button" className={`seg__btn spk-btn spk-btn--${s}${cfg.assisted_speaker === s ? ' is-active' : ''}`} onClick={() => onConfig({ assisted_speaker: s })} disabled={disabled}>
                {s}
              </button>
            ))}
          </span>
          <span className="seg" role="group" aria-label="표현 방식">
            {(
              [
                ['keyword', '키워드'],
                ['brief', '짧은 문장'],
                ['visual', '관계도'],
              ] as [Representation, string][]
            ).map(([r, label]) => (
              <button key={r} type="button" className={`seg__btn${cfg.representation === r ? ' is-active' : ''}`} onClick={() => onConfig({ representation: r })}>
                {label}
              </button>
            ))}
          </span>
          <span className="seg" role="group" aria-label="모드">
            {(['auto', 'manual'] as const).map((mode) => (
              <button key={mode} type="button" className={`seg__btn${cfg.mode === mode ? ' is-active' : ''}`} onClick={() => onConfig({ mode })} disabled={disabled}>
                {mode === 'auto' ? '자동' : '수동'}
              </button>
            ))}
          </span>
        </div>
        <div className="cue-controls">
          <button type="button" className="btn btn--small" onClick={onTrigger} disabled={disabled || !cfg.enabled} title="지금 대화로 판단만 실행합니다. 필요 없다고 판단하면 단서를 만들지 않아요.">
            지금 판단 (Manual Trigger)
          </button>
          <button type="button" className="btn btn--small btn--ghost" onClick={onDismiss} disabled={!c}>
            단서 지우기
          </button>
          <button type="button" className="btn btn--small btn--ghost" onClick={onReset} disabled={disabled} title="단서 엔진의 대화 맥락·단서 기록을 초기화합니다(전사·음성 세션은 그대로).">
            단서 세션 초기화
          </button>
          {onForce && (
            <button type="button" className="btn btn--small btn--danger" onClick={onForce} disabled={disabled} title="개발용: 판단을 건너뛰고 렌더러 확인용 단서를 강제로 생성합니다.">
              Force Generate (개발용)
            </button>
          )}
        </div>

        <div className={`cue-card${c ? ' cue-card--on' : ''}`} aria-live="polite">
          {c ? (
            <>
              <CueView cue={c} representation={cfg.representation} />
              <div className="cue-card__meta">
                <span className="cue-chip cue-chip--cat">{CATEGORY_KO[c.category] ?? c.category}</span>
                {c.forced && <span className="cue-chip cue-chip--warn">강제 생성</span>}
                <span>
                  {c.assisted_speaker}를 위한 단서 · 남은 표시 {left.toFixed(0)} s
                </span>
                <div className="cue-timer">
                  <div className="cue-timer__bar" style={{ width: `${Math.round((left / displayS) * 100)}%` }} />
                </div>
              </div>
            </>
          ) : (
            <p className="empty">
              {disabled ? '단서 엔진을 사용할 수 없어요.' : !cfg.enabled ? '단서 엔진이 꺼져 있어요.' : '지금은 표시할 단서가 없어요. 단서가 필요 없다고 판단하는 것도 정상 동작이에요.'}
            </p>
          )}
        </div>
        {c && (
          <div className="cue-evidence">
            <span className="hint">근거 발화</span>
            {c.evidence_utterance_ids.map((id) => (
              <div key={id} className="cue-evidence__row">
                <span className="cue-chip">{id}</span> {text(id)}
              </div>
            ))}
          </div>
        )}
        {note && <p className="hint">{note}</p>}
      </section>

      <section className="lab-panel cue-side" aria-label="단서 판단과 대화 상태">
        <h2>단서 판단 · 대화 상태</h2>
        {last ? (
          <div className="cue-last">
            <span className={`cue-badge cue-badge--${last.decision}`}>{DECISION_KO[last.decision]}</span>
            <span className="cue-last__reason">{last.stage === 'llm' ? last.reason : (REASON_KO[last.reason] ?? last.reason)}</span>
          </div>
        ) : (
          <p className="hint">아직 판단 기록이 없어요. 확정 발화가 들어오면 판단해요(최소 {model.timing?.min_utterances ?? 3}개 발화).</p>
        )}
        <dl className="lab-metrics">
          <div className="lab-metric">
            <dt>현재 주제</dt>
            <dd>{st?.current_topic?.label ?? '—'}</dd>
          </div>
          <div className="lab-metric">
            <dt>관심사 (근거)</dt>
            <dd>
              {st?.interests.length
                ? st.interests.map((i) => (
                    <span key={`${i.speaker}-${i.label}`} className={`cue-chip cue-chip--spk-${i.speaker ?? 'none'}`} title={i.evidence.map(text).join('\n')}>
                      {i.speaker}: {i.label}
                    </span>
                  ))
                : '—'}
            </dd>
          </div>
          <div className="lab-metric">
            <dt>개념</dt>
            <dd>{st?.concepts.length ? st.concepts.map((x) => x.label).join(', ') : '—'}</dd>
          </div>
          <div className="lab-metric">
            <dt>이전 주제</dt>
            <dd>{st?.previous_topics.length ? st.previous_topics.map((x) => x.label).join(' → ') : '—'}</dd>
          </div>
          <div className="lab-metric">
            <dt>질문 (관찰)</dt>
            <dd>{st?.questions.length ? st.questions.map((q) => `${q.speaker}:${q.id}`).join(' ') : '—'}</dd>
          </div>
          <div className="lab-metric">
            <dt>판단 지연 (LLM, 중앙값)</dt>
            <dd>{ms(median(llm.map((d) => d.decision_ms)))}</dd>
          </div>
          <div className="lab-metric">
            <dt>단서 생성 (중앙값)</dt>
            <dd>{ms(median(llm.map((d) => d.generation_ms)))}</dd>
          </div>
          <div className="lab-metric" title="서버: 확정 발화가 엔진에 들어온 시각 → 단서 전송">
            <dt>발화 → 단서 표시 (서버, 중앙값)</dt>
            <dd>{ms(median(llm.map((d) => d.event_to_display_ms)))}</dd>
          </div>
          {clientDisplayMs !== undefined && (
            <div className="lab-metric" title="이 브라우저 시계: 확정 전사 수신 → 단서 수신 (네트워크 포함)">
              <dt>확정 전사 → 단서 (브라우저, 최근)</dt>
              <dd>{ms(clientDisplayMs)}</dd>
            </div>
          )}
          <div className="lab-metric">
            <dt>입력 맥락 / 토큰 (최근)</dt>
            <dd>
              {llm.length ? `${llm[llm.length - 1].context_utterances ?? '—'}발화 · 입력 ${llm[llm.length - 1].prompt_tokens ?? '—'} · 출력 ${llm[llm.length - 1].output_tokens ?? '—'}` : '—'}
            </dd>
          </div>
          <div className="lab-metric">
            <dt>판단 / 표시 / 억제 / 폐기(stale) / 오류</dt>
            <dd>
              {[model.metrics.evaluations, model.metrics.displayed, model.metrics.suppressed, model.metrics.stale_discarded, model.metrics.errors]
                .map((x) => (x === undefined ? '—' : String(x)))
                .join(' / ')}
            </dd>
          </div>
        </dl>
        <h3 className="cue-subhead">판단 기록</h3>
        <ol className="cue-log">
          {[...model.decisions].reverse().slice(0, 40).map((d) => (
            <DecisionLine key={d.id} d={d} text={text} />
          ))}
        </ol>
        {model.cues.length > 0 && (
          <>
            <h3 className="cue-subhead">단서 기록</h3>
            <ol className="cue-log">
              {[...model.cues].reverse().slice(0, 20).map((x) => (
                <li key={x.id} className="cue-log__row">
                  <span className="cue-chip cue-chip--cat">{CATEGORY_KO[x.category] ?? x.category}</span> <b>{x.keyword}</b>
                  <span className="cue-log__meta">
                    {' '}
                    · {x.state}
                    {x.display_s != null ? ` · ${x.display_s} s 표시` : ''}
                    {x.representation ? ` · ${x.representation}` : ''}
                  </span>
                </li>
              ))}
            </ol>
          </>
        )}
      </section>
    </>
  )
}
