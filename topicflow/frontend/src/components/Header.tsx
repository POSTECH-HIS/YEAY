import type { Health, Session } from '../api/client'

export type View = 'chat' | 'live' | 'replay' | 'voice' | 'cue' | 'explore' | 'evolution' | 'profile'

interface Props {
  session: Session | null
  health: Health | null
  busy: boolean
  debugAvailable: boolean
  debugOpen: boolean
  onToggleDebug: () => void
  onNewSession: () => void
  view: View
  onViewChange: (view: View) => void
  voiceAvailable: boolean
}

function statusOf(session: Session | null, health: Health | null): { label: string; tone: 'ok' | 'warn' | 'off' } {
  if (!health) return { label: '서버 연결 안 됨', tone: 'off' }
  if (!session) return { label: '세션 없음', tone: 'off' }
  if (health.llm !== 'ok') return { label: `대화 ${session.turns.length} · 모델 연결 안 됨`, tone: 'warn' }
  return { label: `대화 ${session.turns.length} · 추천 준비됨`, tone: 'ok' }
}

export function Header({ session, health, busy, debugAvailable, debugOpen, onToggleDebug, onNewSession, view, onViewChange, voiceAvailable }: Props) {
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
        <a className="btn btn--ghost" href="#operator" title="텀 프로젝트 진행 화면으로">← 진행 화면</a>
        {(voiceAvailable || view === 'live') && (
          <button
            type="button"
            className={`btn btn--ghost ${view === 'live' ? 'is-active' : ''}`}
            onClick={() => onViewChange(view === 'live' ? 'chat' : 'live')}
            aria-pressed={view === 'live'}
            title="휴대폰 마이크로 실제 대화를 듣고 이야깃거리를 보여줘요"
          >
            {view === 'live' ? '대화' : '실시간 대화'}
          </button>
        )}
        <button
          type="button"
          className={`btn btn--ghost ${view === 'replay' ? 'is-active' : ''}`}
          onClick={() => onViewChange(view === 'replay' ? 'chat' : 'replay')}
          aria-pressed={view === 'replay'}
          title="준비된 시나리오를 실제 파이프라인으로 재생해 두 조건을 비교해요"
        >
          {view === 'replay' ? '대화' : '시나리오 비교'}
        </button>
        <button
          type="button"
          className={`btn btn--ghost ${view === 'profile' ? 'is-active' : ''}`}
          onClick={() => onViewChange(view === 'profile' ? 'chat' : 'profile')}
          aria-pressed={view === 'profile'}
        >
          {view === 'profile' ? '대화' : '사용자 모델'}
        </button>
        {(voiceAvailable || view === 'voice') && (
          <button
            type="button"
            className={`btn btn--ghost ${view === 'voice' ? 'is-active' : ''}`}
            onClick={() => onViewChange(view === 'voice' ? 'chat' : 'voice')}
            aria-pressed={view === 'voice'}
          >
            {view === 'voice' ? '대화' : 'Live Voice Lab'}
          </button>
        )}
        <button
          type="button"
          className={`btn btn--ghost ${view === 'cue' ? 'is-active' : ''}`}
          onClick={() => onViewChange(view === 'cue' ? 'chat' : 'cue')}
          aria-pressed={view === 'cue'}
          title="마이크 없이 A/B 텍스트 대화로 대화 단서 엔진을 시험해요"
        >
          {view === 'cue' ? '대화' : 'Cue Simulator'}
        </button>
        <button
          type="button"
          className={`btn btn--ghost ${view === 'explore' ? 'is-active' : ''}`}
          onClick={() => onViewChange(view === 'explore' ? 'chat' : 'explore')}
          aria-pressed={view === 'explore'}
          title="대화 스크립트의 한 시점에서 사회적 제안을 여러 단서 형식으로 비교해요 (연구자용)"
        >
          {view === 'explore' ? '대화' : 'Cue Explorer'}
        </button>
        <button
          type="button"
          className={`btn btn--ghost ${view === 'evolution' ? 'is-active' : ''}`}
          onClick={() => onViewChange(view === 'evolution' ? 'chat' : 'evolution')}
          aria-pressed={view === 'evolution'}
          title="대화가 여러 턴에 걸쳐 어떻게 전개되는지와 적응형 단서를 여러 시각화로 탐색해요 (연구자용)"
        >
          {view === 'evolution' ? '대화' : 'Evolution'}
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
