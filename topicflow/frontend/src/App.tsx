import { useEffect, useState } from 'react'
import { accessToken, api, needsTokenGate, onUnauthorized, type Health } from './api/client'
import { TokenGate } from './components/TokenGate'
import { UserModelView } from './components/UserModelView'
import { OperatorView } from './components/term/OperatorView'
import { PhoneView } from './components/term/PhoneView'
import { parseTermHash, type TermRoute } from './term/model'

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

// Three screens: the participant phone (#phone), the operator / demo screen on the laptop (#operator, default) and
// the interest profiles (#profile: YouTube account connection, Takeout import, interest editing).
function TermApp({ route, go }: { route: TermRoute; go: (h: string) => void }) {
  const [health, setHealth] = useState<Health | null>(null)
  const [rejected, setRejected] = useState(false)
  useEffect(() => {
    api.health().then(setHealth, () => setHealth(null))
  }, [])
  useEffect(() => onUnauthorized(() => setRejected(true)), [])
  // the phone never sees this form: it joins with the 6-digit code instead (PhoneView, backend chat/phone_pass.py)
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
        <a href="#operator" aria-current={route.view === 'operator' ? 'page' : undefined}>진행 화면</a>
        <a href="#phone">참가자 화면</a>
        <a href="#profile" aria-current={route.view === 'profile' ? 'page' : undefined}>관심사 프로필</a>
        <span className={`status status--${health ? (health.llm === 'ok' ? 'ok' : 'warn') : 'off'}`}>
          <span className="status__dot" aria-hidden />
          {health ? (health.llm === 'ok' ? '모델 연결됨' : '모델 연결 안 됨') : '서버 연결 안 됨'}
        </span>
      </nav>
      {route.view === 'profile' ? (
        <main className="main main--scroll">
          <UserModelView />
        </main>
      ) : (
        <OperatorView sessionId={route.sessionId} health={health} onRoute={go} />
      )}
    </div>
  )
}

export default function App() {
  const [hash, go] = useHash()
  const route = parseTermHash(hash) ?? parseTermHash('#operator')!
  return <TermApp key={route.view} route={route} go={go} />
}
