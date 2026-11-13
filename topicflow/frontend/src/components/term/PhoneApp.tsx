// The participants' phone (#phone…): one phone lies between the two people and listens to both. Mobile-first: one
// column, bottom tab bar, safe areas, large touch targets. Three tabs:
//   대화    the server's active session — start / pause listening, one-time voice enrollment, the current topic and
//           at most three suggestion cards (stable order; "왜?" opens a sheet and asks the dashboard to explain)
//   기록    every session stored on the server: transcript and recommendations
//   프로필  each person checks what was inferred from their YouTube data (맞아요 / 아니에요 / 잘 모르겠어요)
// Nobody picks a speaker: the server attributes every utterance automatically (diarization + voice enrollment).
// A reload, a locked screen or a lost connection never changes the session; only "새 세션" does.

import { useEffect, useState } from 'react'
import { api, deviceToken, errorMessage, type Health, type Speaker, type SuggestionEvidence } from '../../api/client'
import { useActiveSession } from '../../hooks/useActiveSession'
import { useLiveVoice } from '../../hooks/useLiveVoice'
import { useSharedSession, type Connection } from '../../hooks/useSharedSession'
import { cardView, enrollmentDone, LIVE_STATUS_LABEL, phoneGuide, SOURCE_LABEL, speakerLabel, stableCards, termHash, type CardView, type TermRoute } from '../../term/model'
import { FLOW_LABEL, presentation } from '../../term/presentation'
import { ProfileValidation } from './ProfileValidation'
import { SessionDetail, SessionList } from './SessionHistory'

const CONN: Record<Connection, string> = { idle: '오프라인', connecting: '연결 중', live: '실시간', reconnecting: '다시 연결 중', gone: '세션 없음' }
const RECORD_LABEL: Record<string, string> = { watch_history: '시청 기록', search_history: '검색 기록', subscription: '구독', liked_video: '좋아요', playlist_item: '재생목록', user_provided: '직접 입력' }

// ---------------------------------------------------------------- pairing (once per phone)

export function Pairing() {
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const pair = async () => {
    setBusy(true)
    try {
      const out = await api.devicePair(code, '휴대폰')
      deviceToken.set(out.device_token)
      window.location.reload() // every hook starts again with the new token
    } catch (err) {
      setError(errorMessage(err))
      setBusy(false)
    }
  }
  return (
    <main className="ph ph--center">
      <h1 className="ph-title">이 휴대폰 연결하기</h1>
      <p className="ph-hint">노트북 대시보드의 <b>기기</b> 탭에서 받은 6자리 연결 코드를 입력하세요. 처음 한 번만 하면 돼요.</p>
      <input className="ph-code" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code} placeholder="000000"
        onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))} aria-label="연결 코드" />
      <button type="button" className="ph-primary" disabled={code.length !== 6 || busy} onClick={() => void pair()}>연결</button>
      {error && <p className="ph-error" role="alert">{error}</p>}
    </main>
  )
}

// ---------------------------------------------------------------- "왜?" sheet

