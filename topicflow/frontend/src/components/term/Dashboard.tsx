// MacBook dashboard (#operator…): runs the system. Not a bigger phone screen. Tabs in working order (profiles are
// built before a talk); #operator still opens 진행.
//   프로필     interest profiles: YouTube connection, import, validation, editing
//   진행       overview (session, participants + their data and validation, voice, recommendation engine) and the
//              live conversation (automatic transcript, topic flow, current suggestions)
//   기록       every stored session: transcript, recommendations
//   기기       every phone that joined a session by QR code: state, session, revoke (QR itself: "휴대폰 연결" on 진행)
// It follows the server's active session: a reload never changes the session; only "새 세션" does.

import { useCallback, useEffect, useRef, useState } from 'react'
import { accessToken, api, errorMessage, logout, type DeviceInfo, type Health, type SharedOptions, type LlmStatus, type SharedSession, type Speaker, type StudySummary } from '../../api/client'
import { useActiveSession } from '../../hooks/useActiveSession'
import { useSharedSession } from '../../hooks/useSharedSession'
import { cardView, enrollmentDone, progressSteps, LIVE_STATUS_LABEL, oauthResultMessage, speakerLabel, termHash, type TermRoute } from '../../term/model'
import { UserModelView } from '../profile/UserModelView'
import { useConfirm } from '../../hooks/useConfirm'
import type { ConfirmSpec } from '../ConfirmDialog'
import { ConnectedPhones, MobileConnectModal } from './MobileConnect'
import { SessionDetail, SessionList } from './SessionHistory'
import { TopicRadar } from './Visuals'
import { B, Tx } from '../Tx'
import { Why } from './Why'
import { bi, koOf, parts, plain, serverText } from '../../i18n'
import { YouTubeConnect } from '../profile/YouTubeConnect'

type Shared = ReturnType<typeof useSharedSession>
type Ask = (spec: ConfirmSpec) => Promise<boolean>

function SourcePicker({ speaker, options, value, onPick, disabled }: {
  speaker: Speaker; options: SharedOptions | null; value: string; disabled: boolean; onPick: (kind: 'none' | 'imported', ref: string | null) => void
}) {
  return (
    <select aria-label={plain(bi(`${speaker}의 관심사 데이터`, `${speaker}'s interest data`))} value={value.replace(/^(live|cached)\|/, 'imported|')} disabled={disabled} onChange={(e) => {
      const [kind, ref] = e.target.value.split('|')
      onPick(kind as 'none' | 'imported', ref || null)
    }}>
      <option value="none|">{plain(bi('데이터 없음 (대화만)', 'No data (talk only)'))}</option>
      <optgroup label={plain(bi('프로필', 'Profile'))}>
        {options?.profiles.map((p) => (
          <option key={p.id} value={`imported|${p.id}`} disabled={!p.has_model}>
            {p.name}{p.has_model ? ` · ${plain(bi(`관심사 ${p.interest_count}`, `${p.interest_count} interests`))}` : ` — ${plain(bi('아직 분석 안 됨', 'not analysed yet'))}`}
          </option>
        ))}
      </optgroup>
    </select>
  )
}

function SessionBar({ s, sh, onPhone, onNew, onEnd, creating }: {
  s: SharedSession; sh: Shared; onPhone: () => void; onNew: () => void; onEnd: () => void; creating: boolean
}) {
  return (
    <section className="sbar" aria-label={plain(bi('세션', 'Session'))}>
      <div className="sbar__state">
        <span className={`sdot sdot--${s.live_status}`} aria-hidden />
        <b><Tx>{LIVE_STATUS_LABEL[s.live_status]}</Tx></b>
        <span className="sbar__meta">
          <Tx inline>{bi(
            `${new Date(s.created_at).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })} 시작 · 발화 ${s.turns.length}`
              + (sh.connection !== 'live' ? ` · 화면 연결 ${sh.connection === 'reconnecting' ? '다시 연결 중' : sh.connection}` : ''),
            `started · ${s.turns.length} turns`
              + (sh.connection !== 'live' ? ` · screen link ${sh.connection === 'reconnecting' ? 'reconnecting' : sh.connection}` : ''),
          )}</Tx>
        </span>
      </div>
      <div className="sbar__actions">
        <button type="button" className="btn btn--primary" disabled={s.status !== 'active'} onClick={onPhone}><B ko="휴대폰 연결" en="Connect phone" /></button>
        <button type="button" className="btn" disabled={creating} onClick={onNew}><B ko="새 세션" en="New session" /></button>
        <button type="button" className="btn btn--ghost" onClick={onEnd}><B ko="세션 끝내기" en="End session" /></button>
      </div>
    </section>
  )
}

