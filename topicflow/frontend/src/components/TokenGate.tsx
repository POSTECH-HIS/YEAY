import { useState, type FormEvent } from 'react'
import { accessToken } from '../api/client'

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
      <h2>접근 토큰 필요</h2>
      <p>이 서버는 개인 데이터를 보호하기 위해 접근 토큰을 요구해요. 서버의 <code>TOPICFLOW_ACCESS_TOKEN</code> 값을 입력하세요. 토큰은 이 브라우저에만 저장됩니다.</p>
      {rejected && <p className="token__error" role="alert">저장된 토큰이 서버 값과 맞지 않아요. 노트북의 6자리 참여 코드가 아니라 <code>TOPICFLOW_ACCESS_TOKEN</code> 값을 입력하세요.</p>}
      <input type="password" value={value} onChange={(e) => setValue(e.target.value)} placeholder="접근 토큰" autoComplete="off" aria-label="접근 토큰" />
      <button type="submit" className="btn btn--primary">저장</button>
    </form>
  )
}
