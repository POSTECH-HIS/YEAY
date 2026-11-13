// Screen 2 — Live Conversation (mobile-first, Option C: one personal phone). The phone owner's microphone captures
// both people; finals go into the same chat session as the Chat tab (real pipeline). The screen shows only what the
// owner needs mid-conversation: is it listening, the current topic, 1–3 short topics, and a "why" on tap. Suggestions
// stay collapsed while the conversation flows and are highlighted on a lull (backend flow + silence, yeay/view.ts).

import { useEffect, useState } from 'react'
import type { Health, Speaker, Suggestion } from '../api/client'
import type { useConversation } from '../hooks/useConversation'
import { useLiveVoice, type Utterance } from '../hooks/useLiveVoice'
import { ChatForwarder, type ChatSpeaker } from '../voice/chatForwarder'
import { FLOW_LABEL, presentation } from '../yeay/view'

type Conversation = ReturnType<typeof useConversation>

interface Deps {
  submit?: (speaker: Speaker, text: string) => Promise<boolean>
  canSubmit?: () => boolean
  fallback: ChatSpeaker
}

function TopicCard({ s, onDismiss, onUsed }: { s: Suggestion; onDismiss: () => void; onUsed: () => void }) {
  const [open, setOpen] = useState(false)
  return (
    <li className={`lc-card lc-card--${s.source}`}>
      <button type="button" className="lc-card__main" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
        <span className="lc-card__topic">{s.topic}</span>
        <span className={`source source--${s.source}`}>{s.source === 'youtube' ? '내 관심사' : '대화'}</span>
      </button>
      {open && (
        <div className="lc-card__more">
          <p>{s.explanation ?? '지금 대화에서 이어지는 주제예요.'}</p>
          <div className="lc-card__actions">
            <button type="button" className="chip" onClick={onUsed}>이야기했어요</button>
            <button type="button" className="chip" onClick={onDismiss}>숨기기</button>
          </div>
        </div>
      )}
    </li>
  )
}