function Participants({ s, sh, options }: { s: SharedSession; sh: Shared; options: SharedOptions | null }) {
  return (
    <section className="side-sect" aria-labelledby="pt-title">
      <h3 id="pt-title"><B ko="참가자" en="Participants" /></h3>
      {(['A', 'B'] as Speaker[]).map((sp) => {
        const p = s.participants?.[sp]
        const prof = options?.profiles.find((x) => x.id === p?.ref)
        const bound = p && p.kind !== 'none'
        return (
          <div key={sp} className="pt">
            <div className="pt__head">
              <span className={`ph-spk ph-spk--${sp}`}>{sp}</span>
              <SourcePicker speaker={sp} options={options} value={p ? `${p.kind}|${p.ref ?? ''}` : 'none|'} disabled={sh.busy} onPick={(k, r) => void sh.bind(sp, k, r)} />
            </div>
            <p className="pt__meta">
              {bound
                ? <Tx>{bi(
                  `관심사 ${p.interest_count ?? 0}${prof ? ` · 확인 ${prof.validated_count}/${prof.interest_count} · v${prof.revision ?? '—'}` : ''}`,
                  `${p.interest_count ?? 0} interests${prof ? ` · ${prof.validated_count}/${prof.interest_count} checked · v${prof.revision ?? '—'}` : ''}`,
                )}</Tx>
                : <B ko="관심사 없이 대화만으로 추천해요" en="Suggests from the talk alone, no interests" />}
            </p>
            {prof?.building && <p className="pt__note"><B ko="이 프로필을 분석하는 중이에요. 녹음이 시작되면 분석은 잠시 멈춰요." en="Analysing this profile. It pauses while recording." /></p>}
            {prof?.legacy && <p className="pt__note"><B ko="예전 방식으로 만든 프로필이에요. 프로필 탭에서 Takeout을 올리면 새로 분석해요." en="Built the old way. Upload a Takeout in Profile to re-analyse." /></p>}
            {bound && <YouTubeConnect compact slotId={p.ref} slotName={plain(bi(`참가자 ${sp}`, `Participant ${sp}`))} returnTo="#operator" />}
          </div>
        )
      })}
    </section>
  )
}

