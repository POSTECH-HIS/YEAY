import { useState, type FormEvent } from 'react'
import { accessToken } from '../api/client'
import { B } from './Tx'
import { bi, plain } from '../i18n'

export function TokenGate({ onSaved, rejected = false }: { onSaved: () => void; rejected?: boolean }) {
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
