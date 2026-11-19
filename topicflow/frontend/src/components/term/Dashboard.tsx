// MacBook dashboard (#operator…): runs the system. Not a bigger phone screen.
//   진행       overview (session, participants + their data and validation, voice, recommendation engine) and the
//              live conversation (automatic transcript, topic flow, current suggestions)
//   기록       every stored session: transcript, recommendations
//   프로필     interest profiles: YouTube connection, import, validation, editing
//   기기       every phone that joined a session by QR code: state, session, revoke (QR itself: "휴대폰 연결" on 진행)
// It follows the server's active session: a reload never changes the session; only "새 세션" does.

import { useCallback, useEffect, useRef, useState } from 'react'
import { api, errorMessage, type DeviceInfo, type Health, type SharedOptions, type SharedSession, type Speaker } from '../../api/client'
import { useActiveSession } from '../../hooks/useActiveSession'
import { useSharedSession } from '../../hooks/useSharedSession'
import { cardView, enrollmentDone, progressSteps, LIVE_STATUS_LABEL, oauthResultMessage, SOURCE_LABEL, speakerLabel, termHash, type TermRoute } from '../../term/model'
import { UserModelView } from '../profile/UserModelView'
import { ConnectedPhones, MobileConnectModal } from './MobileConnect'
import { SessionDetail, SessionList } from './SessionHistory'
import { TopicRadar } from './Visuals'
import { YouTubeConnect } from '../profile/YouTubeConnect'

type Shared = ReturnType<typeof useSharedSession>

function SourcePicker({ speaker, options, value, onPick, disabled }: {
  speaker: Speaker; options: SharedOptions | null; value: string; disabled: boolean; onPick: (kind: 'none' | 'imported', ref: string | null) => void
}) {
  return (
    <select aria-label={`${speaker}의 관심사 데이터`} value={value.replace(/^(live|cached)\|/, 'imported|')} disabled={disabled} onChange={(e) => {
      const [kind, ref] = e.target.value.split('|')
      onPick(kind as 'none' | 'imported', ref || null)
    }}>
      <option value="none|">데이터 없음 (대화만)</option>
      <optgroup label="실제 YouTube 데이터 (프로필)">
        {options?.profiles.map((p) => (
          <option key={p.id} value={`imported|${p.id}`} disabled={!p.has_model}>
            {p.name} · {SOURCE_LABEL[p.kind as keyof typeof SOURCE_LABEL] ?? p.kind} · 관심사 {p.interest_count}{p.has_model ? '' : ' — 모델 없음'}
          </option>
        ))}
      </optgroup>
    </select>
  )
}

