// Participant phone view (#phone/<session>/<A|B>). Mobile-first: one column, large touch targets, safe areas.
// Shows only what a participant needs mid-conversation: connection, current topic, 1–3 cards with "why", and one
// "start" button. The phone's microphone streams to Live Voice; the server attributes every utterance to a speaker
// automatically (diarization + one-time voice enrollment, backend chat/voice_bridge.py). Nobody picks a speaker per turn.

import { useEffect, useState } from 'react'
import { api, errorMessage, onUnauthorized, phonePass, type Health, type Speaker, type SuggestionEvidence } from '../../api/client'
import { useLiveVoice } from '../../hooks/useLiveVoice'
import { useSharedSession, type Connection } from '../../hooks/useSharedSession'
import { FLOW_LABEL, presentation } from '../../term/presentation'
import { cardView, enrollmentDone, SOURCE_LABEL, speakerLabel, termHash, type CardView } from '../../term/model'

const CONN_LABEL: Record<Connection, string> = { idle: '연결 안 됨', connecting: '연결 중…', live: '실시간 연결됨', reconnecting: '다시 연결 중…', ended: '세션 종료' }
const RECORD_LABEL: Record<string, string> = {
  watch_history: '시청 기록', search_history: '검색 기록', subscription: '구독', liked_video: '좋아요', playlist_item: '재생목록', user_provided: '직접 입력',
}

function Join({ onJoined, notice }: { onJoined: (id: string, me: Speaker) => void; notice: string | null }) {
  const [code, setCode] = useState('')
  const [me, setMe] = useState<Speaker>('A')
  const [error, setError] = useState<string | null>(notice)
  const [busy, setBusy] = useState(false)
  const join = async () => {
    setBusy(true)
    try {
      // the code is the phone's only credential: the server answers with a pass for this session and participant
      const out = await api.sharedJoin(code, me)
      phonePass.set(out.phone_token ?? null)
      onJoined(out.session_id, me)
    } catch (err) {
      setError(errorMessage(err).replace('세션이 만료되었어요. 새 대화를 시작해 주세요.', '코드에 맞는 세션이 없어요.'))
    } finally {
      setBusy(false)
    }
  }
  return (
    <main className="ph ph--join">
      <h1 className="ph-title">대화 참여</h1>
      <p className="ph-hint">진행 화면(노트북)에 보이는 6자리 코드를 입력하세요.</p>
      <input className="ph-code" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code} placeholder="000000"
        onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))} aria-label="참여 코드" />
      <div className="ph-seg" role="group" aria-label="나는">
        {(['A', 'B'] as Speaker[]).map((s) => (
          <button key={s} type="button" className={me === s ? 'is-on' : ''} onClick={() => setMe(s)}>나는 {s}</button>
        ))}
      </div>
      <button type="button" className="ph-primary" disabled={code.length !== 6 || busy} onClick={() => void join()}>참여하기</button>
      {error && <p className="ph-error" role="alert">{error}</p>}
    </main>
  )
}

