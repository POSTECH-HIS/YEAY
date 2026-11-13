// Screen 3 — Scenario Comparison / Replay (demo + evaluation). Every card here comes from the real pipeline; the
// scenario's "expected" notes are the designers' predictions and are labelled as such.

import { useState } from 'react'
import type { ModelSummary, ReplayLaneStep, ReplayRun, ReplaySuggestion } from '../api/client'
import { useReplay } from '../hooks/useReplay'
import { CATEGORY_LABEL, ENGAGEMENT_LABEL, PERSONALIZATION_LABEL, TRANSITION_LABEL } from '../usermodel/view'
import { CONNECTION_LABEL, EXCLUDED_LABEL, FLOW_LABEL, changedRows, exportRun, summarizeLane, triggerLabel } from '../yeay/view'
import type { Category, Engagement, Personalization } from '../api/client'

function ModelCard({ m, title }: { m: ModelSummary; title: string }) {
  return (
    <div className="rp-model">
      <div className="rp-model__head">
        <strong>{title}</strong> <span>{m.label}</span>
        {m.synthetic && <span className="badge badge--muted" title="실제 사람의 YouTube 기록이 아닌, 시연용으로 만든 합성 데이터">샘플 데이터</span>}
      </div>
      {m.description && <p className="rp-muted">{m.description}</p>}
      <ul className="rp-chips">
        {m.interests.map((i) => (
          <li key={i.name} className="rp-chip" title={`${i.categories.map((c) => CATEGORY_LABEL[c as Category] ?? c).join(', ')} · 근거 ${i.evidence_count}개 · 관련: ${i.related_topics.join(', ')}`}>
            <b>{i.name}</b> <span>{ENGAGEMENT_LABEL[i.engagement as Engagement] ?? i.engagement}</span> <span className="rp-num">{i.confidence.toFixed(2)}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

function SuggestionItem({ s }: { s: ReplaySuggestion }) {
  const [open, setOpen] = useState(false)
  return (
    <li className={`rp-sugg rp-sugg--${s.source}`}>
      <button type="button" className="rp-sugg__btn" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
        <span className="rp-sugg__topic">{s.topic}</span>
        <span className={`source source--${s.source}`}>{s.source === 'youtube' ? '내 관심사' : '대화'}</span>
      </button>
      {open && <p className="rp-sugg__why">{s.explanation ?? '설명 없음'}</p>}
    </li>
  )
}

function LaneRow({ lane, n, text, speaker }: { lane: ReplayLaneStep; n: number; text: string; speaker: string }) {
  const [debug, setDebug] = useState(false)
  return (
    <div className={`rp-row ${lane.status === 'error' ? 'is-error' : ''}`}>
      <div className="rp-row__head">
        <span className="rp-turn">T{n + 1}</span>
        <span className="rp-said" title={text}>{speaker}: {text}</span>
      </div>
      <div className="rp-row__meta">
        <span>{triggerLabel(lane.trigger)}</span>
        {lane.latency_ms != null && <span className="rp-num">{(lane.latency_ms / 1000).toFixed(1)} s</span>}
        {lane.current_topic && <span>주제: <b>{lane.current_topic}</b>{lane.transition && TRANSITION_LABEL[lane.transition] ? ` (${TRANSITION_LABEL[lane.transition]})` : ''}</span>}
        <span className={`rp-flow rp-flow--${lane.flow.state}`}>{FLOW_LABEL[lane.flow.state]}</span>
      </div>
      {lane.personalization && lane.personalization !== 'not_applicable' && (
        <div className="rp-muted">{PERSONALIZATION_LABEL[lane.personalization as Personalization] ?? lane.personalization}</div>
      )}
      {lane.links.length > 0 && (
        <ul className="rp-links" aria-label="연결된 관심사">
          {lane.links.map((l) => (
            <li key={l.name} className={l.eligible ? 'is-used' : 'is-excluded'} title={`매칭: ${l.matched_terms.join(', ')} (T${l.matched_turns.join(', T')})${l.bridge ? ` · 다리: ${l.bridge}` : ''}`}>
              {l.name} · {CONNECTION_LABEL[l.connection_type] ?? l.connection_type}
              {!l.eligible && l.excluded_reason ? ` · 제외(${EXCLUDED_LABEL[l.excluded_reason] ?? l.excluded_reason})` : ''}
            </li>
          ))}
        </ul>
      )}
      {lane.status === 'error' && <div className="rp-error">모델 오류: {lane.error_type} (이전 추천 유지)</div>}
      {lane.suggestions.length > 0 ? (
        <ul className="rp-suggs">{lane.suggestions.map((s) => <SuggestionItem key={s.id ?? s.topic} s={s} />)}</ul>
      ) : (
        lane.ran && <div className="rp-muted">추천 없음 (모델이 지금은 필요 없다고 판단했거나 모두 걸러짐)</div>
      )}
      {lane.candidates && lane.candidates.length > 0 && (
        <div className="rp-debug">
          <button type="button" className="link" onClick={() => setDebug((v) => !v)}>후보 {lane.candidates.length}개 (디버그)</button>
          {debug && (
            <ul>
              {lane.candidates.map((c) => (
                <li key={c.topic}>{c.topic} — {c.rejected ? `제외: ${c.rejected}` : `점수 ${c.score?.toFixed(2) ?? '-'}`}</li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  )
}

export function ReplayLanes({ run }: { run: ReplayRun }) {
  return (
    <div className="rp-lanes">
      {run.lanes.map((lane) => {
        const sum = summarizeLane(run.steps, lane.id)
        const rows = changedRows(run.steps, lane.id)
        return (
          <section key={lane.id} className={`rp-lane rp-lane--${lane.condition}`} aria-label={lane.label}>
            <header className="rp-lane__head">
              <strong>{lane.label}</strong>
              <span className="rp-muted">{lane.model_label ? `${lane.model_label} · 화자 ${lane.speaker}` : '관심사 사용 안 함'}</span>
              <span className="rp-stats">
                생성 {sum.rounds}회 · 유지 {sum.held}회 · 개인화 카드 {sum.personalCards} · 중앙 지연 {sum.medianLatencyMs != null ? `${(sum.medianLatencyMs / 1000).toFixed(1)} s` : '—'}
                {sum.errors > 0 && ` · 오류 ${sum.errors}`}
              </span>
            </header>
            {rows.length === 0 && <p className="rp-muted">아직 추천 라운드가 없어요.</p>}
            {rows.slice().reverse().map(({ step, lane: l }) => (
              <LaneRow key={step.index} lane={l} n={step.index} text={step.text} speaker={step.speaker} />
            ))}
          </section>
        )
      })}
    </div>
  )
}

export function ReplayView() {
  const r = useReplay()
  const sc = r.scenario
  const run = r.run
  const played = run?.next_index ?? 0
  const download = () => {
    if (!run) return
    const url = URL.createObjectURL(new Blob([exportRun({ scenario: sc, run })], { type: 'application/json' }))
    const a = Object.assign(document.createElement('a'), { href: url, download: `replay-${run.scenario_id}-${run.model}.json` })
    a.click()
    URL.revokeObjectURL(url)
  }
  return (
    <main className="main main--scroll replay">
      <section className="rp-intro">
        <h2>시나리오 재생 · 조건 비교</h2>
        <p className="rp-muted">
          준비된 대화를 한 발화씩 <b>실제 추천 파이프라인</b>(같은 트리거·LLM·필터·순위)에 넣어 &quot;대화 맥락만&quot;과 &quot;대화 + YouTube&quot; 결과를 나란히 봅니다.
          미리 써 둔 정답 문장은 추천으로 표시하지 않아요.
        </p>
        {r.error && (
          <div className="alert" role="alert">
            <span>{r.error}</span>
            <button type="button" className="alert__close" onClick={r.dismissError} aria-label="닫기">×</button>
          </div>
        )}
        <div className="rp-library" role="list">
          {r.library.map((m) => (
            <button key={m.id} type="button" role="listitem" className={`rp-scn ${sc?.id === m.id ? 'is-active' : ''}`} onClick={() => void r.select(m.id)}>
              <span className="rp-scn__letter">{m.letter}</span>
              <span className="rp-scn__title">{m.title}</span>
            </button>
          ))}
        </div>
      </section>

      {sc && (
        <section className="rp-scenario">
          <h3>{sc.letter}. {sc.title}</h3>
          <p>{sc.situation}</p>
          <p className="rp-muted">목적: {sc.goal}</p>
          <ul className="rp-roles">
            {Object.entries(sc.roles).map(([k, v]) => <li key={k}><b>{k}</b> {v}</li>)}
          </ul>
          <div className="rp-models">
            <ModelCard m={sc.owner_model} title="A의 사용자 모델" />
            {sc.partner_model && <ModelCard m={sc.partner_model} title="B의 사용자 모델 (기기 B)" />}
          </div>
          <details className="rp-expected">
            <summary>설계 시 기대한 동작 (사전 작성 · 모델 출력 아님)</summary>
            <ul>{sc.expected.map((e) => <li key={e}>{e}</li>)}</ul>
          </details>

          <div className="rp-controls">
            <label>
              사용자 모델{' '}
              <select value={r.model} onChange={(e) => r.setModel(e.target.value as 'sample' | 'profile')} disabled={!!run && run.next_index > 0}>
                <option value="sample">샘플 (합성)</option>
                <option value="profile" disabled={!r.profileAvailable}>내 YouTube 모델{r.profileAvailable ? '' : ' (토큰 필요)'}</option>
              </select>
            </label>
            <button type="button" className="btn btn--primary" onClick={() => void r.step()} disabled={r.busy || r.playing || !!run?.finished}>다음 발화</button>
            {r.playing ? (
              <button type="button" className="btn" onClick={r.stop}>멈춤</button>
            ) : (
              <button type="button" className="btn" onClick={() => void r.playAll()} disabled={r.busy || !!run?.finished}>끝까지 재생</button>
            )}
            <button type="button" className="btn btn--ghost" onClick={() => void r.start()} disabled={r.busy || r.playing}>처음부터</button>
            {run?.finished && <button type="button" className="btn btn--ghost" onClick={download}>JSON 내보내기</button>}
            {r.busy && <span className="spinner" role="status">모델 실행 중… (조건마다 한 번씩)</span>}
          </div>

          <ol className="rp-script" aria-label="대화 스크립트">
            {sc.turns.map((t, n) => (
              <li key={n} className={`${n < played ? 'is-played' : ''} ${n === played - 1 ? 'is-current' : ''}`}>
                <span className={`spk spk--${t.speaker}`}>{t.speaker}</span> {t.text}
              </li>
            ))}
          </ol>
        </section>
      )}

      {run && run.steps.length > 0 && <ReplayLanes run={run} />}

      {run?.checks && (
        <section className="rp-checks">
          <h3>자동 점검 (기계적으로 확인 가능한 항목만)</h3>
          <ul>{run.checks.map((c) => <li key={c.check} className={c.passed ? 'is-pass' : 'is-fail'}>{c.passed ? '통과' : '실패'} · <code>{c.check}</code></li>)}</ul>
          <p className="rp-muted">유용성·자연스러움은 사람이 읽고 판단해야 합니다 (평가 기준: docs/YEAY_DESIGN.md §9).</p>
        </section>
      )}
    </main>
  )
}