function SystemStatus({ s, sh, health, phones }: { s: SharedSession; sh: Shared; health: Health | null; phones: number }) {
  const v = s.voice
  const done = enrollmentDone(v)
  const rec = s.recommendation
  const personal = s.condition !== 'context_only'
  const voice = !health ? ['off', bi('서버 확인 중', 'Checking server')] : !health.voice ? ['bad', bi('서버 음성 인식이 꺼져 있어요', 'Server speech recognition is off')] : !v?.attached
    ? ['off', phones ? bi('휴대폰에서 ‘대화 시작’을 누르면 연결돼요', 'Connects when the phone taps ‘Start talking’') : bi('휴대폰을 먼저 연결하세요', 'Connect a phone first')]
    : s.live_status === 'recording'
      ? ['ok', bi(`듣는 중 · 화자 구분 ${v.diarization ? '켜짐' : '꺼짐'}`, `Listening · speaker detection ${v.diarization ? 'on' : 'off'}`)]
      : ['off', bi('마이크 꺼짐 (휴대폰에서 다시 시작)', 'Mic off (restart on the phone)')]
  const model = !health ? ['off', bi('확인 중', 'Checking')] : health.llm === 'ok' ? ['ok', bi(`연결됨 · ${health.model}`, `Connected · ${health.model}`)] : ['bad', bi('연결 안 됨 — 추천을 만들 수 없어요', 'Not connected — no suggestions possible')]
  return (
    <section className="side-sect" aria-labelledby="sys-title">
      <h3 id="sys-title"><B ko="상태" en="Status" /></h3>
      <dl className="kv">
        <dt><B ko="음성" en="Voice" /></dt><dd><span className={`sdot sdot--${voice[0]}`} aria-hidden /><Tx>{voice[1]}</Tx></dd>
        {v?.attached && <><dt><B ko="목소리 등록" en="Voice enrolment" /></dt><dd>{done.length ? done.join(', ') : <Tx>{bi('없음 (화자 1·2로 표시)', 'None (shown as Voice 1·2)')}</Tx>}{v.enrollment.message ? <> · <Tx>{serverText(v.enrollment.message)}</Tx></> : ''}</dd></>}
        <dt><B ko="로컬 모델" en="Local model" /></dt><dd><span className={`sdot sdot--${model[0]}`} aria-hidden /><Tx>{model[1]}</Tx></dd>
        <dt><B ko="마지막 추천" en="Last suggestion" /></dt>
        <dd>{s.generating ? <Tx>{bi('고르는 중…', 'Picking…')}</Tx> : rec?.status === 'error'
          ? <Tx>{(() => { const m = parts(rec.message ? serverText(rec.message) : bi('모델 응답 없음', 'No model response')); return bi(`실패 — ${m.ko}`, m.en ? `Failed — ${m.en}` : 'Failed') })()}</Tx>
          : rec?.generated_at
            ? <Tx>{bi(
              `${new Date(rec.generated_at).toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit' })} · 발화 ${rec.based_on_turn_count}개 기준${rec.latency_ms ? ` · ${(rec.latency_ms / 1000).toFixed(1)}초` : ''}`,
              `from ${rec.based_on_turn_count} turns${rec.latency_ms ? ` · ${(rec.latency_ms / 1000).toFixed(1)} s` : ''}`,
            )}</Tx>
            : <Tx>{bi('아직 없음', 'None yet')}</Tx>}</dd>
      </dl>
      <ModelChoice version={s.version} />
      <label className="switch">
        <input type="checkbox" checked={personal} disabled={sh.busy} onChange={(e) => void sh.setPersonalization(e.target.checked)} />
        <span><B ko="관심사로 추천하기" en="Use interests" inline /></span>
      </label>
      <button type="button" className="btn btn--small" disabled={sh.busy || !s.turns.length || health?.llm !== 'ok'} onClick={() => void sh.refresh()}><B ko="지금 추천 받기" en="Suggest now" /></button>
    </section>
  )
}

const FALLBACK_LABEL: Record<string, string> = {
  budget: bi('오늘 예산을 다 써서 로컬 모델로 답했어요', 'Today’s budget is used up: answered by the local model'),
  not_configured: bi('API 키가 없어 로컬 모델로 답했어요', 'No API key: answered by the local model'),
  llm_unavailable: bi('Claude 연결 실패 — 로컬 모델로 답했어요', 'Claude unreachable — answered by the local model'),
  llm_timeout: bi('Claude 시간 초과 — 로컬 모델로 답했어요', 'Claude timed out — answered by the local model'),
  llm_busy: bi('Claude 요청 한도 — 로컬 모델로 답했어요', 'Claude rate-limited — answered by the local model'),
  llm_invalid_output: bi('Claude 답을 쓸 수 없어 로컬 모델로 답했어요', 'Claude’s answer unusable — answered by the local model'),
}

const usd = (x: number | undefined, digits: number) => `$${(x ?? 0).toFixed(digits)}`