export function LiveConversation({ c, health }: { c: Conversation; health: Health | null }) {
  const session = c.session
  const [me, setMe] = useState<Speaker>(session?.profile_speaker ?? 'A')
  const [deps] = useState<Deps>(() => ({ fallback: 'B' }))
  useEffect(() => {
    Object.assign(deps, { submit: session ? (sp: Speaker, t: string) => c.submitTurn(sp, t, 'asr') : undefined, canSubmit: c.canSubmit })
  }, [deps, session, c])
  const [forwarder] = useState(
    () => new ChatForwarder({ send: (sp, t) => deps.submit?.(sp, t) ?? Promise.resolve(false), canSend: () => deps.canSubmit?.() ?? false, fallbackSpeaker: () => deps.fallback }),
  )
  const [lastSpeechAt, setLastSpeechAt] = useState<number | null>(null)
  const [now, setNow] = useState(() => Date.now())
  const [hidden, setHidden] = useState<Set<string>>(new Set())
  const [expanded, setExpanded] = useState(false)

  const v = useLiveVoice(
    (u: Utterance) => {
      setLastSpeechAt(Date.now())
      if (u.text) forwarder.add({ key: u.key, text: u.text, speakerId: u.speakerId ?? null, correctedSpeaker: null })
    },
    (u: Utterance) => forwarder.update(u.key, { speakerId: u.speakerId ?? null, correctedSpeaker: u.correctedSpeaker ?? null }),
  )
  const { setLanguage } = v
  useEffect(() => setLanguage('ko'), [setLanguage])
  useEffect(() => {
    if (v.mic !== 'on') return
    const id = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(id)
  }, [v.mic])
  const partial = [...v.utterances].reverse().find((u) => !u.final)
  const speaking = !!partial?.text // an utterance in progress is not silence

  const personal = session?.condition === 'context_youtube'
  const profileOn = health?.profile_enabled === true
  const setPersonal = (on: boolean) => void c.setCondition(on ? 'context_youtube' : 'context_only', me)
  const changeMe = (s: Speaker) => {
    setMe(s)
    if (session) void c.setCondition(session.condition, s)
  }

  const visible = (session?.suggestions ?? []).filter((s) => !(s.id && hidden.has(s.id))).slice(0, 3)
  const silenceMs = v.mic !== 'on' || lastSpeechAt === null ? null : speaking ? 0 : now - lastSpeechAt
  const mode = presentation(session?.flow?.state, visible.length, silenceMs)
  const showCards = mode === 'highlight' || mode === 'normal' || expanded
  const generating = c.busy && c.pendingTurn !== null
  const secure = typeof window === 'undefined' || window.isSecureContext
  const listening = v.mic === 'on'
  const hide = (s: Suggestion) => {
    if (!s.id) return
    setHidden((h) => new Set(h).add(s.id!))
    void c.feedback(s.id, 'dismissed')
  }

  return (
    <main className="lc">
      <section className="lc-status" aria-live="polite">
        <span className={`lc-dot ${listening ? 'is-on' : ''}`} aria-hidden />
        <span>{listening ? '듣는 중' : v.mic === 'starting' || v.conn === 'connecting' ? '연결 중…' : '마이크 꺼짐'}</span>
        <span className="lc-sep">·</span>
        <span>{session ? `발화 ${session.turns.length}` : '세션 없음'}</span>
        {session?.flow && <span className={`lc-flow lc-flow--${session.flow.state}`}>{FLOW_LABEL[session.flow.state]}</span>}
        {generating && <span className="lc-gen">주제 찾는 중…</span>}
      </section>

      {listening && partial?.text && <p className="lc-partial" aria-label="인식 중인 문장">{partial.text}</p>}

      <section className={`lc-topics lc-topics--${mode}`} aria-label="추천 주제">
        <div className="lc-now">
          <span>지금 이야기</span>
          <strong>{session?.current_topic ?? '—'}</strong>
        </div>
        {mode === 'empty' && <p className="lc-hint">{session?.recommendation?.message ?? '대화가 이어지면 이야깃거리가 여기에 떠요.'}</p>}
        {mode === 'quiet' && !expanded && (
          <button type="button" className="lc-peek" onClick={() => setExpanded(true)}>
            대화가 잘 이어지고 있어요 · 이야깃거리 {visible.length}개 보기
          </button>
        )}
        {showCards && visible.length > 0 && (
          <ul className="lc-cards">
            {visible.map((s) => (
              <TopicCard key={s.id ?? s.topic} s={s} onDismiss={() => hide(s)} onUsed={() => s.id && void c.feedback(s.id, 'used')} />
            ))}
          </ul>
        )}
        {mode === 'quiet' && expanded && <button type="button" className="link" onClick={() => setExpanded(false)}>접기</button>}
      </section>

      {(v.error || c.error) && (
        <div className="alert" role="alert">
          <span>{v.error ?? c.error}</span>
          <button type="button" className="alert__close" onClick={() => { v.dismissError(); c.dismissError() }} aria-label="닫기">×</button>
        </div>
      )}
      {!secure && <p className="lc-hint is-error">이 주소에서는 브라우저가 마이크를 막아요. SSH 터널로 http://localhost 주소를 열어 주세요 (README 참고).</p>}
      {health && !health.voice && <p className="lc-hint is-error">서버에서 음성 인식이 꺼져 있어요 (VOICE_ENABLED).</p>}

      <footer className="lc-bar">
        <div className="lc-settings">
          <label title="휴대폰 주인이 대화에서 몇 번째 화자인지 (화자 구분 결과 A/B 중)">
            나는{' '}
            <select value={me} onChange={(e) => changeMe(e.target.value as Speaker)} disabled={c.busy}>
              <option value="A">A</option>
              <option value="B">B</option>
            </select>
          </label>
          <label title={profileOn ? '내 YouTube 관심사를 대화와 연결해 추천 (상대에게는 보이지 않아요)' : '서버에 접근 토큰이 없어 사용자 모델을 쓸 수 없어요'}>
            <input type="checkbox" checked={personal} disabled={!profileOn || c.busy || !session} onChange={(e) => setPersonal(e.target.checked)} /> 내 관심사 사용
          </label>
        </div>
        {listening ? (
          <button type="button" className="lc-mic is-on" onClick={() => void v.stopMic()} aria-label="마이크 끄기">■ 멈추기</button>
        ) : (
          <button type="button" className="lc-mic" onClick={() => void v.startMic()} disabled={!session || v.mic === 'starting' || v.status?.available === false} aria-label="마이크 켜기">
            ● 대화 시작
          </button>
        )}
      </footer>
    </main>
  )
}
