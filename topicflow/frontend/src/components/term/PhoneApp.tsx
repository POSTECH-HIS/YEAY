// The participants' phone (#phone…): one phone lies between the two people and listens to both. Mobile-first: one
// column, bottom tab bar, safe areas, large touch targets. A phone joins ONE session by scanning the QR code on the
// dashboard (#join=<token> -> a session-bound device token; the token leaves the URL at once) and then only has:
//   대화    that session — start / pause listening, one-time voice enrollment, the current topic and at most three
//           suggestion cards (stable order; "왜?" opens a sheet with the reason)
//   기록    that session's transcript and recommendations
// No session list, no new session, no profiles, no Interest Map, no operator screens: the server refuses those for a
// phone too (backend app/access.py). Nobody picks a speaker: the server attributes every utterance automatically.
// A reload, a locked screen or a lost connection keeps the same session; a revoked or expired phone scans again.

import { useEffect, useState } from 'react'
import { accessToken, api, deviceToken, errorMessage, type CardFeedback, type Health, type JoinOut, type Speaker } from '../../api/client'
import { useMobileSession } from '../../hooks/useMobileSession'
import { useLiveVoice } from '../../hooks/useLiveVoice'
import { useSharedSession, type Connection } from '../../hooks/useSharedSession'
import { cardView, deviceLabel, enrollmentDone, LIVE_STATUS_LABEL, phoneGuide, speakerLabel, stableCards, termHash, type CardView, type TermRoute } from '../../term/model'
import { FLOW_LABEL, presentation } from '../../term/presentation'
import { SessionDetail } from './SessionHistory'
import { B, Tx } from '../Tx'
import { Why } from './Why'
import { bi, koOf, parts, plain, serverText } from '../../i18n'

const CONN: Record<Connection, string> = {
  idle: bi('오프라인', 'Offline'), connecting: bi('연결 중', 'Connecting'), live: bi('실시간', 'Live'),
  reconnecting: bi('다시 연결 중', 'Reconnecting'), gone: bi('세션 없음', 'No session'),
}

// ---------------------------------------------------------------- joining (QR code, or the 6-digit fallback)

// two-person study: the pair answers per card whether they talked about it (backend chat/study.py)
const FEEDBACK: [CardFeedback, { ko: string; en: string }][] = [
  ['talked', { ko: '이 얘기 했어요', en: 'We talked' }],
  ['skip', { ko: '넘길게요', en: 'Skip' }],
]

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
      <h1 className="ph-title"><B ko="대화에 연결하는 중…" en="Joining…" /></h1>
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
      <h1 className="ph-title"><B ko="노트북 화면의 QR 코드를 스캔하세요" en="Scan the QR code on the laptop" /></h1>
      {reason && <p className="ph-error" role="alert"><Tx>{serverText(reason)}</Tx></p>}
      <ol className="ph-steps">
        <li><B ko={<>노트북 대시보드에서 <b>휴대폰 연결</b>을 누르면 QR 코드가 나와요.</>} en="On the laptop, tap Connect phone to show a QR code." /></li>
        <li><B ko="휴대폰 카메라로 QR 코드를 비추고, 뜨는 링크를 여세요." en="Point the camera at it and open the link." /></li>
        <li><B ko="바로 대화 화면이 열려요. 주소를 입력할 필요가 없어요." en="The talk screen opens. No address to type." /></li>
      </ol>
      <details className="ph-fallback">
        <summary><B ko="카메라를 쓸 수 없나요? 6자리 코드로 연결" en="No camera? Use the 6-digit code" inline /></summary>
        <p className="ph-hint"><B ko="QR 코드 아래에 보이는 6자리 숫자를 입력하세요." en="Enter the 6 digits under the QR code." /></p>
        <input className="ph-code" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code} placeholder="000000"
          onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))} aria-label={plain(bi('연결 코드', 'Join code'))} />
        <button type="button" className="ph-primary" disabled={code.length !== 6 || busy} onClick={() => void byCode()}><B ko="연결" en="Connect" /></button>
        {error && <p className="ph-error" role="alert"><Tx>{serverText(error)}</Tx></p>}
      </details>
    </main>
  )
}

// ---------------------------------------------------------------- "왜?" sheet

