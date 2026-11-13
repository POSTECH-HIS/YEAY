// Operator / demo view (#operator/<session>) for the laptop screen: creates the shared session, binds A/B to their data
// source, drives the scripted demo turns, and explains what the system did (visualizations + evidence panel).

import { useEffect, useState } from 'react'
import { api, errorMessage, type Health, type SharedOptions, type Speaker, type SuggestionEvidence } from '../../api/client'
import { useSharedSession } from '../../hooks/useSharedSession'
import { DEMO_PERSONAS, DEMO_SCRIPT } from '../../term/demoScript'
import { cardView, demoSteps, enrollmentDone, oauthResultMessage, SOURCE_LABEL, speakerLabel, termHash } from '../../term/model'
import { DualReveal, InterestUniverse, TopicRadar } from './Visuals'
import { YouTubeConnect } from './YouTubeConnect'

function SourcePicker({ speaker, options, value, onPick, disabled }: {
  speaker: Speaker; options: SharedOptions | null; value: string; disabled: boolean; onPick: (kind: 'none' | 'imported' | 'demo', ref: string | null) => void
}) {
  return (
    <select aria-label={`${speaker}의 관심사 데이터`} value={value} disabled={disabled} onChange={(e) => {
      const [kind, ref] = e.target.value.split('|')
      onPick(kind as 'none' | 'imported' | 'demo', ref || null)
    }}>
      <option value="none|">데이터 없음 (대화만)</option>
      <optgroup label="DEMO · 합성 데이터">
        {options?.demo.map((d) => <option key={d.key} value={`demo|${d.key}`}>{d.label}</option>)}
      </optgroup>
      <optgroup label={`IMPORTED · 가져온 YouTube 기록${options?.imported_disabled_reason ? ' (꺼짐)' : ''}`}>
        {options?.profiles.map((p) => <option key={p.id} value={`imported|${p.id}`} disabled={!p.has_model}>{p.name} ({p.interest_count}개 관심사){p.has_model ? '' : ' — 모델 없음'}</option>)}
      </optgroup>
      <option disabled value="live|">LIVE — 사용 불가 (OAuth 미구현)</option>
      <option disabled value="cached|">CACHED — 사용 불가 (LIVE 없음)</option>
    </select>
  )
}

function VoicePanel({ s, sh }: { s: ReturnType<typeof useSharedSession>['session']; sh: ReturnType<typeof useSharedSession> }) {
  const v = s?.voice
  if (!v?.attached) return <p className="op-small">휴대폰에서 “대화 시작”을 누르면 음성이 연결돼요.</p>
  const done = enrollmentDone(v)
  const mapping = Object.entries(v.enrollment.mapping).map(([voice, p]) => `화자 ${voice} → ${p}`).join(', ')
  return (
    <div className="op-voice">
      <span className={`ph-badge ${v.diarization ? '' : 'ph-badge--demo'}`}>{v.diarization ? '자동 화자 구분 켜짐' : '자동 화자 구분 꺼짐'}</span>
      <span className="op-small">목소리 등록: {mapping || '없음 (화자 1·2로만 표시)'}</span>
      {v.diarization && (['A', 'B'] as Speaker[]).map((p) => (
        <button key={p} type="button" className="btn btn--ghost btn--small" disabled={sh.busy || !!v.enrollment.enrolling} onClick={() => void sh.enroll(p)}>
          {done.includes(p) ? `${p} 다시 등록` : `${p} 등록`}
        </button>
      ))}
      {v.enrollment.message && <span className={v.enrollment.status === 'failed' ? 'op-warn' : 'op-small'}>{v.enrollment.message}</span>}
    </div>
  )
}