function Overview({ s, sh, health, options, onNew, onEnd, creating }: {
  s: SharedSession; sh: Shared; health: Health | null; options: SharedOptions | null; onNew: () => void; onEnd: () => void; creating: boolean
}) {
  const v = s.voice
  const done = enrollmentDone(v)
  const rec = s.recommendation
  const personal = s.condition !== 'context_only'
  const phones = s.mobile ?? []
  const [qr, setQr] = useState(false)
  const closeQr = useCallback(() => setQr(false), [])
  const revoke = (d: { id: string; label: string }) => {
    if (window.confirm(`'${d.label}' 연결을 해제할까요? 그 휴대폰은 바로 접근이 끊기고, 다시 쓰려면 QR을 스캔해야 해요.`)) {
      void api.deviceRevoke(d.id).catch((err) => window.alert(errorMessage(err)))
    }
  }
  return (
    <section className="ov" aria-label="개요">
      <div className="ov-card">
        <h3>세션 <span className={`chip chip--${s.live_status}`}>{LIVE_STATUS_LABEL[s.live_status]}</span></h3>
        <p className="op-small">ID <code>{s.session_id}</code></p>
        <p className="op-small">{new Date(s.created_at).toLocaleString('ko-KR')} 시작 · 발화 {s.turns.length} · 연결 {sh.connection === 'live' ? '실시간' : sh.connection}</p>
        <div className="ov-actions">
          <button type="button" className="btn btn--small btn--primary" disabled={s.status !== 'active'} onClick={() => setQr(true)}>📱 휴대폰 연결</button>
          <button type="button" className="btn btn--small" disabled={creating} onClick={onNew}>새 세션</button>
          <button type="button" className="btn btn--small btn--ghost" onClick={onEnd}>세션 끝내기</button>
        </div>
        <h4 className="ov-sub">휴대폰</h4>
        <ConnectedPhones phones={phones} onRevoke={revoke} />
      </div>
      {qr && <MobileConnectModal sessionId={s.session_id} phones={phones} onClose={closeQr} />}
      {(['A', 'B'] as Speaker[]).map((sp) => {
        const p = s.participants?.[sp]
        const prof = options?.profiles.find((x) => x.id === p?.ref)
        return (
          <div key={sp} className="ov-card">
            <h3>참가자 {sp} <span className={`chip ${p?.kind === 'live' ? 'chip--live' : ''}`}>{p ? SOURCE_LABEL[p.kind] : '—'}</span></h3>
            <SourcePicker speaker={sp} options={options} value={p ? `${p.kind}|${p.ref ?? ''}` : 'none|'} disabled={sh.busy} onPick={(k, r) => void sh.bind(sp, k, r)} />
            <p className="op-small">{p?.label ?? '데이터 없음'} · 관심사 {p?.interest_count ?? 0}개{prof ? ` · 본인 확인 ${prof.validated_count}/${prof.interest_count} · 버전 ${prof.revision ?? '—'}` : ''}</p>
            {prof?.legacy && <p className="op-warn">예전 방식(2026-11-18 이전)으로 만든 프로필이에요. 프로필 탭에서 Takeout을 올리면 새로 분석해요.</p>}
            {prof?.building && <p className="op-warn">이 프로필을 분석하는 중이에요. 서버를 나눠 써서 추천이 느려질 수 있어요.</p>}
            {(!p || p.kind === 'none') && <p className="op-small">이 사람의 관심사 없이 대화만으로 추천해요.</p>}
            {<YouTubeConnect compact slotId={p && p.kind !== 'none' ? p.ref : null} slotName={`참가자 ${sp}`} returnTo="#operator" />}
          </div>
        )
      })}
      <div className="ov-card">
        <h3>음성</h3>
        {!health?.voice ? <p className="op-warn">서버 음성 인식이 꺼져 있어요.</p> : !v?.attached ? (
          <p className="op-small">{phones.length ? '휴대폰에서 “대화 시작”을 누르면 음성이 연결돼요.' : '먼저 “휴대폰 연결”로 QR을 띄워 휴대폰을 연결하세요.'}</p>
        ) : (
          <>
            <p className="op-small">{s.live_status === 'recording' ? '휴대폰 마이크로 듣는 중' : '마이크 연결 끊김 (휴대폰에서 다시 시작)'} · 자동 화자 구분 {v.diarization ? '켜짐' : '꺼짐'}</p>
            <p className="op-small">목소리 등록: {done.length ? done.join(', ') : '없음 (화자 1·2로만 표시)'}</p>
            {v.enrollment.message && <p className={v.enrollment.status === 'failed' ? 'op-warn' : 'op-small'}>{v.enrollment.message}</p>}
          </>
        )}
      </div>
      <div className="ov-card">
        <h3>추천 엔진 {s.generating && <span className="chip chip--live">추천 고르는 중</span>}</h3>
        <p className="op-small">{health ? (health.llm === 'ok' ? `모델 연결됨 (${health.model})` : '모델 연결 안 됨 — 추천을 만들 수 없어요') : '서버 상태 확인 중'}</p>
        <p className="op-small">{rec?.generated_at ? `마지막 추천 ${new Date(rec.generated_at).toLocaleTimeString('ko-KR')} · 발화 ${rec.based_on_turn_count}개 기준${rec.latency_ms ? ` · ${(rec.latency_ms / 1000).toFixed(1)}초` : ''}` : rec?.message ?? '아직 추천 없음'}</p>
        {rec?.status === 'error' && <p className="op-warn">{rec.message}</p>}
        <label className="op-small"><input type="checkbox" checked={personal} disabled={sh.busy} onChange={(e) => void sh.setPersonalization(e.target.checked)} /> 관심사 사용 (끄면 대화만으로 추천)</label>
        <button type="button" className="btn btn--small btn--ghost" disabled={sh.busy || !s.turns.length} onClick={() => void sh.refresh()}>지금 추천</button>
      </div>
    </section>
  )
}

