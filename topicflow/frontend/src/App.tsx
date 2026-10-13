import { useState } from 'react'
import { ConversationView } from './components/ConversationView'
import { DebugPanel } from './components/DebugPanel'
import { Header } from './components/Header'
import { TopicPanel } from './components/TopicPanel'
import { TurnInput } from './components/TurnInput'
import { useConversation } from './hooks/useConversation'

export default function App() {
  const { session, health, pendingTurn, busy, error, submitTurn, startNewSession, dismissError } = useConversation()
  const [debugOpen, setDebugOpen] = useState(false)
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
      />

      {error && (
        <div className="alert" role="alert">
          <span>{error}</span>
          <button type="button" className="alert__close" onClick={dismissError} aria-label="닫기">
            ×
          </button>
        </div>
      )}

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
    </div>
  )
}