/** Which model writes suggestions and reasons (backend app/llm_router.py): local by default, Claude only when chosen. */
function ModelChoice({ version }: { version: number }) {
  const [st, setSt] = useState<LlmStatus | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    let live = true
    api.llmStatus().then((x) => { if (live) setSt(x) }).catch(() => undefined)
    return () => { live = false }
  }, [version])
  if (!st?.routed) return null
  const pick = async (choice: string) => {
    setBusy(true)
    setErr(null)
    try { setSt(await api.setLlm(choice)) } catch (e) { setErr(errorMessage(e)) } finally { setBusy(false) }
  }
  const current = st.choices.find((c) => c.id === st.choice)
  const spent = usd(st.spent_today_usd, 3)
  const budget = usd(st.budget_usd, 2)
  const calls = st.calls_today ?? 0
  return (
    <div className="llm-choice">
      <p className="tr__hint"><B ko="추천·근거를 쓰는 모델" en="Model for suggestions and reasons" inline /></p>
      <div className="seg" role="radiogroup" aria-label={plain(bi('추천 모델 선택', 'Suggestion model'))}>
        {st.choices.map((c) => (
          <button key={c.id} type="button" role="radio" aria-checked={c.id === st.choice} className={c.id === st.choice ? 'is-on' : ''}
            disabled={busy || !c.available}
            title={c.external ? plain(bi(`100만 토큰당 입력 ${usd(c.price_in, 2)} · 출력 ${usd(c.price_out, 2)}`, `${usd(c.price_in, 2)} in · ${usd(c.price_out, 2)} out per 1M tokens`)) : undefined}
            onClick={() => void pick(c.id)}>{c.label}</button>
        ))}
      </div>
      {current?.external && <p className="tr__hint"><B ko="이 모델을 고르면 최근 대화 발화와 쓰인 관심사·채널 이름이 Anthropic으로 전송돼요. 관심사 프로필 분석 모델은 프로필 화면에서 따로 골라요." en="With this model, recent turns and the interest / channel names used are sent to Anthropic. The profile analysis model is chosen separately on the Profile screen." /></p>}
      {st.claude_configured
        ? <p className="tr__hint"><Tx>{bi(
          `오늘 Claude 사용 ${spent} / 한도 ${budget} · ${calls}회${st.over_budget ? ' · 한도 도달: 로컬로 답해요' : ''}`,
          `Claude today ${spent} of ${budget} · ${calls} calls${st.over_budget ? ' · limit reached: local answers' : ''}`,
        )}</Tx></p>
        : <p className="tr__hint"><B ko="Claude를 쓰려면 서버 backend/.env에 TOPICFLOW_CLAUDE_API_KEY를 넣고 재시작하세요." en="To use Claude, set TOPICFLOW_CLAUDE_API_KEY in backend/.env and restart." /></p>}
      {st.last?.fallback && <p className="tr__hint"><Tx>{FALLBACK_LABEL[st.last.fallback] ?? bi('로컬 모델로 답했어요', 'Answered by the local model')}</Tx></p>}
      {err && <p className="tr__hint" role="alert"><Tx>{serverText(err)}</Tx></p>}
    </div>
  )
}

const PAIR_LABEL: Record<string, string> = {
  shared: bi('있음', 'Yes'),
  none: bi('없음 — 대화에서 공통점을 찾아요', 'None — common ground comes from the talk'),
  one_profile: bi('한 사람만 프로필 있음', 'Only one profile'),
  no_profiles: bi('프로필 없음', 'No profiles'),
}
const CONDITION_LABEL: Record<string, string> = {
  context_youtube: bi('관심사 사용', 'With interests'), context_only: bi('대화만', 'Talk only'), unknown: bi('기록 이전', 'Before recording'),
}

/** Two-person study: what the pair answered on the phone, per condition (backend chat/study.py; counts only). */
function Study({ s }: { s: SharedSession }) {
  const [study, setStudy] = useState<StudySummary | null>(null)
  const { session_id: id, version } = s
  useEffect(() => {
    let live = true
    api.sharedStudy(id).then((x) => { if (live) setStudy(x) }).catch(() => { if (live) setStudy(null) })
    return () => { live = false }
  }, [id, version])
  const pair = s.recommendation?.pair_state ?? study?.pair_state ?? null
  const rows = Object.entries(study?.by_condition ?? {})
  return (
    <section className="side-sect" aria-labelledby="study-title">
      <h3 id="study-title"><B ko="비교 실험" en="Study" /></h3>
      <dl className="kv">
        <dt><B ko="공통 관심사" en="Common ground" /></dt><dd><Tx>{pair ? PAIR_LABEL[pair] ?? pair : bi('아직 모름', 'Not known yet')}</Tx></dd>
        {rows.map(([cond, r]) => (
          <span key={cond} style={{ display: 'contents' }}>
            <dt><Tx>{CONDITION_LABEL[cond] ?? cond}</Tx></dt>
            <dd><Tx>{bi(
              `카드 ${r.cards}개 (관심사 ${r.interest_cards}) · 얘기함 ${r.talked} · 넘김 ${r.skip}${r.talked_rate !== null ? ` · ${Math.round(r.talked_rate * 100)}%` : ''}`,
              `${r.cards} cards (${r.interest_cards} from interests) · talked ${r.talked} · skipped ${r.skip}${r.talked_rate !== null ? ` · ${Math.round(r.talked_rate * 100)}%` : ''}`,
            )}</Tx></dd>
          </span>
        ))}
      </dl>
      <p className="tr__hint"><B ko="휴대폰 카드의 ‘이 얘기 했어요 / 넘길게요’ 답을 셉니다. ‘관심사로 추천하기’를 껐다 켜며 비교하세요." en="Counts the phone’s ‘We talked / Skip’ answers. Compare by switching ‘Use interests’." /></p>
    </section>
  )
}