function WhySheet({ c, onClose }: { c: CardView; onClose: () => void }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  return (
    <div className="sheet" role="dialog" aria-modal="true" aria-label={plain(bi(`왜 '${c.topic}'?`, `Why '${c.topic}'?`))}>
      <button type="button" className="sheet__backdrop" aria-label={plain(bi('닫기', 'Close'))} onClick={onClose} />
      <div className="sheet__panel">
        <div className="sheet__grip" aria-hidden />
        <h2 className="sheet__title">{c.topic}</h2>
        <p className="sheet__lead"><Tx>{c.explanation}</Tx></p>
        <Why why={c.why} />
        {c.partner && <p className="ph-partner"><Tx>{c.partner}</Tx></p>}
        {c.turns.length > 0 && (
          <>
            <h3 className="sheet__h"><B ko="대화에서" en="From the talk" /></h3>
            <ul className="ph-quotes">{c.turns.map((t) => <li key={t.n}><b>{t.speaker}</b> {t.text}</li>)}</ul>
          </>
        )}
        {c.owner && !c.redacted && <p className="ph-small"><B ko="관심사의 근거(YouTube 기록)는 노트북 화면에서만 보여요." en="Interest evidence (YouTube) shows on the laptop only." /></p>}
        <button type="button" className="ph-link sheet__close" onClick={onClose}><B ko="닫기" en="Close" /></button>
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
    if (!window.confirm(plain(bi('이 휴대폰의 연결을 끊을까요? 대화 기록은 남고, 다시 쓰려면 QR 코드를 스캔해야 해요.', 'Disconnect this phone? The history stays; scan the QR code to use it again.')))) return
    await stopMic()
    await api.mobileLeave().catch(() => undefined)
    deviceToken.set(null)
    window.location.reload()
  }

  if (!s) {
    return (
      <main className="ph" aria-busy="true">
        <div className="skeleton skeleton--title" /><div className="skeleton" /><div className="skeleton" />
        <p className="ph-hint"><Tx>{sh.connection === 'reconnecting' ? bi('서버에 다시 연결하는 중이에요…', 'Reconnecting…')
          : sh.connection === 'gone' ? bi('이 세션은 삭제되었어요. 노트북의 QR 코드를 다시 스캔해 주세요.', 'This session was deleted. Scan the laptop’s QR code again.')
            : bi('세션을 불러오는 중…', 'Loading session…')}</Tx></p>
      </main>
    )
  }

  return (
    <main className="ph">
      <header className="ph-top">
        <span className={`ph-dot ph-dot--${sh.connection}`} aria-hidden />
        <span className="ph-top__status" aria-live="polite"><Tx inline>{bi(`${koOf(LIVE_STATUS_LABEL[s.live_status])} · ${koOf(CONN[sh.connection])}`, `${parts(LIVE_STATUS_LABEL[s.live_status]).en} · ${parts(CONN[sh.connection]).en}`)}</Tx></span>
        <span className="ph-top__parts" aria-label={plain(bi('개인화 상태', 'Personalisation'))}>
          {s.condition === 'context_only' ? <span className="chip" title={plain(bi('관심사를 쓰지 않고 대화만으로 추천해요', 'Suggests from the talk only, without interests'))}><B ko="대화만으로 추천" en="Talk only" inline /></span>
            : (['A', 'B'] as Speaker[]).map((sp) => {
              const p = s.participants?.[sp]
              const text = !p || p.kind === 'none' ? bi('관심사 없음', 'no interests') : bi('관심사 사용', 'interests')
              return <span key={sp} className={`chip ${p && p.kind !== 'none' ? 'chip--live' : ''}`} title={p?.note ? plain(serverText(p.note)) : undefined}>{sp} <Tx inline>{text}</Tx></span>
            })}
        </span>
        <button type="button" className="ph-icon" aria-label={plain(bi('세션 메뉴', 'Session menu'))} aria-expanded={menu} onClick={() => setMenu((m) => !m)}>⋯</button>
      </header>
      {menu && (
        <div className="ph-menu" role="menu">
          <p className="ph-small">{label ?? <B ko="이 휴대폰" en="This phone" inline />} · <Tx>{bi(
            `세션 ${s.session_id.slice(0, 8)} · ${new Date(s.created_at).toLocaleString('ko-KR')} 시작. 새로고침해도 같은 세션이에요.`,
            `Session ${s.session_id.slice(0, 8)}. Reloading keeps the same session.`,
          )}</Tx></p>
          <button type="button" role="menuitem" onClick={() => void leave()}><B ko="이 휴대폰 연결 끊기" en="Disconnect this phone" /></button>
        </div>
      )}
      {over && s.status !== 'active' && <p className="ph-error" role="status"><B ko="이 대화는 노트북에서 끝났어요. 새 대화에 참여하려면 노트북의 새 QR 코드를 스캔하세요." en="Ended on the laptop. Scan its new QR code to join a new talk." /></p>}

      <p className="ph-guide" role="status"><Tx>{guide}</Tx></p>

      <section className="ph-now" aria-label={plain(bi('현재 대화', 'Current talk'))}>
        <span className="ph-small"><B ko="지금 이야기" en="Current topic" inline /></span>
        <strong className="ph-topic">{topic ?? <Tx>{bi('아직 없음', 'None yet')}</Tx>}</strong>
        <span className="ph-context">
          {s.flow && <span className={`chip chip--flow-${s.flow.state}`}><Tx inline>{FLOW_LABEL[s.flow.state]}</Tx></span>}
          {recentTopics.map((t) => <span key={t} className="chip">{t}</span>)}
        </span>
      </section>

      {listening && <p className={`ph-partial ${partial?.text ? '' : 'is-empty'}`} aria-live="off">{partial?.text || (lastTurns.length ? '' : <Tx>{bi('말하면 여기에 글자로 보여요', 'Speech shows here as text')}</Tx>)}</p>}

      <section className={`ph-cards ph-cards--${mode}`} aria-label={plain(bi('추천 주제', 'Suggested topics'))}>
        {cards.length === 0 ? (
          <p className="ph-hint"><Tx>{s.recommendation?.message ? serverText(s.recommendation.message) : bi('대화가 이어지면 이야깃거리가 여기에 떠요.', 'Topics appear here as you talk.')}</Tx></p>
        ) : (
          <>
            {mode === 'highlight' && <p className="ph-nudge"><B ko="이런 이야기는 어때요?" en="How about these?" /></p>}
            <ul>
              {cards.map((c) => (
                <li key={c.id ?? c.topic} className={`ph-card ${c.owner ? `ph-card--${c.owner}` : 'ph-card--conv'} ${fresh.has(c.id ?? c.topic) ? 'is-new' : ''}`}>
                  <span className="ph-card__topic">{c.topic}</span>
                  <span className="ph-card__meta">
                    <span className="chip"><Tx inline>{c.ownerLabel}</Tx></span>
                  </span>
                  <button type="button" className="ph-card__why" onClick={() => setWhy(c)} aria-label={plain(bi(`'${c.topic}'를 추천한 이유`, `Why '${c.topic}'`))}><B ko="왜?" en="Why?" /></button>
                  {c.id && s.status === 'active' && (
                    <span className="ph-card__answer" role="group" aria-label={plain(bi(`'${c.topic}'에 대한 답`, `Answer for '${c.topic}'`))}>
                      {FEEDBACK.map(([value, label]) => (
                        <button key={value} type="button" className={c.feedback === value ? 'is-on' : ''} aria-pressed={c.feedback === value}
                          disabled={sh.busy} onClick={() => void sh.feedback(c.id!, c.feedback === value ? null : value)}><B ko={label.ko} en={label.en} inline /></button>
                      ))}
                    </span>
                  )}
                </li>
              ))}
            </ul>
          </>
        )}
      </section>

      {(sh.error || v.error) && (
        <div className="alert" role="alert">
          <span><Tx>{serverText(sh.error ?? v.error)}</Tx></span>
          <button type="button" className="alert__close" onClick={() => { sh.dismissError(); v.dismissError() }} aria-label={plain(bi('닫기', 'Close'))}>×</button>
        </div>
      )}
      {!secure && <p className="ph-error"><B ko="이 주소에서는 브라우저가 마이크를 막아요 (https 또는 http://localhost 필요). 노트북의 QR 주소 설정(MOBILE_BASE_URL)을 확인해 주세요." en="The browser blocks the mic here (needs https or http://localhost). Check MOBILE_BASE_URL on the laptop." /></p>}

      {showEnroll && (
        <section className="ph-enroll" aria-label={plain(bi('목소리 등록', 'Voice enrolment'))}>
          <p className="ph-small"><B ko="처음 한 번만: 각자 몇 초씩 말하면 이후 발화는 자동으로 A·B로 구분돼요." en="Once: each speaks a few seconds, then turns are split into A·B." /></p>
          <div className="ph-seg">
            {(['A', 'B'] as Speaker[]).map((p) => (
              <button key={p} type="button" className={enrolled.includes(p) ? 'is-on' : ''} disabled={!!enrolling || sh.busy} onClick={() => void sh.enroll(p)}>
                <Tx>{enrolled.includes(p) ? bi(`${p} 등록됨 ✓`, `${p} enrolled ✓`) : enrolling === p ? bi(`${p} 듣는 중…`, `${p} listening…`) : bi(`${p} 목소리 등록`, `Enrol ${p}`)}</Tx>
              </button>
            ))}
          </div>
          {voice?.enrollment.message && <p className={voice.enrollment.status === 'failed' ? 'ph-error' : 'ph-small'}><Tx>{serverText(voice.enrollment.message)}</Tx></p>}
        </section>
      )}

      {lastTurns.length > 0 && (
        <ol className="ph-transcript" aria-label={plain(bi('최근 발화 (자동 전사·자동 화자 구분)', 'Recent turns (auto transcript & speakers)'))}>
          {lastTurns.map((t, i) => {
            const l = speakerLabel(t)
            return <li key={t.utterance_id ?? i}><span className={`ph-spk ph-spk--${l.tone}`} title={plain(l.detail)}><Tx inline>{l.text}</Tx></span> {t.text}</li>
          })}
        </ol>
      )}

      <div className="ph-bar">
        {listening ? (
          <button type="button" className="ph-mic is-on" onClick={() => void v.stopMic()}>❚❚ <B ko="일시정지" en="Pause" inline /></button>
        ) : (
          <button type="button" className="ph-mic" onClick={() => void v.startMic()}
            disabled={s.status !== 'active' || v.mic === 'starting' || health?.voice !== true || !secure}>
            ● {s.live_status === 'paused' ? <B ko="대화 이어가기" en="Resume talking" inline /> : <B ko="대화 시작" en="Start talking" inline />}
          </button>
        )}
      </div>

      {why && <WhySheet c={why} onClose={() => setWhy(null)} />}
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
        <main className="ph" aria-busy="true"><div className="skeleton skeleton--title" /><p className="ph-hint"><B ko="연결을 확인하는 중…" en="Checking connection…" /></p></main>
      ) : m.state === 'error' ? (
        <main className="ph ph--center">
          <h1 className="ph-title"><B ko="서버에 연결할 수 없어요" en="Can’t reach the server" /></h1>
          <p className="ph-hint"><Tx>{serverText(m.error)}</Tx> <B ko="휴대폰의 연결(USB adb reverse 또는 네트워크)을 확인해 주세요." en="Check the phone’s link (USB adb reverse or network)." /></p>
          <button type="button" className="ph-primary" onClick={() => void m.check()}><B ko="다시 시도" en="Try again" /></button>
        </main>
      ) : m.state === 'none' || !m.sessionId ? (
        <ScanPrompt reason={m.me?.role === 'mobile' ? bi('이 휴대폰은 다시 연결해야 해요.', 'This phone needs to reconnect.') : null} />
      ) : tab === 'history' ? (
        <main className="ph">
          <h1 className="ph-title"><B ko="이 대화의 기록" en="This talk’s history" /></h1>
          <SessionDetail id={m.sessionId} viewer="phone" onBack={() => nav('live')} />
        </main>
      ) : (
        <LiveConversation key={m.sessionId} sessionId={m.sessionId} health={health} label={m.me?.label ?? null} />
      )}
      {m.state === 'ready' && m.sessionId && (
        <nav className="tabbar" aria-label={plain(bi('화면', 'Screens'))}>
          {([['live', '대화', 'Talk'], ['history', '기록', 'History']] as const).map(([t, ko, en]) => (
            <button key={t} type="button" className={tab === t ? 'is-on' : ''} aria-current={tab === t ? 'page' : undefined} onClick={() => nav(t)}><B ko={ko} en={en} /></button>
          ))}
        </nav>
      )}
    </div>
  )
}
