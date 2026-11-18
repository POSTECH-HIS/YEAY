// The participants' phone (#phone…): one phone lies between the two people and listens to both. Mobile-first: one
// column, bottom tab bar, safe areas, large touch targets. A phone joins ONE session by scanning the QR code on the
// dashboard (#join=<token> -> a session-bound device token; the token leaves the URL at once) and then only has:
//   대화    that session — start / pause listening, one-time voice enrollment, the current topic and at most three
//           suggestion cards (stable order; "왜?" opens a sheet and asks the dashboard to explain)
//   기록    that session's transcript and recommendations
// No session list, no new session, no profiles, no Interest Map, no operator screens: the server refuses those for a
// phone too (backend app/access.py). Nobody picks a speaker: the server attributes every utterance automatically.
// A reload, a locked screen or a lost connection keeps the same session; a revoked or expired phone scans again.

import { useEffect, useState } from 'react'
import { accessToken, api, deviceToken, errorMessage, type Health, type JoinOut, type Speaker } from '../../api/client'
import { useMobileSession } from '../../hooks/useMobileSession'
import { useLiveVoice } from '../../hooks/useLiveVoice'
import { useSharedSession, type Connection } from '../../hooks/useSharedSession'
import { cardView, deviceLabel, enrollmentDone, LIVE_STATUS_LABEL, phoneGuide, speakerLabel, stableCards, termHash, type CardView, type TermRoute } from '../../term/model'
import { FLOW_LABEL, presentation } from '../../term/presentation'
import { SessionDetail } from './SessionHistory'

const CONN: Record<Connection, string> = { idle: '오프라인', connecting: '연결 중', live: '실시간', reconnecting: '다시 연결 중', gone: '세션 없음' }

// ---------------------------------------------------------------- joining (QR code, or the 6-digit fallback)

const joins = new Map<string, Promise<JoinOut>>() // one request per token, even if a screen mounts twice

async function join(by: { token: string } | { code: string }): Promise<void> {
  const key = 'token' in by ? `t:${by.token}` : `c:${by.code}`
  let attempt = joins.get(key)
  if (!attempt) {
    attempt = api.mobileJoin(by, deviceLabel(navigator.userAgent))
    joins.set(key, attempt)
  }
  const out = await attempt
  if (!accessToken.get() && deviceToken.get()) await api.mobileLeave().catch(() => undefined) // a previous connection ends
  deviceToken.set(out.device_token)
  window.location.reload() // every hook starts again with the new token, on #phone
}

/** Opened from the QR code: the join token is taken out of the address before anything else happens. */
export function JoinScreen({ token }: { token: string }) {
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}#phone`)
    join({ token }).catch((err) => setError(errorMessage(err)))
  }, [token])
  if (error) return <ScanPrompt reason={error} />
  return (
    <main className="ph ph--center" aria-busy="true">
      <h1 className="ph-title">대화에 연결하는 중…</h1>
      <div className="skeleton" />
    </main>
  )
}

/** No access on this phone (never joined, disconnected on the dashboard, expired): scan the QR code again. */
export function ScanPrompt({ reason }: { reason?: string | null }) {
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const byCode = async () => {
    setBusy(true)
    try {
      await join({ code })
    } catch (err) {
      setError(errorMessage(err))
      setBusy(false)
    }
  }
  return (
    <main className="ph ph--center">
      <h1 className="ph-title">노트북 화면의 QR 코드를 스캔하세요</h1>
      {reason && <p className="ph-error" role="alert">{reason}</p>}
      <ol className="ph-steps">
        <li>노트북 대시보드에서 <b>휴대폰 연결</b>을 누르면 QR 코드가 나와요.</li>
        <li>휴대폰 카메라로 QR 코드를 비추고, 뜨는 링크를 여세요.</li>
        <li>바로 대화 화면이 열려요. 주소를 입력할 필요가 없어요.</li>
      </ol>
      <details className="ph-fallback">
        <summary>카메라를 쓸 수 없나요? 6자리 코드로 연결</summary>
        <p className="ph-hint">QR 코드 아래에 보이는 6자리 숫자를 입력하세요.</p>
        <input className="ph-code" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code} placeholder="000000"
          onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))} aria-label="연결 코드" />
        <button type="button" className="ph-primary" disabled={code.length !== 6 || busy} onClick={() => void byCode()}>연결</button>
        {error && <p className="ph-error" role="alert">{error}</p>}
      </details>
    </main>
  )
}

// ---------------------------------------------------------------- "왜?" sheet

