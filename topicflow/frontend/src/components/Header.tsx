import type { Health, Session } from '../api/client'

interface Props {
  session: Session | null
  health: Health | null
  busy: boolean
  debugAvailable: boolean
  debugOpen: boolean
  onToggleDebug: () => void
  onNewSession: () => void
  view: 'chat' | 'profile'
  onViewChange: (view: 'chat' | 'profile') => void
}

function statusOf(session: Session | null, health: Health | null): { label: string; tone: 'ok' | 'warn' | 'off' } {
  if (!health) return { label: '서버 연결 안 됨', tone: 'off' }
  if (!session) return { label: '세션 없음', tone: 'off' }
  if (health.llm !== 'ok') return { label: `대화 ${session.turns.length} · 모델 연결 안 됨`, tone: 'warn' }
  return { label: `대화 ${session.turns.length} · 추천 준비됨`, tone: 'ok' }
}

export function Header({ session, health, busy, debugAvailable, debugOpen, onToggleDebug, onNewSession, view, onViewChange }: Props) {
  const status = statusOf(session, health)
  const handleNew = () => {
    if (session && session.turns.length > 0 && !window.confirm('현재 대화를 삭제하고 새 대화를 시작할까요?')) return
    onNewSession()
  }
  return (
    <header className="header">
      <div className="header__title">
        <h1>TopicFlow</h1>
        <span className={`status status--${status.tone}`}>
          <span className="status__dot" aria-hidden />
          {status.label}
        </span>
      </div>
      <div className="header__actions">
        <button
          type="button"
          className={`btn btn--ghost ${view === 'profile' ? 'is-active' : ''}`}
          onClick={() => onViewChange(view === 'profile' ? 'chat' : 'profile')}
          aria-pressed={view === 'profile'}
        >
          {view === 'profile' ? '대화' : '프로필'}
        </button>
        {debugAvailable && view === 'chat' && (
          <button type="button" className={`btn btn--ghost ${debugOpen ? 'is-active' : ''}`} onClick={onToggleDebug} aria-pressed={debugOpen}>
            디버그
          </button>
        )}
        {view === 'chat' && (
          <button type="button" className="btn btn--ghost" onClick={handleNew} disabled={busy}>
            새 대화
          </button>
        )}
      </div>
    </header>
  )
}