function EvidencePanel({ sessionId, s, selected }: { sessionId: string; s: ReturnType<typeof useSharedSession>['session']; selected: string | null }) {
  const sug = s?.suggestions.find((x) => x.id === selected) ?? null
  const [ev, setEv] = useState<{ id: string; data: SuggestionEvidence } | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const it = sug?.provenance?.verified.interest
  useEffect(() => {
    if (!sug?.id || !it) return
    let alive = true
    api.sharedEvidence(sessionId, sug.id, 'operator').then((d) => alive && setEv({ id: sug.id!, data: d }), (e) => alive && setErr(errorMessage(e)))
    return () => { alive = false }
  }, [sessionId, sug?.id, it])
  if (!sug) return <section className="op-panel"><h3>추천 근거</h3><p className="viz-empty">카드를 고르면 근거가 보여요.</p></section>
  const p = sug.provenance
  const records = ev?.id === sug.id ? ev.data : null
  return (
    <section className="op-panel">
      <h3>추천 근거 · {sug.topic}</h3>
      <div className="op-prov">
        <div>
          <h4>모델이 만든 것 (LLM)</h4>
          <ul>
            <li>주제 문구: <b>{p?.model_generated.topic ?? sug.topic}</b> · 유형 {p?.model_generated.type ?? sug.type}</li>
            <li>인용한 발화: {p?.model_generated.cited_turns.join(', ') || '없음'}</li>
            <li>인용한 관심사: {p?.model_generated.cited_interest ?? '없음'}</li>
          </ul>
          {!!p?.unverified_claims.length && <p className="op-warn">확인되지 않은 인용: {p.unverified_claims.join(', ')}</p>}
        </div>
        <div>
          <h4>데이터로 확인된 것</h4>
          <ul>
            {(p?.verified.conversation ?? []).map((t) => <li key={t.n}>발화 {t.n} · {t.speaker}: “{t.text}”</li>)}
            {it ? (
              <li>
                {it.participant}의 관심사 <b>{it.name}</b> [{SOURCE_LABEL[it.data_source ?? 'none']}] · 신뢰도 {it.confidence.toFixed(2)} · 근거 {it.evidence_count}개
                · 연결: {it.connection.type}{it.connection.bridge ? ` (${it.connection.bridge})` : ''} · 일치 단어 {it.connection.matched_terms.join(', ') || '—'}
                (발화 {it.connection.matched_turns.join(', ')}, 말한 사람 {it.connection.mentioned_by.join(', ')})
              </li>
            ) : <li>관심사 없이 대화만으로 만든 추천</li>}
            {it?.partner_link && <li>상대와의 연결: {it.partner_link.kind === 'same' ? '같은 관심사' : it.partner_link.bridge} ({it.partner_link.partner_interest})</li>}
            <li className="op-small">생성 시각 {p ? new Date(p.generated_at).toLocaleTimeString() : '—'}</li>
          </ul>
        </div>
      </div>
      {it && (
        <div className="op-records">
          <h4>Source Video → Interest</h4>
          {err && <p className="op-warn">{err}</p>}
          {records ? (
            <>
              <p className="op-small">{records.note} · 전체 {records.evidence_total ?? 0}개 중 {records.records.length}개</p>
              <ul>{records.records.map((r, i) => <li key={i}><span className="ph-badge">{r.source_type}</span> {r.title}{r.channel ? ` · ${r.channel}` : ''}{r.timestamp ? ` · ${r.timestamp.slice(0, 10)}` : ''}</li>)}</ul>
            </>
          ) : !err && <p className="op-small">불러오는 중…</p>}
        </div>
      )}
    </section>
  )
}

