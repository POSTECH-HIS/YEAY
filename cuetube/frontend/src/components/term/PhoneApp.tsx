// The participants' phone (#phone…): one phone lies between the two people and listens to both. Mobile-first: one
// column, bottom tab bar, safe areas, large touch targets. A phone joins ONE session by scanning the QR code on the
// dashboard (#join=<token> -> a session-bound device token; the token leaves the URL at once) and then only has:
//   대화    that session — start / pause listening, one-time voice enrollment, the current topic and at most three
//           suggestion cards (stable order; "왜?" opens a sheet with the reason)
//   기록    that session's transcript and recommendations
// No session list, no new session, no profiles, no Interest Map, no operator screens: the server refuses those for a
// phone too (backend app/access.py). Nobody picks a speaker: the server attributes every utterance automatically.
// A reload, a locked screen or a lost connection keeps the same session; a revoked or expired phone scans again.

import type { Health } from '../../api/client'
import { useMobileSession } from '../../hooks/useMobileSession'
import { termHash, type TermRoute } from '../../term/model'
import { SessionDetail } from './SessionHistory'
import { B, Tx } from '../Tx'
import { bi, plain, serverText } from '../../i18n'
import { ScanPrompt } from './PhoneJoin'
import { LiveConversation } from './PhoneLive'

// ---------------------------------------------------------------- app shell

export function PhoneApp({ route, go, health }: { route: TermRoute; go: (h: string) => void; health: Health | null }) {
  const m = useMobileSession()
  const tab = route.tab
  const nav = (t: string) => go(termHash({ view: 'phone', tab: t, id: null }))
  return (
    <div className="app app--phone">
      {m.state === 'loading' ? (
        <main className="ph" aria-busy="true"><div className="skeleton skeleton--title" /><p className="ph-hint"><B ko="연결을 확인하는 중…" en="Checking connection…" /></p></main>
      ) : m.state === 'error' ? (
        <main className="ph ph--center">
          <h1 className="ph-title"><B ko="서버에 연결할 수 없어요" en="Can’t reach the server" /></h1>
          <p className="ph-hint"><Tx>{serverText(m.error)}</Tx> <B ko="휴대폰의 연결(USB adb reverse 또는 네트워크)을 확인해 주세요." en="Check the phone’s link (USB adb reverse or network)." /></p>
          <button type="button" className="ph-primary" onClick={() => void m.check()}><B ko="다시 시도" en="Try again" /></button>
        </main>
      ) : m.state === 'none' || !m.sessionId ? (
        <ScanPrompt reason={m.me?.role === 'mobile' ? bi('이 휴대폰은 다시 연결해야 해요.', 'This phone needs to reconnect.') : null} />
      ) : tab === 'history' ? (
        <main className="ph">
          <h1 className="ph-title"><B ko="이 대화의 기록" en="This talk’s history" /></h1>
          <SessionDetail id={m.sessionId} viewer="phone" onBack={() => nav('live')} />
        </main>
      ) : (
        <LiveConversation key={m.sessionId} sessionId={m.sessionId} health={health} label={m.me?.label ?? null} />
      )}
      {m.state === 'ready' && m.sessionId && (
        <nav className="tabbar" aria-label={plain(bi('화면', 'Screens'))}>
          {([['live', '대화', 'Talk'], ['history', '기록', 'History']] as const).map(([t, ko, en]) => (
            <button key={t} type="button" className={tab === t ? 'is-on' : ''} aria-current={tab === t ? 'page' : undefined} onClick={() => nav(t)}><B ko={ko} en={en} /></button>
          ))}
        </nav>
      )}
    </div>
  )
}
