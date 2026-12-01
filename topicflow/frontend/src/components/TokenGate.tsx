import { useState, type FormEvent } from 'react'
import { accessToken, login } from '../api/client'
import { B } from './Tx'
import { bi, plain } from '../i18n'

// The operator's way in. With an operator account on the server (TOPICFLOW_LOGIN_USERNAME / _PASSWORD_HASH,
// health.login_enabled) it is an ID + password form; otherwise the older access-token form.
export function TokenGate({ onSaved, rejected = false, loginEnabled = false }: { onSaved: () => void; rejected?: boolean; loginEnabled?: boolean }) {
  return loginEnabled ? <LoginForm onSaved={onSaved} expired={rejected} /> : <AccessTokenForm onSaved={onSaved} rejected={rejected} />
}

function LoginForm({ onSaved, expired }: { onSaved: () => void; expired: boolean }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<null | 'invalid' | 'locked' | 'error'>(null)
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (!username.trim() || !password || busy) return
    setBusy(true)
    const result = await login(username.trim(), password)
    setBusy(false)
    if (result === null) onSaved()
    else {
      setFailure(result)
      setPassword('')
    }
  }
  return (
    <form className="token" onSubmit={(e) => void submit(e)}>
      <h2><B ko="로그인" en="Log in" /></h2>
      <p><B ko="이 서버는 개인 데이터를 보호하기 위해 관리자 로그인을 요구해요." en="This server asks the operator to log in to protect personal data." /></p>
      {expired && !failure && <p className="token__error" role="alert"><B ko="로그인이 만료되었거나 로그아웃되었어요. 다시 로그인하세요." en="Your login expired or was ended. Log in again." /></p>}
      {failure === 'invalid' && <p className="token__error" role="alert"><B ko="아이디 또는 비밀번호가 맞지 않아요." en="Wrong ID or password." /></p>}
      {failure === 'locked' && <p className="token__error" role="alert"><B ko="시도가 너무 많아요. 1분 뒤에 다시 해 주세요." en="Too many attempts. Try again in a minute." /></p>}
      {failure === 'error' && <p className="token__error" role="alert"><B ko="서버에 연결하지 못했어요." en="Could not reach the server." /></p>}
      <input type="text" value={username} onChange={(e) => setUsername(e.target.value)} placeholder={plain(bi('아이디', 'ID'))} autoComplete="username" autoCapitalize="none" aria-label={plain(bi('아이디', 'ID'))} />
      <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder={plain(bi('비밀번호', 'Password'))} autoComplete="current-password" aria-label={plain(bi('비밀번호', 'Password'))} />
      <button type="submit" className="btn btn--primary" disabled={busy}><B ko="로그인" en="Log in" /></button>
    </form>
  )
}

function AccessTokenForm({ onSaved, rejected }: { onSaved: () => void; rejected: boolean }) {
  const [value, setValue] = useState('')
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!value.trim()) return
    accessToken.set(value.trim())
    onSaved()
  }
  return (
    <form className="token" onSubmit={submit}>
      <h2><B ko="접근 토큰 필요" en="Access token required" /></h2>
      <p><B ko={<>이 서버는 개인 데이터를 보호하기 위해 접근 토큰을 요구해요. 서버의 <code>TOPICFLOW_ACCESS_TOKEN</code> 값을 입력하세요. 토큰은 이 브라우저에만 저장됩니다.</>}
        en="This server asks for an access token to protect personal data. Enter the server’s TOPICFLOW_ACCESS_TOKEN. It is stored in this browser only." /></p>
      {rejected && <p className="token__error" role="alert"><B ko={<>저장된 토큰이 서버 값과 맞지 않아요. 노트북의 6자리 참여 코드가 아니라 <code>TOPICFLOW_ACCESS_TOKEN</code> 값을 입력하세요.</>}
        en="The saved token doesn’t match the server. Enter TOPICFLOW_ACCESS_TOKEN, not the laptop’s 6-digit join code." /></p>}
      <input type="password" value={value} onChange={(e) => setValue(e.target.value)} placeholder={plain(bi('접근 토큰', 'Access token'))} autoComplete="off" aria-label={plain(bi('접근 토큰', 'Access token'))} />
      <button type="submit" className="btn btn--primary"><B ko="저장" en="Save" /></button>
    </form>
  )
}