export function OperatorView({ sessionId, health, onRoute }: { sessionId: string | null; health: Health | null; onRoute: (hash: string) => void }) {
  const sh = useSharedSession(sessionId, 'operator')
  const s = sh.session
  const [options, setOptions] = useState<SharedOptions | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)
  const [createError, setCreateError] = useState<string | null>(null)
  const [oauthNote, setOauthNote] = useState<string | null>(() => oauthResultMessage(window.location.hash))
  useEffect(() => { api.sharedOptions().then(setOptions, () => setOptions(null)) }, [sessionId])

  const [ending, setEnding] = useState(false)
  // Ends the session for every device (memory only on the server): phones see "ended" and return to the code screen.
  const end = async () => {
    if (!sessionId || !window.confirm('이 세션을 종료할까요? 대화와 추천이 모든 기기에서 사라져요.')) return
    setEnding(true)
    try {
      await api.sharedEnd(sessionId)
    } catch {
      /* already gone (expired): nothing left to end */
    } finally {
      setEnding(false)
      onRoute('#operator')
    }
  }

  const create = async () => {
    setCreating(true)
    try {
      onRoute(termHash({ view: 'operator', sessionId: (await api.sharedCreate()).session_id, speaker: null }))
    } catch (err) {
      setCreateError(errorMessage(err))
    } finally {
      setCreating(false)
    }
  }

  if (!sessionId) {
    return (
      <main className="op op--start">
        <h1>대화 세션 만들기</h1>
        <p>노트북은 진행·설명 화면, 휴대폰은 참가자 화면입니다. 세션을 만들면 6자리 참여 코드가 생겨요.</p>
        <button type="button" className="ph-primary" disabled={creating} onClick={() => void create()}>새 세션</button>
        {createError && <p className="ph-error">{createError}</p>}
      </main>
    )
  }

  const nextIndex = s?.turns.length ?? 0
  const scriptDone = nextIndex >= DEMO_SCRIPT.length
  const sendNext = () => { const t = DEMO_SCRIPT[nextIndex]; if (t) void sh.addTurn(t.speaker, t.text, 'text') }
  const bindDemoPair = async () => { await sh.bind('A', 'demo', DEMO_PERSONAS.A); await sh.bind('B', 'demo', DEMO_PERSONAS.B) }
  const personal = s?.condition !== 'context_only'
  const generating = sh.busy

  return (
    <main className="op">
      <section className="op-head">
        <div className="op-code"><span>참여 코드</span><strong>{s?.join_code ?? '—'}</strong></div>
        <p className="op-small">휴대폰: <code>http://localhost:8000/#phone</code> → 코드 입력 · 연결 {sh.connection === 'live' ? '실시간' : sh.connection}</p>
        <div className="op-head__actions">
          <label><input type="checkbox" checked={personal} disabled={sh.busy} onChange={(e) => void sh.setPersonalization(e.target.checked)} /> 관심사 사용</label>
          <button type="button" className="btn btn--ghost btn--small" disabled={sh.busy || !s?.turns.length} onClick={() => void sh.refresh()}>지금 추천</button>
          <button type="button" className="btn btn--ghost btn--small" disabled={sh.busy} onClick={() => void sh.reset()}>대화 초기화</button>
          <button type="button" className="btn btn--ghost btn--small" disabled={ending} onClick={() => void end()}
            title="모든 기기에서 이 세션을 끝내요(휴대폰은 참여 코드 화면으로 돌아감)">세션 종료</button>
        </div>
      </section>
      {oauthNote && <div className="alert" role="status"><span>{oauthNote} 끝나면 위 목록에서 그 프로필(LIVE)을 고르세요.</span><button type="button" className="alert__close" onClick={() => setOauthNote(null)}>×</button></div>}
      {sh.error && <div className="alert" role="alert"><span>{sh.error}</span><button type="button" className="alert__close" onClick={sh.dismissError}>×</button></div>}

      <section className="op-participants">
        {(['A', 'B'] as Speaker[]).map((sp) => {
          const p = s?.participants?.[sp]
          return (
            <div key={sp} className="op-part">
              <h3>참가자 {sp} <span className={`ph-badge ${p?.kind === 'demo' ? 'ph-badge--demo' : ''}`}>{p ? SOURCE_LABEL[p.kind] : '—'}</span></h3>
              <SourcePicker speaker={sp} options={options} value={p ? `${p.kind}|${p.ref ?? ''}` : 'none|'} disabled={sh.busy} onPick={(k, r) => void sh.bind(sp, k, r)} />
              <p className="op-small">{p?.label ?? '데이터 없음'} · 관심사 {p?.interest_count ?? 0}개 — {p?.note}</p>
              {sessionId && p?.kind !== 'demo' && (
                <YouTubeConnect compact slotId={p && p.kind !== 'none' ? p.ref : null} slotName={`참가자 ${sp}`} returnTo={`#operator/${sessionId}`} />
              )}
            </div>
          )
        })}
        {options?.imported_disabled_reason && <p className="op-small op-warn">{options.imported_disabled_reason}</p>}
      </section>

      <section className="op-demo">
        <button type="button" className="btn btn--small" disabled={sh.busy} onClick={() => void bindDemoPair()}>DEMO 페르소나 연결 (A·B)</button>
        <button type="button" className="btn btn--small" disabled={sh.busy || scriptDone} onClick={sendNext}>
          DEMO 대본 다음 발화 ({Math.min(nextIndex + 1, DEMO_SCRIPT.length)}/{DEMO_SCRIPT.length})
        </button>
        {!scriptDone && <span className="op-small">대본 {DEMO_SCRIPT[nextIndex].speaker}: “{DEMO_SCRIPT[nextIndex].text}”</span>}
        {generating && <span className="op-small">처리 중…</span>}
      </section>

      <ol className="op-steps">
        {demoSteps(s).map((st) => <li key={st.key} className={st.done ? 'is-done' : ''}><b>{st.label}</b> <span>{st.detail}</span></li>)}
      </ol>

      <div className="op-grid">
        <InterestUniverse s={s} />
        <TopicRadar s={s} />
        <DualReveal s={s} selected={selected} onSelect={setSelected} />
        <section className="op-panel">
          <h3>현재 추천</h3>
          <ul className="op-cards">
            {(s?.suggestions ?? []).map((x) => {
              const c = cardView(x, 'operator')
              return (
                <li key={c.id ?? c.topic}>
                  <button type="button" className={selected === c.id ? 'is-selected' : ''} onClick={() => c.id && setSelected(c.id)}>
                    <b>{c.topic}</b> <span className="ph-badge">{c.ownerLabel}</span>{c.sourceKind === 'demo' && <span className="ph-badge ph-badge--demo">DEMO</span>}
                    <span className="op-small">{c.explanation}</span>
                  </button>
                </li>
              )
            })}
          </ul>
          {!s?.suggestions.length && <p className="viz-empty">{s?.recommendation?.message ?? '아직 추천이 없어요.'}</p>}
          {s?.recommendation?.generated_at && <p className="op-small">마지막 추천 {new Date(s.recommendation.generated_at).toLocaleTimeString()} · 발화 {s.recommendation.based_on_turn_count}개 기준{s.recommendation.latency_ms ? ` · ${(s.recommendation.latency_ms / 1000).toFixed(1)}s` : ''}</p>}
        </section>
        <EvidencePanel sessionId={sessionId} s={s} selected={selected} />
        <section className="op-panel">
          <h3>대화 전사 <span className="op-small">자동 전사 · 자동 화자 구분</span></h3>
          <VoicePanel s={s} sh={sh} />
          <ol className="op-transcript">
            {(s?.turns ?? []).map((t, i) => {
              const l = speakerLabel(t)
              return (
                <li key={t.utterance_id ?? i}>
                  <span className={`ph-spk ph-spk--${l.tone}`}>{l.text}</span> {t.text} <span className="op-small">{t.source === 'asr' ? `음성 · ${l.detail}` : '대본 입력'}</span>
                </li>
              )
            })}
          </ol>
          {health && !health.voice && <p className="op-small">서버 음성 인식 꺼짐</p>}
        </section>
      </div>
    </main>
  )
}
