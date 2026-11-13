import { useEffect, useState } from 'react'
import { accessToken, api, deviceToken, needsTokenGate, onUnauthorized, type Health } from './api/client'
import { TokenGate } from './components/TokenGate'
import { Dashboard } from './components/term/Dashboard'
import { Pairing, PhoneApp } from './components/term/PhoneApp'
import { parseTermHash } from './term/model'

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

// Two apps on one server: the participants' phone (#phone…) and the MacBook dashboard (#operator…, default).
// The phone authenticates with a device token from a one-time pairing code; the laptop with the access token.
export default function App() {
  const [hash, go] = useHash()
  const route = parseTermHash(hash)
  const [health, setHealth] = useState<Health | null>(null)
  const [rejected, setRejected] = useState(false)
  useEffect(() => {
    api.health().then(setHealth, () => setHealth(null))
  }, [])
  useEffect(() => onUnauthorized(() => setRejected(true)), [])

  if (route.view === 'phone') {
    if (health?.auth_required && (rejected || !(deviceToken.get() ?? accessToken.get()))) {
      return <div className="app app--phone"><Pairing /></div>
    }
    return <PhoneApp key="phone" route={route} go={go} health={health} />
  }

  if (needsTokenGate(health?.auth_required, accessToken.get(), rejected)) {
    return (
      <div className="app app--term">
        {/* full reload: every hook (shared session stream, Live Voice) starts again with the new token */}
        <TokenGate rejected={rejected && accessToken.get() !== null} onSaved={() => window.location.reload()} />
      </div>
    )
  }
  return (
    <div className="app app--term">
      <header className="term-nav">
        <strong>TopicFlow · 대화 주제 추천</strong>
        <span className={`status status--${health ? (health.llm === 'ok' ? 'ok' : 'warn') : 'off'}`}>
          <span className="status__dot" aria-hidden />
          {health ? (health.llm === 'ok' ? '모델 연결됨' : '모델 연결 안 됨') : '서버 연결 안 됨'}
          {health && !health.voice ? ' · 음성 인식 꺼짐' : ''}
        </span>
      </header>
      <Dashboard key="operator" route={route} go={go} health={health} />
    </div>
  )
}