function Live({ s }: { s: SharedSession }) {
  const bottom = useRef<HTMLLIElement | null>(null)
  const count = s.turns.length
  useEffect(() => { bottom.current?.scrollIntoView({ block: 'nearest' }) }, [count])
  return (
    <div className="lv">
      <section className="op-panel lv-transcript">
        <h3>실시간 전사 <span className="op-small">자동 전사 · 자동 화자 구분 (A / B / 확인 불가)</span></h3>
        <ol className="op-transcript">
          {s.turns.map((t, i) => {
            const l = speakerLabel(t)
            return (
              <li key={t.utterance_id ?? i} ref={i === s.turns.length - 1 ? bottom : undefined}>
                <span className={`ph-spk ph-spk--${l.tone}`}>{l.text}</span> {t.text} <span className="op-small">{t.source === 'asr' ? l.detail : '입력'}</span>
              </li>
            )
          })}
        </ol>
        {s.turns.length === 0 && <p className="viz-empty">아직 발화가 없어요.</p>}
      </section>
      <div className="lv-side">
        <section className="op-panel">
          <h3>지금 대화</h3>
          <p className="lv-topic">{s.context?.current_topic ?? s.current_topic ?? '—'}</p>
          {s.context && <p className="op-small">전환: {s.context.topic_transition} · 방향: {s.context.conversation_direction ?? '—'}</p>}
          <TopicRadar s={s} />
        </section>
        <section className="op-panel">
          <h3>현재 추천 {s.generating && <span className="chip chip--live">고르는 중</span>}</h3>
          <ul className="op-cards">
            {s.suggestions.map((x) => {
              const c = cardView(x)
              return (
                <li key={c.id ?? c.topic}>
                  <div className="op-card">
                    <b>{c.topic}</b> <span className="chip">{c.ownerLabel}</span>
                    <span className="op-small">{c.explanation}</span>
                  </div>
                </li>
              )
            })}
          </ul>
          {!s.suggestions.length && <p className="viz-empty">{s.recommendation?.message ?? '아직 추천이 없어요.'}</p>}
        </section>
        <details className="op-panel">
          <summary>진단 정보</summary>
          <ul className="op-small">
            {progressSteps(s).map((st) => <li key={st.key}>{st.done ? '✓' : '·'} {st.label}: {st.detail}</li>)}
            <li>트리거: {s.recommendation?.trigger ?? '—'} · 개인화: {s.recommendation?.personalization ?? '—'}</li>
            <li>사용한 프로필 버전: {Object.entries(s.recommendation?.model_versions ?? {}).map(([sp, v]) => `${sp} ${v.kind}${v.revision != null ? ` v${v.revision}` : ''}`).join(' · ') || '—'}</li>
            <li>세션 버전 {s.version} · id {s.session_id.slice(0, 8)}…</li>
          </ul>
        </details>
      </div>
    </div>
  )
}

const DEVICE_STATE: Record<DeviceInfo['state'], string> = { active: '연결됨', revoked: '해제됨', expired: '만료됨', no_session: '다시 연결 필요' }