function Card({ c, sessionId, me }: { c: CardView; sessionId: string; me: Speaker }) {
  const [open, setOpen] = useState(false)
  const [ev, setEv] = useState<SuggestionEvidence | null>(null)
  const [evError, setEvError] = useState<string | null>(null)
  const loadEvidence = async () => {
    if (!c.id) return
    try {
      setEv(await api.sharedEvidence(sessionId, c.id, me))
    } catch (err) {
      setEvError(errorMessage(err))
    }
  }
  return (
    <li className={`ph-card ${c.owner ? `ph-card--${c.owner === me ? 'mine' : 'partner'}` : 'ph-card--conv'}`}>
      <button type="button" className="ph-card__main" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
        <span className="ph-card__topic">{c.topic}</span>
        <span className="ph-card__meta">
          <span className="ph-badge">{c.ownerLabel}</span>
          {c.sourceKind === 'demo' && <span className="ph-badge ph-badge--demo">DEMO</span>}
        </span>
      </button>
      {open && (
        <div className="ph-card__why">
          <p>{c.explanation}</p>
          {c.partner && <p className="ph-partner">{c.partner}</p>}
          {c.turns.length > 0 && (
            <ul className="ph-quotes" aria-label="대화 근거">
              {c.turns.map((t) => <li key={t.n}><b>{t.speaker}</b> {t.text}</li>)}
            </ul>
          )}
          {c.owner === me && !ev && <button type="button" className="ph-link" onClick={() => void loadEvidence()}>근거가 된 YouTube 기록 보기</button>}
          {ev && (
            <div className="ph-evidence">
              <p className="ph-small">{ev.note}{ev.evidence_total ? ` · 전체 ${ev.evidence_total}개 중 ${ev.records.length}개` : ''}</p>
              <ul>{ev.records.map((r, i) => <li key={i}><span className="ph-badge">{RECORD_LABEL[r.source_type] ?? r.source_type}</span> {r.title}{r.channel ? ` · ${r.channel}` : ''}</li>)}</ul>
            </div>
          )}
          {evError && <p className="ph-error">{evError}</p>}
        </div>
      )}
    </li>
  )
}