function Live({ s }: { s: SharedSession }) {
  const bottom = useRef<HTMLLIElement | null>(null)
  const count = s.turns.length
  useEffect(() => { bottom.current?.scrollIntoView({ block: 'nearest' }) }, [count])
  const topic = s.context?.current_topic ?? s.current_topic
  return (
    <div className="live__main">
      <section className="now" aria-labelledby="now-title">
        <p id="now-title" className="now__label"><B ko="지금 대화 주제" en="Current topic" /></p>
        <p className={`now__topic ${topic ? '' : 'is-empty'}`}>{topic ?? <Tx>{bi('아직 정해지지 않았어요', 'Not decided yet')}</Tx>}</p>
        {s.context && <p className="now__meta">{s.context.topic_transition}{s.context.conversation_direction ? ` · ${s.context.conversation_direction}` : ''}</p>}
      </section>
      <section className="recs" aria-labelledby="recs-title">
        <h3 id="recs-title"><B ko="추천 주제" en="Suggested topics" /> {s.generating && <span className="chip chip--live"><B ko="고르는 중" en="Picking" inline /></span>}</h3>
        {s.suggestions.length ? (
          <ol className="recs__list">
            {s.suggestions.map((x) => {
              const c = cardView(x)
              return (
                <li key={c.id ?? c.topic} className={`rec rec--${c.owner ?? 'conv'}`}>
                  <div className="rec__top"><b>{c.topic}</b><span className="rec__owner"><Tx inline>{c.ownerLabel}</Tx></span>
                    {c.feedback && <span className="chip"><Tx inline>{c.feedback === 'talked' ? bi('얘기함', 'Talked') : bi('넘김', 'Skipped')}</Tx></span>}</div>
                  <p><Tx>{c.explanation}</Tx></p>
                  <Why why={c.why} compact />
                </li>
              )
            })}
          </ol>
        ) : <p className="empty-line"><Tx>{s.recommendation?.status === 'error'
          ? bi('이번에는 추천을 만들지 못했어요. 이유는 오른쪽 ‘상태’에 있어요.', 'No suggestions this time. See ‘Status’ on the right for why.')
          : s.recommendation?.message ? serverText(s.recommendation.message) : bi('대화가 조금 이어지면 추천이 나타나요.', 'Suggestions appear once you talk a little.')}</Tx></p>}
      </section>
      <section className="flow" aria-label={plain(bi('대화 흐름', 'Conversation flow'))}><TopicRadar s={s} /></section>
      <section className="tr" aria-labelledby="tr-title">
        <h3 id="tr-title"><B ko="전사" en="Transcript" /> <span className="tr__hint"><B ko="자동 전사 · 자동 화자 구분" en="Auto transcript · auto speakers" inline /></span></h3>
        {s.turns.length === 0 ? <p className="empty-line"><B ko="아직 발화가 없어요." en="No turns yet." /></p> : (
          <ol className="tr__list">
            {s.turns.map((t, i) => {
              const l = speakerLabel(t)
              return (
                <li key={t.utterance_id ?? i} ref={i === s.turns.length - 1 ? bottom : undefined}>
                  <span className={`ph-spk ph-spk--${l.tone}`}><Tx inline>{l.text}</Tx></span>
                  <span className="tr__text">{t.text}</span>
                  {t.source === 'asr' && l.detail ? <span className="tr__meta"><Tx inline>{l.detail}</Tx></span> : null}
                </li>
              )
            })}
          </ol>
        )}
      </section>
      <details className="diag">
        <summary><B ko="진단 정보" en="Diagnostics" inline /></summary>
        <ul>
          {progressSteps(s).map((st) => <li key={st.key}>{st.done ? '✓' : '·'} <Tx inline>{st.label}</Tx>: <Tx inline>{st.detail}</Tx></li>)}
          <li><B ko="트리거" en="Trigger" inline />: {s.recommendation?.trigger ?? '—'} · <B ko="개인화" en="Personalisation" inline />: {s.recommendation?.personalization ?? '—'}</li>
          <li><B ko="사용한 프로필 버전" en="Profile versions used" inline />: {Object.entries(s.recommendation?.model_versions ?? {}).map(([sp, v]) => `${sp} ${v.kind}${v.revision != null ? ` v${v.revision}` : ''}`).join(' · ') || '—'}</li>
          <li><B ko="세션 버전" en="Session version" inline /> {s.version} · id {s.session_id.slice(0, 8)}…</li>
        </ul>
      </details>
    </div>
  )
}

