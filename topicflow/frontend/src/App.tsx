import { useEffect, useState } from 'react'
import { accessToken, api, deviceToken, needsTokenGate, onUnauthorized, type Health } from './api/client'
import { TokenGate } from './components/TokenGate'
import { Dashboard } from './components/term/Dashboard'
import { JoinScreen, PhoneApp, ScanPrompt } from './components/term/PhoneApp'
import { appRole, parseJoinHash, parseTermHash } from './term/model'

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
// The laptop authenticates with the access token (operator). A phone joins one session by scanning the dashboard's QR
// code (#join=<token>) and then has only the phone app: with a phone's device token there is no way to the dashboard
// (and the server refuses its APIs to a phone anyway).
export default function App() {
  const [hash, go] = useHash()
  const route = parseTermHash(hash)
  const join = parseJoinHash(hash)
  const [health, setHealth] = useState<Health | null>(null)
  const [rejected, setRejected] = useState(false)
  useEffect(() => {
    api.health().then(setHealth, () => setHealth(null))
  }, [])
  useEffect(() => onUnauthorized(() => setRejected(true)), [])
  const role = appRole(accessToken.get(), deviceToken.get())

  if (join) return <div className="app app--phone"><JoinScreen token={join} /></div>

  if (role === 'mobile' || (route.view === 'phone' && role === 'none')) {
    if (rejected || role === 'none') {
      if (rejected && role === 'mobile') deviceToken.set(null) // revoked or expired: this token is useless now
      return (
        <div className="app app--phone">
          <ScanPrompt reason={rejected && role === 'mobile' ? '이 휴대폰의 연결이 해제되었거나 만료되었어요. QR 코드를 다시 스캔해 주세요.' : null} />
        </div>
      )
    }
    return <PhoneApp key="phone" route={{ ...route, view: 'phone', tab: route.view === 'phone' ? route.tab : 'live' }} go={go} health={health} />
  }
  if (route.view === 'phone') return <PhoneApp key="phone" route={route} go={go} health={health} /> // operator preview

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
