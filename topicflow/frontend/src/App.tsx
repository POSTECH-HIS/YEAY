import { lazy, Suspense, useState } from 'react'
import { ConversationView } from './components/ConversationView'
import { DebugPanel } from './components/DebugPanel'
import { Header } from './components/Header'
import { CueSimulator } from './components/CueSimulator'
import { LiveVoiceLab } from './components/LiveVoiceLab'
import { TopicPanel } from './components/TopicPanel'
import { TurnInput } from './components/TurnInput'
import { useConversation } from './hooks/useConversation'

// Research-only page: loaded on demand so the chat and Live Voice views do not download it (or its icons).
const ExplorerView = lazy(() => import('./components/explore/ExplorerView').then((m) => ({ default: m.ExplorerView })))
const EvolutionView = lazy(() => import('./components/explore/EvolutionView').then((m) => ({ default: m.EvolutionView })))

export default function App() {
  const { session, health, pendingTurn, busy, error, submitTurn, canSubmit, startNewSession, dismissError } = useConversation()
  const [debugOpen, setDebugOpen] = useState(false)
  type View = 'chat' | 'voice' | 'cue' | 'explore' | 'evolution'
  const [view, setView] = useState<View>(() => {
    const h = window.location.hash.slice(1)
    return h === 'voice' || h === 'cue' || h === 'explore' || h === 'evolution' ? h : 'chat'
  })
  const changeView = (next: View) => {
    setView(next)
    window.history.replaceState(null, '', next === 'chat' ? '#' : `#${next}`)
  }
  const generating = busy && pendingTurn !== null
  const debugAvailable = health?.debug === true

  return (
    <div className="app">
      <Header
        session={session}
        health={health}
        busy={busy}
        debugAvailable={debugAvailable}
        debugOpen={debugOpen}
        onToggleDebug={() => setDebugOpen((v) => !v)}
        onNewSession={() => void startNewSession()}
        view={view}
        onViewChange={changeView}
        voiceAvailable={health?.voice === true}
      />

      {error && (
        <div className="alert" role="alert">
          <span>{error}</span>
          <button type="button" className="alert__close" onClick={dismissError} aria-label="닫기">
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
      ) : view === 'cue' ? (
        <CueSimulator />
      ) : view === 'voice' ? (
        <LiveVoiceLab onSendToChat={session ? (speaker, text) => submitTurn(speaker, text, 'asr') : undefined} canSendToChat={canSubmit} />
      ) : (
        <>
          <main className="main">
            <ConversationView turns={session?.turns ?? []} pendingTurn={pendingTurn} />
            <aside className="side">
              <TopicPanel session={session} generating={generating} />
              {debugAvailable && debugOpen && <DebugPanel session={session} />}
            </aside>
          </main>

          <TurnInput
            disabled={!session}
            busy={busy}
            maxChars={health?.limits.max_turn_chars ?? 500}
            onSubmit={submitTurn}
          />
        </>
      )}
    </div>
  )
}
