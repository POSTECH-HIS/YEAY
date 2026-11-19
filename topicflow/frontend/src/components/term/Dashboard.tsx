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
import { cardView, enrollmentDone, progressSteps, LIVE_STATUS_LABEL, oauthResultMessage, speakerLabel, termHash, type TermRoute } from '../../term/model'
import { UserModelView } from '../profile/UserModelView'
import { useConfirm } from '../../hooks/useConfirm'
import type { ConfirmSpec } from '../ConfirmDialog'
import { ConnectedPhones, MobileConnectModal } from './MobileConnect'
import { SessionDetail, SessionList } from './SessionHistory'
import { TopicRadar } from './Visuals'
import { YouTubeConnect } from '../profile/YouTubeConnect'

type Shared = ReturnType<typeof useSharedSession>
type Ask = (spec: ConfirmSpec) => Promise<boolean>

function SourcePicker({ speaker, options, value, onPick, disabled }: {
  speaker: Speaker; options: SharedOptions | null; value: string; disabled: boolean; onPick: (kind: 'none' | 'imported', ref: string | null) => void
}) {
  return (
    <select aria-label={`${speaker}의 관심사 데이터`} value={value.replace(/^(live|cached)\|/, 'imported|')} disabled={disabled} onChange={(e) => {
      const [kind, ref] = e.target.value.split('|')
      onPick(kind as 'none' | 'imported', ref || null)
    }}>
      <option value="none|">데이터 없음 (대화만)</option>
      <optgroup label="프로필">
        {options?.profiles.map((p) => (
          <option key={p.id} value={`imported|${p.id}`} disabled={!p.has_model}>
            {p.name}{p.has_model ? ` · 관심사 ${p.interest_count}` : ' — 아직 분석 안 됨'}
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
    <section className="sbar" aria-label="세션">
      <div className="sbar__state">
        <span className={`sdot sdot--${s.live_status}`} aria-hidden />
        <b>{LIVE_STATUS_LABEL[s.live_status]}</b>
        <span className="sbar__meta">
          {new Date(s.created_at).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })} 시작 · 발화 {s.turns.length}
          {sh.connection !== 'live' && ` · 화면 연결 ${sh.connection === 'reconnecting' ? '다시 연결 중' : sh.connection}`}
        </span>
      </div>
      <div className="sbar__actions">
        <button type="button" className="btn btn--primary" disabled={s.status !== 'active'} onClick={onPhone}>휴대폰 연결</button>
        <button type="button" className="btn" disabled={creating} onClick={onNew}>새 세션</button>
        <button type="button" className="btn btn--ghost" onClick={onEnd}>세션 끝내기</button>
      </div>
    </section>
  )
}

function Participants({ s, sh, options }: { s: SharedSession; sh: Shared; options: SharedOptions | null }) {
  return (
    <section className="side-sect" aria-labelledby="pt-title">
      <h3 id="pt-title">참가자</h3>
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
                ? <>관심사 {p.interest_count ?? 0}{prof ? <> · 확인 {prof.validated_count}/{prof.interest_count} · v{prof.revision ?? '—'}</> : null}</>
                : '관심사 없이 대화만으로 추천해요'}
            </p>
            {prof?.building && <p className="pt__note">이 프로필을 분석하는 중이에요. 녹음이 시작되면 분석은 잠시 멈춰요.</p>}
            {prof?.legacy && <p className="pt__note">예전 방식으로 만든 프로필이에요. 프로필 탭에서 Takeout을 올리면 새로 분석해요.</p>}
            {bound && <YouTubeConnect compact slotId={p.ref} slotName={`참가자 ${sp}`} returnTo="#operator" />}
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
  const voice = !health ? ['off', '서버 확인 중'] : !health.voice ? ['bad', '서버 음성 인식이 꺼져 있어요'] : !v?.attached
    ? ['off', phones ? '휴대폰에서 ‘대화 시작’을 누르면 연결돼요' : '휴대폰을 먼저 연결하세요']
    : s.live_status === 'recording' ? ['ok', `듣는 중 · 화자 구분 ${v.diarization ? '켜짐' : '꺼짐'}`] : ['off', '마이크 꺼짐 (휴대폰에서 다시 시작)']
  const model = !health ? ['off', '확인 중'] : health.llm === 'ok' ? ['ok', `연결됨 · ${health.model}`] : ['bad', '연결 안 됨 — 추천을 만들 수 없어요']
  return (
    <section className="side-sect" aria-labelledby="sys-title">
      <h3 id="sys-title">상태</h3>
      <dl className="kv">
        <dt>음성</dt><dd><span className={`sdot sdot--${voice[0]}`} aria-hidden />{voice[1]}</dd>
        {v?.attached && <><dt>목소리 등록</dt><dd>{done.length ? done.join(', ') : '없음 (화자 1·2로 표시)'}{v.enrollment.message ? ` · ${v.enrollment.message}` : ''}</dd></>}
        <dt>추천 모델</dt><dd><span className={`sdot sdot--${model[0]}`} aria-hidden />{model[1]}</dd>
        <dt>마지막 추천</dt>
        <dd>{s.generating ? '고르는 중…' : rec?.status === 'error' ? `실패 — ${rec.message ?? '모델 응답 없음'}` : rec?.generated_at
          ? `${new Date(rec.generated_at).toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit' })} · 발화 ${rec.based_on_turn_count}개 기준${rec.latency_ms ? ` · ${(rec.latency_ms / 1000).toFixed(1)}초` : ''}`
          : '아직 없음'}</dd>
      </dl>
      <label className="switch">
        <input type="checkbox" checked={personal} disabled={sh.busy} onChange={(e) => void sh.setPersonalization(e.target.checked)} />
        <span>관심사로 추천하기</span>
      </label>
      <button type="button" className="btn btn--small" disabled={sh.busy || !s.turns.length || health?.llm !== 'ok'} onClick={() => void sh.refresh()}>지금 추천 받기</button>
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
        <p id="now-title" className="now__label">지금 대화 주제</p>
        <p className={`now__topic ${topic ? '' : 'is-empty'}`}>{topic ?? '아직 정해지지 않았어요'}</p>
        {s.context && <p className="now__meta">{s.context.topic_transition}{s.context.conversation_direction ? ` · ${s.context.conversation_direction}` : ''}</p>}
      </section>
      <section className="recs" aria-labelledby="recs-title">
        <h3 id="recs-title">추천 주제 {s.generating && <span className="chip chip--live">고르는 중</span>}</h3>
        {s.suggestions.length ? (
          <ol className="recs__list">
            {s.suggestions.map((x) => {
              const c = cardView(x)
              return (
                <li key={c.id ?? c.topic} className={`rec rec--${c.owner ?? 'conv'}`}>
                  <div className="rec__top"><b>{c.topic}</b><span className="rec__owner">{c.ownerLabel}</span></div>
                  <p>{c.explanation}</p>
                </li>
              )
            })}
          </ol>
        ) : <p className="empty-line">{s.recommendation?.status === 'error' ? '이번에는 추천을 만들지 못했어요. 이유는 오른쪽 ‘상태’에 있어요.' : s.recommendation?.message ?? '대화가 조금 이어지면 추천이 나타나요.'}</p>}
      </section>
      <section className="flow" aria-label="대화 흐름"><TopicRadar s={s} /></section>
      <section className="tr" aria-labelledby="tr-title">
        <h3 id="tr-title">전사 <span className="tr__hint">자동 전사 · 자동 화자 구분</span></h3>
        {s.turns.length === 0 ? <p className="empty-line">아직 발화가 없어요.</p> : (
          <ol className="tr__list">
            {s.turns.map((t, i) => {
              const l = speakerLabel(t)
              return (
                <li key={t.utterance_id ?? i} ref={i === s.turns.length - 1 ? bottom : undefined}>
                  <span className={`ph-spk ph-spk--${l.tone}`}>{l.text}</span>
                  <span className="tr__text">{t.text}</span>
                  {t.source === 'asr' && l.detail ? <span className="tr__meta">{l.detail}</span> : null}
                </li>
              )
            })}
          </ol>
        )}
      </section>
      <details className="diag">
        <summary>진단 정보</summary>
        <ul>
          {progressSteps(s).map((st) => <li key={st.key}>{st.done ? '✓' : '·'} {st.label}: {st.detail}</li>)}
          <li>트리거: {s.recommendation?.trigger ?? '—'} · 개인화: {s.recommendation?.personalization ?? '—'}</li>
          <li>사용한 프로필 버전: {Object.entries(s.recommendation?.model_versions ?? {}).map(([sp, v]) => `${sp} ${v.kind}${v.revision != null ? ` v${v.revision}` : ''}`).join(' · ') || '—'}</li>
          <li>세션 버전 {s.version} · id {s.session_id.slice(0, 8)}…</li>
        </ul>
      </details>
    </div>
  )
}

const DEVICE_STATE: Record<DeviceInfo['state'], string> = { active: '연결됨', revoked: '해제됨', expired: '만료됨', no_session: '다시 연결 필요' }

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
      <h2 className="page-title">휴대폰</h2>
      <p className="page-lead">휴대폰은 진행 탭의 ‘휴대폰 연결’ QR로 한 세션에만 들어와요. 그 세션의 대화·추천·기록만 볼 수 있고 나머지는 서버가 막아요.</p>
      {error && <p className="op-warn">{error}</p>}
      {!list ? <div className="skeleton" /> : list.length === 0 ? <p className="empty-line">아직 연결된 휴대폰이 없어요.</p> : (
        <table className="tbl">
          <thead><tr><th>휴대폰</th><th>상태</th><th>세션</th><th>마지막 사용</th><th>만료</th><th /></tr></thead>
          <tbody>
            {list.map((d) => (
              <tr key={d.id}>
                <td><span className={`sdot sdot--${d.online ? 'ok' : 'off'}`} aria-hidden />{d.label}</td>
                <td>{DEVICE_STATE[d.state]}{d.online ? ' · 접속 중' : ''}</td>
                <td>{d.session_id ? `${d.session_id.slice(0, 8)}${d.session_id === currentSession ? ' (지금 세션)' : ''}` : '—'}</td>
                <td>{d.last_seen ? new Date(d.last_seen).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '—'}</td>
                <td>{d.expires_at && d.state === 'active' ? new Date(d.expires_at * 1000).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '—'}</td>
                <td className="tbl__act">{d.state === 'active' && (
                  <button type="button" className="btn btn--small" onClick={() => void ask({
                    title: `‘${d.label}’ 연결을 해제할까요?`, confirm: '연결 해제',
                    body: '그 휴대폰은 바로 접근이 끊기고, 다시 쓰려면 QR을 스캔해야 해요. 대화 기록은 그대로예요.',
                  }).then((ok) => ok && void api.deviceRevoke(d.id).then(load))}>연결 해제</button>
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
    if (!await ask({ title: `‘${d.label}’ 연결을 해제할까요?`, confirm: '연결 해제', body: '그 휴대폰은 바로 접근이 끊기고, 다시 쓰려면 QR을 스캔해야 해요.' })) return
    try { await api.deviceRevoke(d.id) } catch (err) { setNote(errorMessage(err)) }
  }
  const newSession = async () => {
    const recording = s?.live_status === 'recording'
    if (!await ask({
      title: '새 세션을 시작할까요?', confirm: '새 세션 시작',
      body: recording ? '휴대폰이 지금 듣는 중이에요. 이 세션을 끝내고 새로 시작해요.' : undefined,
      keeps: ['지금 세션의 전사와 추천 (기록 탭)'],
    })) return
    if (await active.createNew()) setHistoryKey((k) => k + 1)
  }
  const endSession = async () => {
    if (!sid || !await ask({ title: '이 세션을 끝낼까요?', confirm: '세션 끝내기', body: '끝낸 세션은 더 바꿀 수 없어요. 연결된 휴대폰도 이 세션에서 나가요.', keeps: ['전사와 추천 (기록 탭)'] })) return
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
      {dialog}
      <header className="topbar">
        <span className="topbar__brand">YEAY<span>대화 주제 추천</span></span>
        <nav className="topbar__tabs" aria-label="대시보드">
          {([['live', '진행'], ['history', '기록'], ['profile', '프로필'], ['devices', '기기']] as const).map(([t, label]) => (
            <button key={t} type="button" className={tab === t ? 'is-on' : ''} aria-current={tab === t ? 'page' : undefined} onClick={() => nav({ tab: t, id: null })}>{label}</button>
          ))}
        </nav>
        {!health && <span className="topbar__status"><span className="sdot sdot--bad" aria-hidden />서버 연결 안 됨</span>}
      </header>
      {note && <div className="alert" role="alert"><span>{note}</span><button type="button" className="alert__close" aria-label="닫기" onClick={() => setNote(null)}>×</button></div>}
      {oauthNote && <div className="alert" role="status"><span>{oauthNote} 끝나면 참가자 칸에서 그 프로필을 고르세요.</span><button type="button" className="alert__close" onClick={() => setOauthNote(null)}>×</button></div>}
      {sh.error && <div className="alert" role="alert"><span>{sh.error}</span><button type="button" className="alert__close" onClick={sh.dismissError}>×</button></div>}
      {sh.connection === 'reconnecting' && <div className="alert alert--info" role="status">서버에 다시 연결하는 중이에요. 화면의 내용은 마지막으로 받은 상태예요.</div>}

      {tab === 'live' && (!sid ? noSession : !s ? <div className="skeleton" aria-busy="true" /> : (
        <main className="op op--live">
          <SessionBar s={s} sh={sh} creating={active.creating} onPhone={() => setQr(true)} onNew={() => void newSession()} onEnd={() => void endSession()} />
          {qr && <MobileConnectModal sessionId={s.session_id} phones={s.mobile ?? []} onClose={closeQr} />}
          <div className="live">
            <Live s={s} />
            <aside className="live__side">
              <Participants s={s} sh={sh} options={options} />
              <SystemStatus s={s} sh={sh} health={health} phones={(s.mobile ?? []).length} />
              <section className="side-sect" aria-labelledby="ph-title">
                <h3 id="ph-title">휴대폰</h3>
                <ConnectedPhones phones={s.mobile ?? []} onRevoke={(d) => void revoke(d)} />
              </section>
            </aside>
          </div>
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
      {tab === 'devices' && <main className="op"><Devices currentSession={sid} ask={ask} /></main>}
    </div>
  )
}
