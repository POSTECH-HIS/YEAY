import { lazy, Suspense, useState } from 'react'
import { ComparePanel } from './components/ComparePanel'
import { ConversationView } from './components/ConversationView'
import { DebugPanel } from './components/DebugPanel'
import { Header, type View } from './components/Header'
import { CueSimulator } from './components/CueSimulator'
import { LiveVoiceLab } from './components/LiveVoiceLab'
import { ModeControl } from './components/ModeControl'
import { ProfileView } from './components/ProfileView'
import { useProfile } from './hooks/useProfile'
import { SearchResults } from './components/SearchResults'
import { TokenGate } from './components/TokenGate'
import { TopicPanel } from './components/TopicPanel'
import { TurnInput } from './components/TurnInput'
import { useConversation } from './hooks/useConversation'

// Research-only page: loaded on demand so the chat and Live Voice views do not download it (or its icons).
const ExplorerView = lazy(() => import('./components/explore/ExplorerView').then((m) => ({ default: m.ExplorerView })))
const EvolutionView = lazy(() => import('./components/explore/EvolutionView').then((m) => ({ default: m.EvolutionView })))

const VIEWS: View[] = ['voice', 'cue', 'explore', 'evolution', 'profile']

export default function App() {
  const c = useConversation()
  const { session, health, pendingTurn, busy, error } = c
  const [debugOpen, setDebugOpen] = useState(false)
  const [view, setView] = useState<View>(() => {
    const h = window.location.hash.slice(1) as View
    return VIEWS.includes(h) ? h : 'chat'
  })
  const changeView = (next: View) => {
    setView(next)
    window.history.replaceState(null, '', next === 'chat' ? '#' : `#${next}`)
  }
  // Reloaded whenever the chat view is shown, so a profile switched on the profile screen is reflected here.
  const { state: profileState } = useProfile(view === 'chat' && health?.profile_enabled === true)
  const activeProfileName = profileState?.profiles.find((p) => p.id === profileState.active_id)?.name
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
      ) : view === 'cue' ? (
        <CueSimulator />
      ) : view === 'voice' ? (
        <LiveVoiceLab onSendToChat={session ? (speaker, text) => c.submitTurn(speaker, text, 'asr') : undefined} canSendToChat={c.canSubmit} />
      ) : view === 'profile' ? (
        <main className="main main--scroll">
          <ProfileView />
        </main>
      ) : (
        <>
          <main className="main">
            <ConversationView turns={session?.turns ?? []} pendingTurn={pendingTurn} />
            <aside className="side">
              {session && (
                <div className="side__bar">
                  <ModeControl
                    mode={session.mode}
                    profileSpeaker={session.profile_speaker}
                    disabled={busy}
                    profileAvailable={health?.profile_enabled === true}
                    profileName={activeProfileName}
                    onChange={(m, s) => void c.setMode(m, s)}
                  />
                  {health?.profile_enabled && (
                    <button type="button" className="btn btn--ghost btn--small" disabled={busy || c.comparing || session.turns.length < 2} onClick={() => void c.compare()}>
                      모드 비교
                    </button>
                  )}
                </div>
              )}
              <TopicPanel session={session} generating={generating} />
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