function WhySheet({ c, onClose, onExplain }: { c: CardView; onClose: () => void; onExplain: () => void }) {
  const [asked, setAsked] = useState(false)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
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
        {c.owner && !c.redacted && <p className="ph-small">관심사의 근거(YouTube 기록)는 노트북 화면에서만 보여요.</p>}
        <button type="button" className="ph-secondary" disabled={asked} onClick={() => { onExplain(); setAsked(true) }}>
          {asked ? '노트북 화면에 근거 지도를 띄웠어요' : '노트북에서 근거 지도 보기'}
        </button>
        <button type="button" className="ph-link sheet__close" onClick={onClose}>닫기</button>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------- live conversation

function LiveConversation({ sessionId, health, label }: { sessionId: string; health: Health | null; label: string | null }) {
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

  // the session ended on the dashboard or was erased: stop listening (this phone stays on its session's record)
  const over = sh.connection === 'gone' || (s !== null && s.status !== 'active')
  useEffect(() => {
    if (over) void stopMic()
  }, [over, stopMic])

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

  const leave = async () => {
    setMenu(false)
    if (!window.confirm('이 휴대폰의 연결을 끊을까요? 대화 기록은 남고, 다시 쓰려면 QR 코드를 스캔해야 해요.')) return
    await stopMic()
    await api.mobileLeave().catch(() => undefined)
    deviceToken.set(null)
    window.location.reload()
  }

  if (!s) {
    return (
      <main className="ph" aria-busy="true">
        <div className="skeleton skeleton--title" /><div className="skeleton" /><div className="skeleton" />
        <p className="ph-hint">{sh.connection === 'reconnecting' ? '서버에 다시 연결하는 중이에요…' : sh.connection === 'gone' ? '이 세션은 삭제되었어요. 노트북의 QR 코드를 다시 스캔해 주세요.' : '세션을 불러오는 중…'}</p>
      </main>
    )
  }

  return (
    <main className="ph">
      <header className="ph-top">
        <span className={`ph-dot ph-dot--${sh.connection}`} aria-hidden />
        <span className="ph-top__status" aria-live="polite">{LIVE_STATUS_LABEL[s.live_status]} · {CONN[sh.connection]}</span>
        <span className="ph-top__parts" aria-label="개인화 상태">
          {s.condition === 'context_only' ? <span className="chip" title="관심사를 쓰지 않고 대화만으로 추천해요">대화만으로 추천</span>
            : (['A', 'B'] as Speaker[]).map((sp) => {
              const p = s.participants?.[sp]
              const text = !p || p.kind === 'none' ? '관심사 없음' : p.kind === 'demo' ? 'DEMO' : '관심사 사용'
              return <span key={sp} className={`chip ${p?.kind === 'demo' ? 'chip--demo' : p && p.kind !== 'none' ? 'chip--live' : ''}`} title={p?.note}>{sp} {text}</span>
            })}
        </span>
        <button type="button" className="ph-icon" aria-label="세션 메뉴" aria-expanded={menu} onClick={() => setMenu((m) => !m)}>⋯</button>
      </header>
      {menu && (
        <div className="ph-menu" role="menu">
          <p className="ph-small">{label ?? '이 휴대폰'} · 세션 {s.session_id.slice(0, 8)} · {new Date(s.created_at).toLocaleString('ko-KR')} 시작. 새로고침해도 같은 세션이에요.</p>
          <button type="button" role="menuitem" onClick={() => void leave()}>이 휴대폰 연결 끊기</button>
        </div>
      )}
      {over && s.status !== 'active' && <p className="ph-error" role="status">이 대화는 노트북에서 끝났어요. 새 대화에 참여하려면 노트북의 새 QR 코드를 스캔하세요.</p>}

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
      {!secure && <p className="ph-error">이 주소에서는 브라우저가 마이크를 막아요 (https 또는 http://localhost 필요). 노트북의 QR 주소 설정(MOBILE_BASE_URL)을 확인해 주세요.</p>}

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

      {why && <WhySheet c={why} onClose={() => setWhy(null)} onExplain={() => why.id && void sh.explain(why.id)} />}
    </main>
  )
}

// ---------------------------------------------------------------- app shell

export function PhoneApp({ route, go, health }: { route: TermRoute; go: (h: string) => void; health: Health | null }) {
  const m = useMobileSession()
  const tab = route.tab
  const nav = (t: string) => go(termHash({ view: 'phone', tab: t, id: null }))
  return (
    <div className="app app--phone">
      {m.state === 'loading' ? (
        <main className="ph" aria-busy="true"><div className="skeleton skeleton--title" /><p className="ph-hint">연결을 확인하는 중…</p></main>
      ) : m.state === 'error' ? (
        <main className="ph ph--center">
          <h1 className="ph-title">서버에 연결할 수 없어요</h1>
          <p className="ph-hint">{m.error} 휴대폰의 연결(USB adb reverse 또는 네트워크)을 확인해 주세요.</p>
          <button type="button" className="ph-primary" onClick={() => void m.check()}>다시 시도</button>
        </main>
      ) : m.state === 'none' || !m.sessionId ? (
        <ScanPrompt reason={m.me?.role === 'mobile' ? '이 휴대폰은 다시 연결해야 해요.' : null} />
      ) : tab === 'history' ? (
        <main className="ph">
          <h1 className="ph-title">이 대화의 기록</h1>
          <SessionDetail id={m.sessionId} viewer="phone" onBack={() => nav('live')} />
        </main>
      ) : (
        <LiveConversation key={m.sessionId} sessionId={m.sessionId} health={health} label={m.me?.label ?? null} />
      )}
      {m.state === 'ready' && m.sessionId && (
        <nav className="tabbar" aria-label="화면">
          {([['live', '대화'], ['history', '기록']] as const).map(([t, label]) => (
            <button key={t} type="button" className={tab === t ? 'is-on' : ''} aria-current={tab === t ? 'page' : undefined} onClick={() => nav(t)}>{label}</button>
          ))}
        </nav>
      )}
    </div>
  )
}
