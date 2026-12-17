// Dashboard 진행 → overview: session bar, participants and their data, system status (voice, engine, suggestion
// model), the two-person study counts.

import { useEffect, useState } from 'react'
import { api, type Health, type SharedOptions, type LlmStatus, type SharedSession, type Speaker, type StudySummary } from '../../api/client'
import { useSharedSession } from '../../hooks/useSharedSession'
import { LIVE_STATUS_LABEL, personName, personNames, unassignedVoices } from '../../term/model'
import { B, Tx } from '../Tx'
import { bi, parts, plain, serverText, usd } from '../../i18n'
import { YouTubeConnect } from '../profile/YouTubeConnect'
import type { LiveView } from './LiveConversation'

export type Shared = ReturnType<typeof useSharedSession>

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

const VIEWS: [LiveView, string, string][] = [['people', '참가자 화면', 'People'], ['operator', '운영자 화면', 'Operator']]

export function SessionBar({ s, sh, onPhone, onNew, onEnd, creating, view, onView }: {
  s: SharedSession; sh: Shared; onPhone: () => void; onNew: () => void; onEnd: () => void; creating: boolean
  view: LiveView; onView: (v: LiveView) => void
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
      <div className="seg sbar__view" role="group" aria-label={plain(bi('화면', 'View'))}>
        {VIEWS.map(([v, ko, en]) => (
          <button key={v} type="button" className={view === v ? 'is-on' : ''} aria-pressed={view === v} onClick={() => onView(v)}><B ko={ko} en={en} inline /></button>
        ))}
      </div>
      <div className="sbar__actions">
        <button type="button" className="btn btn--primary" disabled={s.status !== 'active'} onClick={onPhone}><B ko="휴대폰 연결" en="Connect phone" /></button>
        <button type="button" className="btn" disabled={creating} onClick={onNew}><B ko="새 세션" en="New session" /></button>
        <button type="button" className="btn btn--ghost" onClick={onEnd}><B ko="세션 끝내기" en="End session" /></button>
      </div>
    </section>
  )
}

export function Participants({ s, sh, options }: { s: SharedSession; sh: Shared; options: SharedOptions | null }) {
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
              {bound && <b className="pt__name">{personName(s.participants, sp)}</b>}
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

export function SystemStatus({ s, sh, health, phones }: { s: SharedSession; sh: Shared; health: Health | null; phones: number }) {
  const v = s.voice
  const names = personNames(s.participants)
  const open = unassignedVoices(v)
  const mapping = v?.enrollment.mapping ?? {}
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
        {v?.attached && <><dt><B ko="목소리" en="Voices" /></dt><dd className="kv__stack">
          {Object.keys(mapping).length
            ? <Tx>{bi(Object.entries(mapping).map(([vc, sp]) => `목소리 ${vc} = ${names[sp]}`).join(', '), Object.entries(mapping).map(([vc, sp]) => `Voice ${vc} = ${names[sp]}`).join(', '))}</Tx>
            : <Tx>{bi('아직 모름 (발화는 화자 1·2로 표시, 추천은 두 프로필 모두 사용)', 'Not known yet (turns show as Voice 1·2; suggestions use both profiles)')}</Tx>}
          {v.enrollment.message ? <> · <Tx>{serverText(v.enrollment.message)}</Tx></> : ''}
          {v.diarization !== false && open.map((vc) => (
            <span key={vc} className="voicemap" role="group" aria-label={plain(bi(`목소리 ${vc}는 누구예요?`, `Who is voice ${vc}?`))}>
              {(['A', 'B'] as Speaker[]).map((sp) => (
                <button key={sp} type="button" className="btn btn--small" disabled={sh.busy} onClick={() => void sh.assignVoice(vc, sp)}>
                  <Tx inline>{bi(`목소리 ${vc} → ${names[sp]}`, `Voice ${vc} → ${names[sp]}`)}</Tx>
                </button>
              ))}
            </span>
          ))}
          {(Object.keys(mapping).length > 0 || v.enrollment.status === 'failed') && (
            <button type="button" className="btn btn--small btn--ghost" disabled={sh.busy} onClick={() => void sh.resetEnroll()}><B ko="다시 등록" en="Enrol again" inline /></button>
          )}
        </dd></>}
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
        <dt><B ko="휴대폰 표시" en="Phone display" /></dt>
        <dd><Tx>{DISPLAY_LABEL[s.display] ?? s.display}</Tx></dd>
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

/** Which model writes this session's suggestions and reasons (backend app/llm_router.py). Chosen in the "새 세션" step and
 * kept while talking (user decision 2026-12-13), so it is shown here, not switched; over the daily budget the local model
 * answers by itself. */
// chosen with the session (새 세션 step), like the model
const DISPLAY_LABEL: Record<string, string> = {
  cards: bi('주제 카드', 'Topic cards'), keywords: bi('키워드만', 'Keywords only'), notify: bi('알림만 (공통 관심사·대화 멈춤)', 'Notice only (common interest / lull)'),
}

function ModelChoice({ version }: { version: number }) {
  const [st, setSt] = useState<LlmStatus | null>(null)
  useEffect(() => {
    let live = true
    api.llmStatus().then((x) => { if (live) setSt(x) }).catch(() => undefined)
    return () => { live = false }
  }, [version])
  if (!st?.routed) return null
  const current = st.choices.find((c) => c.id === st.choice)
  const spent = usd(st.spent_today_usd, 3)
  const budget = usd(st.budget_usd, 2)
  const calls = st.calls_today ?? 0
  return (
    <div className="llm-choice">
      <p className="tr__hint"><B ko="이 세션의 추천·근거 모델" en="This session's model for suggestions and reasons" inline /></p>
      <p className="llm-current"><Tx>{current ? current.label : st.choice}</Tx></p>
      <p className="tr__hint"><B ko="바꾸려면 새 세션에서 고르세요." en="To change it, pick another one when starting a new session." /></p>
      {current?.external && <p className="tr__hint"><B ko="최근 발화와 쓰인 관심사·채널 이름이 Anthropic으로 전송돼요." en="Recent turns and the interest / channel names used are sent to Anthropic." /></p>}
      {st.claude_configured
        ? <p className={`llm-spend${st.over_budget ? ' llm-spend--over' : ''}`}><Tx>{bi(
          `오늘 Claude 사용 ${spent} / 한도 ${budget} · ${calls}회${st.over_budget ? ' · 한도 도달: 로컬로 답해요' : ''}`,
          `Claude today ${spent} of ${budget} · ${calls} calls${st.over_budget ? ' · limit reached: local answers' : ''}`,
        )}</Tx></p>
        : null}
      {st.last?.fallback && <p className="tr__hint"><Tx>{FALLBACK_LABEL[st.last.fallback] ?? bi('로컬 모델로 답했어요', 'Answered by the local model')}</Tx></p>}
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
export function Study({ s }: { s: SharedSession }) {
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
