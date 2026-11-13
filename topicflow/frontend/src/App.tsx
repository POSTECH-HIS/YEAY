import { lazy, Suspense, useEffect, useState } from 'react'
import { accessToken, api, needsTokenGate, onUnauthorized, type Health } from './api/client'
import { ComparePanel } from './components/ComparePanel'
import { ConversationView } from './components/ConversationView'
import { DebugPanel } from './components/DebugPanel'
import { Header, type View } from './components/Header'
import { CueSimulator } from './components/CueSimulator'
import { LiveVoiceLab } from './components/LiveVoiceLab'
import { ReplayView } from './components/ReplayView'
import { ConditionControl } from './components/ConditionControl'
import { UserModelView } from './components/UserModelView'
import { SearchResults } from './components/SearchResults'
import { TokenGate } from './components/TokenGate'
import { TopicPanel } from './components/TopicPanel'
import { TurnInput } from './components/TurnInput'
import { useConversation } from './hooks/useConversation'
import { OperatorView } from './components/term/OperatorView'
import { PhoneView } from './components/term/PhoneView'
import { parseTermHash, type TermRoute } from './term/model'

// Research-only page: loaded on demand so the chat and Live Voice views do not download it (or its icons).
const ExplorerView = lazy(() => import('./components/explore/ExplorerView').then((m) => ({ default: m.ExplorerView })))
const EvolutionView = lazy(() => import('./components/explore/EvolutionView').then((m) => ({ default: m.EvolutionView })))

const VIEWS: View[] = ['replay', 'voice', 'cue', 'explore', 'evolution', 'profile']

function useHash(): [string, (h: string) => void] {
  const [hash, setHash] = useState(() => window.location.hash)
  useEffect(() => {
    const on = () => setHash(window.location.hash)
    window.addEventListener('hashchange', on)
    return () => window.removeEventListener('hashchange', on)
  }, [])
  const go = (h: string) => {
    if (h === window.location.hash) return
    window.location.hash = h
  }
  return [hash, go]
}

// Term project (CSED404) app: the participant phone and the operator screen. The research tools (chat lab, Live Voice
// Lab, cue experiments, explorers) stay in ResearchApp, unchanged, behind "연구 도구".
function TermApp({ route, go }: { route: TermRoute; go: (h: string) => void }) {
  const [health, setHealth] = useState<Health | null>(null)
  // The term screens had no token form: on a token-protected server a fresh phone browser could never join (401).
  const [rejected, setRejected] = useState(false)
  useEffect(() => {
    api.health().then(setHealth, () => setHealth(null))
  }, [])
  useEffect(() => onUnauthorized(() => setRejected(true)), [])
  // the phone never sees this form: it joins with the 6-digit code instead (D36, PhoneView)
  if (route.view !== 'phone' && needsTokenGate(health?.auth_required, accessToken.get(), rejected)) {
    return (
      <div className="app app--term">
        {/* full reload: every hook (shared session stream, Live Voice) starts again with the new token */}
        <TokenGate rejected={rejected && accessToken.get() !== null} onSaved={() => window.location.reload()} />
      </div>
    )
  }
  if (route.view === 'phone') return <PhoneView sessionId={route.sessionId} speaker={route.speaker} health={health} onRoute={go} />
  return (
    <div className="app app--term">
      <nav className="term-nav" aria-label="화면">
        <strong>TopicFlow · 대화 주제 추천</strong>
        <a href="#operator" aria-current="page">진행 화면</a>
        <a href="#phone">참가자 화면</a>
        <a href="#replay">시나리오 비교</a>
        <a href="#profile">관심사 프로필</a>
        <a href="#chat" className="term-nav__research">연구 도구</a>
        <span className={`status status--${health ? (health.llm === 'ok' ? 'ok' : 'warn') : 'off'}`}>
          <span className="status__dot" aria-hidden />
          {health ? (health.llm === 'ok' ? '모델 연결됨' : '모델 연결 안 됨') : '서버 연결 안 됨'}
        </span>
      </nav>
      <OperatorView sessionId={route.sessionId} health={health} onRoute={go} />
    </div>
  )
}