function WhySheet({ c, sessionId, onClose, onExplain }: { c: CardView; sessionId: string; onClose: () => void; onExplain: () => void }) {
  const [ev, setEv] = useState<SuggestionEvidence | null>(null)
  const [evError, setEvError] = useState<string | null>(null)
  const [asked, setAsked] = useState(false)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  const loadEvidence = async () => {
    if (!c.id) return
    try {
      setEv(await api.sharedEvidence(sessionId, c.id, 'phone'))
    } catch (err) {
      setEvError(errorMessage(err))
    }
  }
  return (
    <div className="sheet" role="dialog" aria-modal="true" aria-label={`왜 '${c.topic}'?`}>
      <button type="button" className="sheet__backdrop" aria-label="닫기" onClick={onClose} />
      <div className="sheet__panel">
        <div className="sheet__grip" aria-hidden />
        <h2 className="sheet__title">{c.topic}</h2>
        <p className="sheet__lead">{c.explanation}</p>
        {c.partner && <p className="ph-partner">{c.partner}</p>}
        {c.turns.length > 0 && (
          <>
            <h3 className="sheet__h">대화에서</h3>
            <ul className="ph-quotes">{c.turns.map((t) => <li key={t.n}><b>{t.speaker}</b> {t.text}</li>)}</ul>
          </>
        )}
        {c.owner && !c.redacted && !ev && <button type="button" className="ph-link" onClick={() => void loadEvidence()}>근거가 된 YouTube 기록 보기</button>}
        {ev && (
          <div className="ph-evidence">
            <p className="ph-small">{ev.note}{ev.evidence_total ? ` · 전체 ${ev.evidence_total}개 중 ${ev.records.length}개` : ''}</p>
            <ul>{ev.records.map((r, i) => <li key={i}><span className="chip">{RECORD_LABEL[r.source_type] ?? r.source_type}</span> {r.title}{r.channel ? ` · ${r.channel}` : ''}</li>)}</ul>
          </div>
        )}
        {evError && <p className="ph-error">{evError}</p>}
        <button type="button" className="ph-secondary" disabled={asked} onClick={() => { onExplain(); setAsked(true) }}>
          {asked ? '노트북 화면에 근거 지도를 띄웠어요' : '노트북에서 근거 지도 보기'}
        </button>
        <button type="button" className="ph-link sheet__close" onClick={onClose}>닫기</button>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------- live conversation

function LiveConversation({ sessionId, health, onSessionChanged, onNewSession, creating }: {
  sessionId: string; health: Health | null; onSessionChanged: () => void; onNewSession: () => Promise<boolean>; creating: boolean
}) {
  const sh = useSharedSession(sessionId, 'phone')
  const s = sh.session
  const [lastSpeechAt, setLastSpeechAt] = useState<number | null>(null)
  const [now, setNow] = useState(() => Date.now())
  const v = useLiveVoice(() => setLastSpeechAt(Date.now())) // turns are added server-side
  const { setLanguage, stopMic } = v
  useEffect(() => setLanguage('ko'), [setLanguage])
  useEffect(() => {
    if (v.mic !== 'on') return
    const id = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(id)
  }, [v.mic])

  // this phone's microphone feeds the session it shows (again after every voice reconnect)
  const { attachVoice } = sh
  const attachedVoice = s?.voice?.attached ? s.voice.voice_session : null
  useEffect(() => {
    if (v.sessionId && s?.status === 'active' && attachedVoice !== v.sessionId.slice(0, 6)) void attachVoice(v.sessionId)
  }, [v.sessionId, attachedVoice, attachVoice, s?.status])

  // the session ended elsewhere (another device started a new one) or was erased: stop listening, find the active one
  const over = sh.connection === 'gone' || (s !== null && s.status !== 'active')
  useEffect(() => {
    if (!over) return
    void stopMic().then(onSessionChanged)
  }, [over, stopMic, onSessionChanged])

  // stable cards: a new round never moves the card someone is reading
  const suggestions = s?.suggestions ?? []
  const key = suggestions.map((x) => x.id ?? x.topic).join('|')
  const [shown, setShown] = useState<{ key: string; ids: string[]; fresh: Set<string> }>({ key: '', ids: [], fresh: new Set() })
  if (shown.key !== key) setShown({ key, ...stableCards(shown.ids, suggestions) }) // adjust state when the cards change
  const { ids, fresh } = shown
  const byId = new Map(suggestions.map((x) => [x.id ?? x.topic, x]))
  const cards = ids.map((id) => byId.get(id)).filter(Boolean).map((x) => cardView(x!))
  const [why, setWhy] = useState<CardView | null>(null)
  const [menu, setMenu] = useState(false)

  const listening = v.mic === 'on'
  const partial = [...v.utterances].reverse().find((u) => !u.final)
  const speaking = !!partial?.text
  const silenceMs = !listening || lastSpeechAt === null ? null : speaking ? 0 : now - lastSpeechAt
  const mode = presentation(s?.flow?.state, cards.length, silenceMs)
  const voice = s?.voice
  const enrolled = enrollmentDone(voice)
  const enrolling = voice?.enrollment.enrolling ?? null
  const showEnroll = listening && !!voice?.attached && voice.diarization !== false && enrolled.length < 2
  const topic = s?.context?.current_topic ?? s?.current_topic ?? null
  const recentTopics = (s?.context?.recent_topics ?? []).filter((t) => t !== topic).slice(0, 2)
  const bound = (['A', 'B'] as Speaker[]).filter((sp) => s?.participants?.[sp].kind !== 'none').length
  const generating = s?.generating ?? false
  const guide = phoneGuide({
    live: s?.live_status ?? null, mic: v.mic, connection: sh.connection, voiceAvailable: health?.voice === true,
    enrolled: enrolled.length, diarization: voice?.attached ? voice.diarization ?? null : null, generating, bound,
  })
  const secure = typeof window === 'undefined' || window.isSecureContext
  const lastTurns = (s?.turns ?? []).slice(-2)

  const newSession = async () => {
    setMenu(false)
    if (listening && !window.confirm('지금 듣는 중이에요. 이 대화를 끝내고 새 세션을 시작할까요? (지금까지의 기록은 남아요)')) return
    if (!listening && !window.confirm('새 세션을 시작할까요? 지금 세션은 기록으로 남아요.')) return
    await stopMic()
    await onNewSession()
  }

  if (!s) {
    return (
      <main className="ph" aria-busy="true">
        <div className="skeleton skeleton--title" /><div className="skeleton" /><div className="skeleton" />
        <p className="ph-hint">{sh.connection === 'reconnecting' ? '서버에 다시 연결하는 중이에요…' : '이전 세션을 불러오는 중…'}</p>
      </main>
    )
  }

  return (
    <main className="ph">
      <header className="ph-top">
        <span className={`ph-dot ph-dot--${sh.connection}`} aria-hidden />
        <span className="ph-top__status" aria-live="polite">{LIVE_STATUS_LABEL[s.live_status]} · {CONN[sh.connection]}</span>
        <span className="ph-top__parts">
          {(['A', 'B'] as Speaker[]).map((sp) => {
            const p = s.participants?.[sp]
            return <span key={sp} className={`chip ${p?.kind === 'demo' ? 'chip--demo' : ''}`} title={p?.note}>{sp} {p ? SOURCE_LABEL[p.kind] : '—'}</span>
          })}
        </span>
        <button type="button" className="ph-icon" aria-label="세션 메뉴" aria-expanded={menu} onClick={() => setMenu((m) => !m)}>⋯</button>
      </header>
      {menu && (
        <div className="ph-menu" role="menu">
          <button type="button" role="menuitem" disabled={creating} onClick={() => void newSession()}>새 세션 만들기</button>
          <p className="ph-small">이 세션은 {new Date(s.created_at).toLocaleString('ko-KR')}에 시작했어요. 새로고침해도 그대로예요.</p>
        </div>
      )}

      <p className="ph-guide" role="status">{guide}</p>

      <section className="ph-now" aria-label="현재 대화">
        <span className="ph-small">지금 이야기</span>
        <strong className="ph-topic">{topic ?? '아직 없음'}</strong>
        <span className="ph-context">
          {s.flow && <span className={`chip chip--flow-${s.flow.state}`}>{FLOW_LABEL[s.flow.state]}</span>}
          {recentTopics.map((t) => <span key={t} className="chip">{t}</span>)}
        </span>
      </section>

      {listening && <p className={`ph-partial ${partial?.text ? '' : 'is-empty'}`} aria-live="off">{partial?.text || (lastTurns.length ? '' : '말하면 여기에 글자로 보여요')}</p>}

      <section className={`ph-cards ph-cards--${mode}`} aria-label="추천 주제">
        {cards.length === 0 ? (
          <p className="ph-hint">{s.recommendation?.message ?? '대화가 이어지면 이야깃거리가 여기에 떠요.'}</p>
        ) : (
          <>
            {mode === 'highlight' && <p className="ph-nudge">이런 이야기는 어때요?</p>}
            <ul>
              {cards.map((c) => (
                <li key={c.id ?? c.topic} className={`ph-card ${c.owner ? `ph-card--${c.owner}` : 'ph-card--conv'} ${fresh.has(c.id ?? c.topic) ? 'is-new' : ''}`}>
                  <span className="ph-card__topic">{c.topic}</span>
                  <span className="ph-card__meta">
                    <span className="chip">{c.ownerLabel}</span>
                    {c.sourceKind === 'demo' && <span className="chip chip--demo">DEMO</span>}
                  </span>
                  <button type="button" className="ph-card__why" onClick={() => setWhy(c)} aria-label={`'${c.topic}'를 추천한 이유`}>왜?</button>
                </li>
              ))}
            </ul>
          </>
        )}
      </section>

      {(sh.error || v.error) && (
        <div className="alert" role="alert">
          <span>{sh.error ?? v.error}</span>
          <button type="button" className="alert__close" onClick={() => { sh.dismissError(); v.dismissError() }} aria-label="닫기">×</button>
        </div>
      )}
      {!secure && <p className="ph-error">이 주소에서는 브라우저가 마이크를 막아요. http://localhost 주소(USB adb reverse 또는 SSH 포워딩)로 열어 주세요.</p>}

      {showEnroll && (
        <section className="ph-enroll" aria-label="목소리 등록">
          <p className="ph-small">처음 한 번만: 각자 몇 초씩 말하면 이후 발화는 자동으로 A·B로 구분돼요.</p>
          <div className="ph-seg">
            {(['A', 'B'] as Speaker[]).map((p) => (
              <button key={p} type="button" className={enrolled.includes(p) ? 'is-on' : ''} disabled={!!enrolling || sh.busy} onClick={() => void sh.enroll(p)}>
                {enrolled.includes(p) ? `${p} 등록됨 ✓` : enrolling === p ? `${p} 듣는 중…` : `${p} 목소리 등록`}
              </button>
            ))}
          </div>
          {voice?.enrollment.message && <p className={voice.enrollment.status === 'failed' ? 'ph-error' : 'ph-small'}>{voice.enrollment.message}</p>}
        </section>
      )}

      {lastTurns.length > 0 && (
        <ol className="ph-transcript" aria-label="최근 발화 (자동 전사·자동 화자 구분)">
          {lastTurns.map((t, i) => {
            const l = speakerLabel(t)
            return <li key={t.utterance_id ?? i}><span className={`ph-spk ph-spk--${l.tone}`} title={l.detail}>{l.text}</span> {t.text}</li>
          })}
        </ol>
      )}

      <div className="ph-bar">
        {listening ? (
          <button type="button" className="ph-mic is-on" onClick={() => void v.stopMic()}>❚❚ 일시정지</button>
        ) : (
          <button type="button" className="ph-mic" onClick={() => void v.startMic()}
            disabled={s.status !== 'active' || v.mic === 'starting' || health?.voice !== true || !secure}>
            {s.live_status === 'paused' ? '● 대화 이어가기' : '● 대화 시작'}
          </button>
        )}
      </div>

      {why && <WhySheet c={why} sessionId={sessionId} onClose={() => setWhy(null)} onExplain={() => why.id && void sh.explain(why.id)} />}
    </main>
  )
}

// ---------------------------------------------------------------- app shell

export function PhoneApp({ route, go, health }: { route: TermRoute; go: (h: string) => void; health: Health | null }) {
  const active = useActiveSession()
  const tab = route.tab
  const [historyKey, setHistoryKey] = useState(0)
  const nav = (t: string, id: string | null = null) => go(termHash({ view: 'phone', tab: t, id }))
  return (
    <div className="app app--phone">
      {tab === 'live' && (
        active.state === 'ready' && active.sessionId ? (
          <LiveConversation key={active.sessionId} sessionId={active.sessionId} health={health} creating={active.creating}
            onSessionChanged={() => void active.check()} onNewSession={active.createNew} />
        ) : active.state === 'loading' ? (
          <main className="ph" aria-busy="true"><div className="skeleton skeleton--title" /><p className="ph-hint">세션을 확인하는 중…</p></main>
        ) : (
          <main className="ph ph--center">
            <h1 className="ph-title">{active.state === 'error' ? '서버에 연결할 수 없어요' : '진행 중인 대화가 없어요'}</h1>
            <p className="ph-hint">{active.state === 'error' ? `${active.error ?? ''} 포트 포워딩과 서버를 확인해 주세요.` : '새 세션을 시작하거나, 기록에서 이전 세션을 이어갈 수 있어요.'}</p>
            {active.state === 'error'
              ? <button type="button" className="ph-primary" onClick={() => void active.check()}>다시 시도</button>
              : <button type="button" className="ph-primary" disabled={active.creating} onClick={() => void active.createNew()}>새 세션 만들기</button>}
            <button type="button" className="ph-secondary" onClick={() => nav('history')}>기록 보기</button>
          </main>
        )
      )}
      {tab === 'history' && (
        <main className="ph">
          <h1 className="ph-title">기록</h1>
          {route.id
            ? <SessionDetail id={route.id} viewer="phone" onBack={() => nav('history')} />
            : <SessionList view="phone" refreshKey={historyKey} onOpen={(id) => nav('history', id)}
                onResume={(id) => void active.resume(id).then((ok) => { if (ok) { setHistoryKey((k) => k + 1); nav('live') } })} />}
        </main>
      )}
      {tab === 'profile' && (
        <main className="ph">
          <h1 className="ph-title">내 관심사 확인</h1>
          <ProfileValidation />
        </main>
      )}
      <nav className="tabbar" aria-label="화면">
        {([['live', '대화'], ['history', '기록'], ['profile', '프로필']] as const).map(([t, label]) => (
          <button key={t} type="button" className={tab === t ? 'is-on' : ''} aria-current={tab === t ? 'page' : undefined} onClick={() => nav(t)}>{label}</button>
        ))}
      </nav>
    </div>
  )
}
