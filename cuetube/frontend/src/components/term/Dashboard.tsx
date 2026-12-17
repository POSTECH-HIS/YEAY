// MacBook dashboard (#operator…): runs the system. Not a bigger phone screen. Tabs in working order (profiles are
// built before a talk); #operator still opens 진행.
//   프로필     interest profiles: YouTube connection, import, validation, editing
//   진행       overview (session, participants + their data and validation, voice, recommendation engine) and the
//              live conversation (automatic transcript, topic flow, current suggestions)
//   기록       every stored session: transcript, recommendations
//   기기       every phone that joined a session by QR code: state, session, revoke (QR itself: "휴대폰 연결" on 진행)
// It follows the server's active session: a reload never changes the session; only "새 세션" does.

import { useCallback, useEffect, useRef, useState } from 'react'
import { accessToken, api, stored, errorMessage, logout, type Health, type NewSessionSetup, type SharedOptions } from '../../api/client'
import { useActiveSession } from '../../hooks/useActiveSession'
import { useSharedSession } from '../../hooks/useSharedSession'
import { initialPair, oauthResultMessage, termHash, type TermRoute } from '../../term/model'
import { UserModelView } from '../profile/UserModelView'
import { useConfirm } from '../../hooks/useConfirm'
import { ConnectedPhones, MobileConnectModal } from './MobileConnect'
import { SessionDetail, SessionList } from './SessionHistory'
import { B, Tx } from '../Tx'
import { bi, koOf, parts, plain, serverText } from '../../i18n'
import { SessionBar, Participants, SystemStatus, Study } from './Overview'
import { Live, LivePeople, type LiveView } from './LiveConversation'
import { Devices } from './DevicesPanel'
import { NewSessionPair } from './NewSessionPair'

const liveViewPref = stored('cuetube.live_view')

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
  // 진행 opens on the people's view; the operator view (everything) is one click away and remembered in this browser
  const [view, setView] = useState<LiveView>(() => (liveViewPref.get() === 'operator' ? 'operator' : 'people'))
  const pickView = (v: LiveView) => { setView(v); liveViewPref.set(v) }
  const closeQr = useCallback(() => setQr(false), [])
  const [note, setNote] = useState<string | null>(null)
  const revoke = async (d: { id: string; label: string }) => {
    if (!await ask({ title: bi(`‘${d.label}’ 연결을 해제할까요?`, `Disconnect ‘${d.label}’?`), confirm: bi('연결 해제', 'Disconnect'),
      body: bi('그 휴대폰은 바로 접근이 끊기고, 다시 쓰려면 QR을 스캔해야 해요.', 'That phone loses access at once and must scan the QR again.') })) return
    try { await api.deviceRevoke(d.id) } catch (err) { setNote(errorMessage(err)) }
  }
  const pairChoice = useRef<NewSessionSetup>({ A: null, B: null })
  const newSession = async () => {
    const recording = s?.live_status === 'recording'
    const [opts, llm] = await Promise.all([api.sharedOptions().catch(() => options), api.llmStatus().catch(() => null)])
    pairChoice.current = { ...initialPair(opts), display: opts?.last_display ?? 'cards' }
    if (!await ask({
      title: bi('새 세션을 시작할까요?', 'Start a new session?'), confirm: bi('새 세션 시작', 'Start new session'),
      body: (
        <>
          <NewSessionPair options={opts} llm={llm} initial={pairChoice.current} onChange={(p) => { pairChoice.current = p }} />
          {recording && <p><Tx>{bi('휴대폰이 지금 듣는 중이에요. 이 세션을 끝내고 새로 시작해요.', 'The phone is listening now. This ends the session and starts a new one.')}</Tx></p>}
        </>
      ),
      keeps: sid ? [bi('지금 세션의 전사와 추천 (기록 탭)', 'This session’s transcript and suggestions (History)')] : undefined,
    })) return
    if (await active.createNew(pairChoice.current)) setHistoryKey((k) => k + 1)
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
            : <button type="button" className="btn btn--primary" disabled={active.creating} onClick={() => void newSession()}><B ko="새 세션 만들기" en="Create new session" /></button>}
          <button type="button" className="btn btn--ghost" onClick={() => nav({ tab: 'history', id: null })}><B ko="기록 보기" en="View history" /></button>
        </>
      )}
    </section>
  )

  return (
    <div className="dash">
      {dialog}
      <header className="topbar">
        <span className="topbar__brand">CueTube<span><B ko="대화 주제 추천" en="Topic suggestions" /></span></span>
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
          <SessionBar s={s} sh={sh} creating={active.creating} onPhone={() => setQr(true)} onNew={() => void newSession()} onEnd={() => void endSession()}
            view={view} onView={pickView} />
          {qr && <MobileConnectModal sessionId={s.session_id} phones={s.mobile ?? []} onClose={closeQr} />}
          {view === 'people' ? <div className="live live--people"><LivePeople s={s} /></div> : <div className="live">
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
          </div>}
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