export default function App() {
  const [hash, go] = useHash()
  // '#live' was the single-phone screen with a manual "나는 A/B" choice; it is replaced by #phone (automatic speakers)
  const route = hash === '' || hash === '#' ? parseTermHash('#operator') : hash === '#live' ? parseTermHash('#phone') : parseTermHash(hash)
  if (route) return <TermApp key={route.view} route={route} go={go} />
  return <ResearchApp key="research" />
}

function ResearchApp() {
  const c = useConversation()
  const { session, health, pendingTurn, busy, error } = c
  const [debugOpen, setDebugOpen] = useState(false)
  const [view, setView] = useState<View>(() => {
    const h = window.location.hash.slice(1) as View
    return VIEWS.includes(h) ? h : 'chat'
  })
  const changeView = (next: View) => {
    setView(next)
    window.history.replaceState(null, '', `#${next}`)
  }
  const generating = busy && pendingTurn !== null
  const debugAvailable = health?.debug === true

  if (c.needsToken) {
    return (
      <div className="app">
        <TokenGate onSaved={() => void c.reload()} />
      </div>
    )
  }

  return (
    <div className="app">
      <Header
        session={session}
        health={health}
        busy={busy}
        debugAvailable={debugAvailable}
        debugOpen={debugOpen}
        onToggleDebug={() => setDebugOpen((v) => !v)}
        onNewSession={() => void c.startNewSession()}
        view={view}
        onViewChange={changeView}
        voiceAvailable={health?.voice === true}
      />

      {error && (
        <div className="alert" role="alert">
          <span>{error}</span>
          <button type="button" className="alert__close" onClick={c.dismissError} aria-label="닫기">
            ×
          </button>
        </div>
      )}

      {view === 'evolution' ? (
        <Suspense fallback={<p className="empty">Conversation Evolution Explorer 불러오는 중…</p>}>
          <EvolutionView />
        </Suspense>
      ) : view === 'explore' ? (
        <Suspense fallback={<p className="empty">Cue Explorer 불러오는 중…</p>}>
          <ExplorerView />
        </Suspense>
      ) : view === 'replay' ? (
        <ReplayView />
      ) : view === 'cue' ? (
        <CueSimulator />
      ) : view === 'voice' ? (
        <LiveVoiceLab onSendToChat={session ? (speaker, text) => c.submitTurn(speaker, text, 'asr') : undefined} canSendToChat={c.canSubmit} />
      ) : view === 'profile' ? (
        <main className="main main--scroll">
          <UserModelView />
        </main>
      ) : (
        <>
          <main className="main">
            <ConversationView turns={session?.turns ?? []} pendingTurn={pendingTurn} />
            <aside className="side">
              {session && (
                <div className="side__bar">
                  <ConditionControl
                    condition={session.condition}
                    profileSpeaker={session.profile_speaker}
                    disabled={busy}
                    profileAvailable={health?.profile_enabled === true}
                    profileName={session.profile_name}
                    onChange={(cond, s) => void c.setCondition(cond, s)}
                  />
                  <button type="button" className="btn btn--ghost btn--small" disabled={busy || session.turns.length < 2} onClick={() => void c.refresh()} title="지금 바로 추천을 새로 만들어요">
                    새 추천
                  </button>
                  {health?.profile_enabled && (
                    <button type="button" className="btn btn--ghost btn--small" disabled={busy || c.comparing || session.turns.length < 2} onClick={() => void c.compare()}>
                      조건 비교
                    </button>
                  )}
                </div>
              )}
              <TopicPanel session={session} generating={generating} onFeedback={(s, a) => s.id && void c.feedback(s.id, a)} />
              <ComparePanel result={c.comparison} loading={c.comparing} debug={debugAvailable && debugOpen} onClose={c.closeComparison} />
              <SearchResults search={session?.search ?? null} searching={c.searching} />
              {debugAvailable && debugOpen && <DebugPanel session={session} />}
            </aside>
          </main>

          <TurnInput disabled={!session} busy={busy} maxChars={health?.limits.max_turn_chars ?? 500} onSubmit={c.submitTurn} />
        </>
      )}
    </div>
  )
}