const DEVICE_STATE: Record<DeviceInfo['state'], string> = {
  active: bi('연결됨', 'Connected'), revoked: bi('해제됨', 'Revoked'), expired: bi('만료됨', 'Expired'), no_session: bi('다시 연결 필요', 'Needs reconnecting'),
}

function Devices({ currentSession, ask }: { currentSession: string | null; ask: Ask }) {
  const [list, setList] = useState<DeviceInfo[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const load = async () => {
    try {
      setList((await api.devices()).devices)
    } catch (err) {
      setError(errorMessage(err))
    }
  }
  useEffect(() => {
    void load() // eslint-disable-line react-hooks/set-state-in-effect -- fetch result
  }, [])
  return (
    <section className="dev">
      <h2 className="page-title"><B ko="휴대폰" en="Phones" /></h2>
      <p className="page-lead"><B ko="휴대폰은 진행 탭의 ‘휴대폰 연결’ QR로 한 세션에만 들어와요. 그 세션의 대화·추천·기록만 볼 수 있고 나머지는 서버가 막아요." en="A phone joins one session via the ‘Connect phone’ QR on Live. It sees only that session’s talk, suggestions and history; the server blocks the rest." /></p>
      {error && <p className="op-warn"><Tx>{serverText(error)}</Tx></p>}
      {!list ? <div className="skeleton" /> : list.length === 0 ? <p className="empty-line"><B ko="아직 연결된 휴대폰이 없어요." en="No phones connected yet." /></p> : (
        <table className="tbl">
          <thead><tr><th><B ko="휴대폰" en="Phone" /></th><th><B ko="상태" en="Status" /></th><th><B ko="세션" en="Session" /></th><th><B ko="마지막 사용" en="Last used" /></th><th><B ko="만료" en="Expires" /></th><th /></tr></thead>
          <tbody>
            {list.map((d) => (
              <tr key={d.id}>
                <td><span className={`sdot sdot--${d.online ? 'ok' : 'off'}`} aria-hidden />{d.label}</td>
                <td><Tx inline>{DEVICE_STATE[d.state]}</Tx>{d.online ? <> · <B ko="접속 중" en="online" inline /></> : ''}</td>
                <td>{d.session_id ? <>{d.session_id.slice(0, 8)}{d.session_id === currentSession ? <> (<B ko="지금 세션" en="current" inline />)</> : ''}</> : '—'}</td>
                <td>{d.last_seen ? new Date(d.last_seen).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '—'}</td>
                <td>{d.expires_at && d.state === 'active' ? new Date(d.expires_at * 1000).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '—'}</td>
                <td className="tbl__act">{d.state === 'active' && (
                  <button type="button" className="btn btn--small" onClick={() => void ask({
                    title: bi(`‘${d.label}’ 연결을 해제할까요?`, `Disconnect ‘${d.label}’?`), confirm: bi('연결 해제', 'Disconnect'),
                    body: bi('그 휴대폰은 바로 접근이 끊기고, 다시 쓰려면 QR을 스캔해야 해요. 대화 기록은 그대로예요.', 'That phone loses access at once and must scan the QR again. The conversation history stays.'),
                  }).then((ok) => ok && void api.deviceRevoke(d.id).then(load))}><B ko="연결 해제" en="Disconnect" /></button>
                )}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}

export function Dashboard({ route, go, health }: { route: TermRoute; go: (h: string) => void; health: Health | null }) {
  const active = useActiveSession()
  const sid = active.state === 'ready' ? active.sessionId : null
  const sh = useSharedSession(sid, 'operator')
  const s = sh.session
  const [options, setOptions] = useState<SharedOptions | null>(null)
  const [oauthNote, setOauthNote] = useState<string | null>(() => oauthResultMessage(window.location.hash))
  const [historyKey, setHistoryKey] = useState(0)
  useEffect(() => { api.sharedOptions().then(setOptions, () => setOptions(null)) }, [sid, s?.version])
  const nav = (r: Omit<TermRoute, 'view'>) => go(termHash({ view: 'operator', ...r }))

  // the shown session ended elsewhere (new session on the phone) or was erased: follow the active one
  const over = sh.connection === 'gone' || (s !== null && s.status !== 'active')
  const { check } = active
  useEffect(() => { if (over) void check() }, [over, check])

  const [dialog, ask] = useConfirm()
  const [qr, setQr] = useState(false)
  const closeQr = useCallback(() => setQr(false), [])
  const [note, setNote] = useState<string | null>(null)
  const revoke = async (d: { id: string; label: string }) => {
    if (!await ask({ title: bi(`‘${d.label}’ 연결을 해제할까요?`, `Disconnect ‘${d.label}’?`), confirm: bi('연결 해제', 'Disconnect'),
      body: bi('그 휴대폰은 바로 접근이 끊기고, 다시 쓰려면 QR을 스캔해야 해요.', 'That phone loses access at once and must scan the QR again.') })) return
    try { await api.deviceRevoke(d.id) } catch (err) { setNote(errorMessage(err)) }
  }
  const newSession = async () => {
    const recording = s?.live_status === 'recording'
    if (!await ask({
      title: bi('새 세션을 시작할까요?', 'Start a new session?'), confirm: bi('새 세션 시작', 'Start new session'),
      body: recording ? bi('휴대폰이 지금 듣는 중이에요. 이 세션을 끝내고 새로 시작해요.', 'The phone is listening now. This ends the session and starts a new one.') : undefined,
      keeps: [bi('지금 세션의 전사와 추천 (기록 탭)', 'This session’s transcript and suggestions (History)')],
    })) return
    if (await active.createNew()) setHistoryKey((k) => k + 1)
  }
  const endSession = async () => {
    if (!sid || !await ask({
      title: bi('이 세션을 끝낼까요?', 'End this session?'), confirm: bi('세션 끝내기', 'End session'),
      body: bi('끝낸 세션은 더 바꿀 수 없어요. 연결된 휴대폰도 이 세션에서 나가요.', 'An ended session can’t be changed. Connected phones leave it too.'),
      keeps: [bi('전사와 추천 (기록 탭)', 'Transcript and suggestions (History)')],
    })) return
    try {
      await api.sharedEnd(sid)
      await active.check()
    } catch (err) {
      setNote(errorMessage(err))
    }
  }
  // interests the current round's recommendations used, per profile slot (ids are name hashes: the slot decides)
  const liveUsed = (s?.recommendation?.used_interests ?? []).flatMap((pid) => {
    const [sp, ...rest] = pid.split(':')
    const ref = s?.recommendation?.model_versions?.[sp]?.ref
    return ref && rest.length ? [{ ref, id: rest.join(':') }] : []
  })

  const tab = route.tab
  const noSession = (
    <section className="op-empty">
      {active.state === 'loading' ? <div className="skeleton" aria-busy="true" /> : (
        <>
          <h2><Tx>{active.state === 'error' ? bi('서버에 연결할 수 없어요', 'Can’t reach the server') : bi('진행 중인 세션이 없어요', 'No session running')}</Tx></h2>
          <p><Tx>{active.state === 'error' ? serverText(active.error) : bi('새 세션을 만들면 휴대폰과 이 화면이 같은 세션을 보여 줘요. 이전 세션은 기록에서 이어갈 수 있어요.', 'Create a new session and the phone and this screen show the same one. Resume earlier sessions from History.')}</Tx></p>
          {active.state === 'error'
            ? <button type="button" className="btn" onClick={() => void active.check()}><B ko="다시 시도" en="Try again" /></button>
            : <button type="button" className="btn btn--primary" disabled={active.creating} onClick={() => void active.createNew()}><B ko="새 세션 만들기" en="Create new session" /></button>}
          <button type="button" className="btn btn--ghost" onClick={() => nav({ tab: 'history', id: null })}><B ko="기록 보기" en="View history" /></button>
        </>
      )}
    </section>
  )

  return (
    <div className="dash">
      {dialog}
      <header className="topbar">
        <span className="topbar__brand">YEAY<span><B ko="대화 주제 추천" en="Topic suggestions" /></span></span>
        <nav className="topbar__tabs" aria-label={plain(bi('대시보드', 'Dashboard'))}>
          {([['profile', '프로필', 'Profile'], ['live', '진행', 'Live'], ['history', '기록', 'History'], ['devices', '기기', 'Devices']] as const).map(([t, ko, en]) => (
            <button key={t} type="button" className={tab === t ? 'is-on' : ''} aria-current={tab === t ? 'page' : undefined} onClick={() => nav({ tab: t, id: null })}><B ko={ko} en={en} /></button>
          ))}
        </nav>
        {!health && <span className="topbar__status"><span className="sdot sdot--bad" aria-hidden /><B ko="서버 연결 안 됨" en="Server offline" inline /></span>}
        {health?.login_enabled && accessToken.get() && (
          <button type="button" className="btn btn--ghost topbar__logout" onClick={() => void logout().then(() => window.location.reload())}><B ko="로그아웃" en="Log out" inline /></button>
        )}
      </header>
      {note && <div className="alert" role="alert"><span><Tx>{serverText(note)}</Tx></span><button type="button" className="alert__close" aria-label={plain(bi('닫기', 'Close'))} onClick={() => setNote(null)}>×</button></div>}
      {oauthNote && <div className="alert" role="status"><span><Tx>{bi(`${koOf(oauthNote)} 끝나면 참가자 칸에서 그 프로필을 고르세요.`, `${parts(oauthNote).en} When done, pick that profile under Participants.`)}</Tx></span><button type="button" className="alert__close" aria-label={plain(bi('닫기', 'Close'))} onClick={() => setOauthNote(null)}>×</button></div>}
      {sh.error && <div className="alert" role="alert"><span><Tx>{serverText(sh.error)}</Tx></span><button type="button" className="alert__close" aria-label={plain(bi('닫기', 'Close'))} onClick={sh.dismissError}>×</button></div>}
      {sh.connection === 'reconnecting' && <div className="alert alert--info" role="status"><B ko="서버에 다시 연결하는 중이에요. 화면의 내용은 마지막으로 받은 상태예요." en="Reconnecting. The screen shows the last state received." /></div>}

      {tab === 'live' && (!sid ? noSession : !s ? <div className="skeleton" aria-busy="true" /> : (
        <main className="op op--live">
          <SessionBar s={s} sh={sh} creating={active.creating} onPhone={() => setQr(true)} onNew={() => void newSession()} onEnd={() => void endSession()} />
          {qr && <MobileConnectModal sessionId={s.session_id} phones={s.mobile ?? []} onClose={closeQr} />}
          <div className="live">
            <Live s={s} />
            <aside className="live__side">
              <Participants s={s} sh={sh} options={options} />
              <SystemStatus s={s} sh={sh} health={health} phones={(s.mobile ?? []).length} />
              <Study s={s} />
              <section className="side-sect" aria-labelledby="ph-title">
                <h3 id="ph-title"><B ko="휴대폰" en="Phones" /></h3>
                <ConnectedPhones phones={s.mobile ?? []} onRevoke={(d) => void revoke(d)} />
              </section>
            </aside>
          </div>
        </main>
      ))}

      {tab === 'history' && (
        <main className="op">
          {!route.id && <h2 className="page-title"><B ko="세션 기록" en="Session history" /></h2>}
          {route.id
            ? <SessionDetail id={route.id} viewer="operator" onBack={() => nav({ tab: 'history', id: null })} onChanged={() => { setHistoryKey((k) => k + 1); void active.check() }}
                />
            : <SessionList view="operator" refreshKey={historyKey} onChanged={() => void active.check()} onOpen={(id) => nav({ tab: 'history', id })}
                onResume={(id) => void active.resume(id).then((ok) => { if (ok) { setHistoryKey((k) => k + 1); nav({ tab: 'live', id: null }) } })} />}
        </main>
      )}

      {tab === 'profile' && <main className="main main--scroll"><UserModelView focus={route.id} liveUsed={liveUsed} /></main>}
      {tab === 'devices' && <main className="op"><Devices currentSession={sid} ask={ask} /></main>}
    </div>
  )
}