function Devices({ currentSession }: { currentSession: string | null }) {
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
      <h2>휴대폰</h2>
      <p>휴대폰은 <b>진행</b> 탭의 <b>📱 휴대폰 연결</b>에서 QR 코드를 스캔해 한 세션에만 참여해요. 휴대폰에서는 그 세션의 대화·추천·기록만
        볼 수 있고, 대시보드·다른 세션·프로필·기기 관리는 서버가 막아요. 연결은 정해진 시간이 지나면 만료되고, 여기서 바로 해제할 수 있어요.</p>
      {error && <p className="op-warn">{error}</p>}
      {!list ? <div className="skeleton" /> : list.length === 0 ? <p className="op-small">아직 연결된 휴대폰이 없어요.</p> : (
        <ul className="dev-list">
          {list.map((d) => (
            <li key={d.id}>
              <span className={`ph-dot ph-dot--${d.online ? 'live' : 'idle'}`} aria-hidden />
              <b>{d.label}</b> <span className="chip">{DEVICE_STATE[d.state]}</span>
              <span className="op-small">
                세션 {d.session_id ? `${d.session_id.slice(0, 8)}${d.session_id === currentSession ? ' (현재)' : ''}` : '—'} · 연결 {new Date(d.created_at).toLocaleString('ko-KR')}
                {' '}· 마지막 사용 {d.last_seen ? new Date(d.last_seen).toLocaleString('ko-KR') : '—'}
                {d.expires_at && d.state === 'active' ? ` · ${new Date(d.expires_at * 1000).toLocaleString('ko-KR')}까지` : ''}
              </span>
              {d.state === 'active' && (
                <button type="button" className="btn btn--small btn--ghost" onClick={() => window.confirm(`'${d.label}' 연결을 해제할까요? 그 휴대폰은 다시 QR을 스캔해야 해요.`) && void api.deviceRevoke(d.id).then(load)}>연결 해제</button>
              )}
            </li>
          ))}
        </ul>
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

  const newSession = async () => {
    const recording = s?.live_status === 'recording'
    if (!window.confirm(recording ? '휴대폰이 지금 듣는 중이에요. 이 세션을 끝내고 새 세션을 시작할까요? (기록은 남아요)' : '새 세션을 시작할까요? 지금 세션은 기록으로 남아요.')) return
    if (await active.createNew()) setHistoryKey((k) => k + 1)
  }
  const endSession = async () => {
    if (!sid || !window.confirm('이 세션을 끝낼까요? 기록은 남고 더 이상 바꿀 수 없어요.')) return
    try {
      await api.sharedEnd(sid)
      await active.check()
    } catch (err) {
      window.alert(errorMessage(err))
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
          <h2>{active.state === 'error' ? '서버에 연결할 수 없어요' : '진행 중인 세션이 없어요'}</h2>
          <p>{active.state === 'error' ? active.error : '새 세션을 만들면 휴대폰과 이 화면이 같은 세션을 보여 줘요. 이전 세션은 기록에서 이어갈 수 있어요.'}</p>
          {active.state === 'error'
            ? <button type="button" className="btn" onClick={() => void active.check()}>다시 시도</button>
            : <button type="button" className="btn btn--primary" disabled={active.creating} onClick={() => void active.createNew()}>새 세션 만들기</button>}
          <button type="button" className="btn btn--ghost" onClick={() => nav({ tab: 'history', id: null })}>기록 보기</button>
        </>
      )}
    </section>
  )

  return (
    <div className="dash">
      <nav className="dash-tabs" aria-label="대시보드">
        {([['live', '진행'], ['history', '기록'], ['profile', '프로필'], ['devices', '기기']] as const).map(([t, label]) => (
          <button key={t} type="button" className={tab === t ? 'is-on' : ''} aria-current={tab === t ? 'page' : undefined} onClick={() => nav({ tab: t, id: null })}>{label}</button>
        ))}
      </nav>
      {oauthNote && <div className="alert" role="status"><span>{oauthNote} 끝나면 참가자 칸에서 그 프로필을 고르세요.</span><button type="button" className="alert__close" onClick={() => setOauthNote(null)}>×</button></div>}
      {sh.error && <div className="alert" role="alert"><span>{sh.error}</span><button type="button" className="alert__close" onClick={sh.dismissError}>×</button></div>}
      {sh.connection === 'reconnecting' && <div className="alert alert--info" role="status">서버에 다시 연결하는 중이에요. 화면의 내용은 마지막으로 받은 상태예요.</div>}

      {tab === 'live' && (!sid ? noSession : !s ? <div className="skeleton" aria-busy="true" /> : (
        <main className="op">
          <Overview s={s} sh={sh} health={health} options={options} creating={active.creating} onNew={() => void newSession()} onEnd={() => void endSession()} />
          <Live s={s} />
        </main>
      ))}

      {tab === 'history' && (
        <main className="op">
          {route.id
            ? <SessionDetail id={route.id} viewer="operator" onBack={() => nav({ tab: 'history', id: null })} onChanged={() => { setHistoryKey((k) => k + 1); void active.check() }}
                />
            : <SessionList view="operator" refreshKey={historyKey} onOpen={(id) => nav({ tab: 'history', id })}
                onResume={(id) => void active.resume(id).then((ok) => { if (ok) { setHistoryKey((k) => k + 1); nav({ tab: 'live', id: null }) } })} />}
        </main>
      )}

      {tab === 'profile' && <main className="main main--scroll"><UserModelView focus={route.id} liveUsed={liveUsed} /></main>}
      {tab === 'devices' && <main className="op"><Devices currentSession={sid} /></main>}
    </div>
  )
}