export function PhoneView({ sessionId, speaker, health, onRoute }: {
  sessionId: string | null; speaker: Speaker | null; health: Health | null; onRoute: (hash: string) => void
}) {
  const me: Speaker = speaker ?? 'A'
  const sh = useSharedSession(sessionId, me)
  const s = sh.session
  const [lastSpeechAt, setLastSpeechAt] = useState<number | null>(null)
  const [now, setNow] = useState(() => Date.now())
  const v = useLiveVoice(() => setLastSpeechAt(Date.now())) // turns are added server-side
  const { setLanguage } = v
  useEffect(() => setLanguage('ko'), [setLanguage])
  useEffect(() => {
    if (v.mic !== 'on') return
    const id = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(id)
  }, [v.mic])
  // link this phone's voice session to the shared session once it is ready (and again after a reconnect)
  const { attachVoice } = sh
  // pass refused (server restarted, session ended, or a link for another session): back to the code screen
  const [joinNotice, setJoinNotice] = useState<string | null>(null)
  useEffect(() => {
    if (!sessionId) return // the code screen itself (e.g. the voice status check before joining) is not a lost pass
    return onUnauthorized(() => {
      phonePass.set(null)
      setJoinNotice('연결이 끊겼어요. 진행 화면의 6자리 참여 코드를 다시 입력해 주세요.')
      onRoute('#phone')
    })
  }, [sessionId, onRoute])
  // the operator ended the session: stop the microphone (its turns would go nowhere) and return to the code screen
  const { stopMic } = v
  const ended = sh.connection === 'ended'
  useEffect(() => {
    if (!ended) return
    phonePass.set(null)
    void stopMic().then(() => {
      setJoinNotice('세션이 끝났어요. 새 대화는 진행 화면의 새 참여 코드로 들어와 주세요.')
      onRoute('#phone')
    })
  }, [ended, stopMic, onRoute])
  const attachedVoice = s?.voice?.attached ? s.voice.voice_session : null
  useEffect(() => {
    if (sessionId && v.sessionId && attachedVoice !== v.sessionId.slice(0, 6)) void attachVoice(v.sessionId)
  }, [sessionId, v.sessionId, attachedVoice, attachVoice])

  if (!sessionId) return <Join notice={joinNotice} onJoined={(id, who) => { setJoinNotice(null); onRoute(termHash({ view: 'phone', sessionId: id, speaker: who })) }} />

  const listening = v.mic === 'on'
  const partial = [...v.utterances].reverse().find((u) => !u.final)
  const speaking = !!partial?.text
  const cards = (s?.suggestions ?? []).slice(0, 3).map((x) => cardView(x, me))
  const silenceMs = !listening || lastSpeechAt === null ? null : speaking ? 0 : now - lastSpeechAt
  const mode = presentation(s?.flow?.state, cards.length, silenceMs)
  const mine = s?.participants?.[me]
  const secure = typeof window === 'undefined' || window.isSecureContext
  const topic = s?.context?.current_topic ?? s?.current_topic ?? null
  const voice = s?.voice
  const enrolled = enrollmentDone(voice)
  const enrolling = voice?.enrollment.enrolling ?? null
  const showEnroll = listening && !!voice?.attached && voice.diarization !== false && enrolled.length < 2
  const recent = (s?.turns ?? []).slice(-3)

  return (
    <main className="ph">
      <header className="ph-top" aria-live="polite">
        <span className={`ph-dot ph-dot--${sh.connection}`} aria-hidden />
        <span>{CONN_LABEL[sh.connection]}</span>
        <span className="ph-me">나는 {me}</span>
        <span className={`ph-badge ${mine?.kind === 'demo' ? 'ph-badge--demo' : ''}`} title={mine?.note}>
          내 관심사: {mine ? SOURCE_LABEL[mine.kind] : '—'}
        </span>
      </header>

      <section className="ph-now">
        <span className="ph-small">지금 이야기</span>
        <strong className="ph-topic">{topic ?? '—'}</strong>
        {s?.flow && <span className={`lc-flow lc-flow--${s.flow.state}`}>{FLOW_LABEL[s.flow.state]}</span>}
      </section>

      {listening && partial?.text && <p className="ph-partial">{partial.text}</p>}

      <section className={`ph-cards ph-cards--${mode}`} aria-label="추천 주제">
        {cards.length === 0 && <p className="ph-hint">{s?.recommendation?.message ?? '대화가 이어지면 이야깃거리가 여기에 떠요.'}</p>}
        {mode === 'highlight' && cards.length > 0 && <p className="ph-nudge">이런 이야기는 어때요?</p>}
        <ul>{cards.map((c) => <Card key={c.id ?? c.topic} c={c} sessionId={sessionId} me={me} />)}</ul>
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
          <p className="ph-small">처음 한 번만: 각자 몇 초씩 말하면 이후 발화는 자동으로 A·B로 구분돼요. 등록 전에는 “화자 1·2”로만 표시돼요.</p>
          <div className="ph-seg">
            {(['A', 'B'] as Speaker[]).map((p) => (
              <button key={p} type="button" className={enrolled.includes(p) ? 'is-on' : ''} disabled={!!enrolling || sh.busy}
                onClick={() => void sh.enroll(p)}>
                {enrolled.includes(p) ? `${p} 등록됨 ✓` : enrolling === p ? `${p} 듣는 중…` : `${p} 목소리 등록`}
              </button>
            ))}
          </div>
          {voice?.enrollment.message && <p className={voice.enrollment.status === 'failed' ? 'ph-error' : 'ph-small'}>{voice.enrollment.message}</p>}
        </section>
      )}

      {recent.length > 0 && (
        <ol className="ph-transcript" aria-label="최근 발화 (자동 전사·자동 화자 구분)">
          {recent.map((t, i) => {
            const l = speakerLabel(t)
            return <li key={t.utterance_id ?? i}><span className={`ph-spk ph-spk--${l.tone}`} title={l.detail}>{l.text}</span> {t.text}</li>
          })}
        </ol>
      )}

      <footer className="ph-bar">
        {listening ? (
          <button type="button" className="ph-mic is-on" onClick={() => void v.stopMic()}>■ 대화 멈추기</button>
        ) : (
          <button type="button" className="ph-mic" onClick={() => void v.startMic()}
            disabled={sh.connection === 'ended' || v.mic === 'starting' || health?.voice !== true}>● 대화 시작</button>
        )}
        {health && !health.voice && <p className="ph-small">서버 음성 인식이 꺼져 있어요.</p>}
        {voice?.attached && voice.diarization === false && <p className="ph-small">자동 화자 구분을 쓸 수 없어 모든 발화가 “확인 불가”로 표시돼요.</p>}
      </footer>
    </main>
  )
}
