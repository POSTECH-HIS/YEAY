// Phone: joining a session by the dashboard's QR code (#join=<token>), or the 6-digit fallback code.

import { useEffect, useState } from 'react'
import { accessToken, api, deviceToken, errorMessage, type JoinOut } from '../../api/client'
import { deviceLabel } from '../../term/model'
import { B, Tx } from '../Tx'
import { bi, plain, serverText } from '../../i18n'

const joins = new Map<string, Promise<JoinOut>>() // one request per token, even if a screen mounts twice

async function join(by: { token: string } | { code: string }): Promise<void> {
  const key = 'token' in by ? `t:${by.token}` : `c:${by.code}`
  let attempt = joins.get(key)
  if (!attempt) {
    attempt = api.mobileJoin(by, deviceLabel(navigator.userAgent))
    joins.set(key, attempt)
  }
  const out = await attempt
  if (!accessToken.get() && deviceToken.get()) await api.mobileLeave().catch(() => undefined) // a previous connection ends
  deviceToken.set(out.device_token)
  window.location.reload() // every hook starts again with the new token, on #phone
}

/** Opened from the QR code: the join token is taken out of the address before anything else happens. */
export function JoinScreen({ token }: { token: string }) {
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}#phone`)
    join({ token }).catch((err) => setError(errorMessage(err)))
  }, [token])
  if (error) return <ScanPrompt reason={error} />
  return (
    <main className="ph ph--center" aria-busy="true">
      <h1 className="ph-title"><B ko="대화에 연결하는 중…" en="Joining…" /></h1>
      <div className="skeleton" />
    </main>
  )
}

/** No access on this phone (never joined, disconnected on the dashboard, expired): scan the QR code again. */
export function ScanPrompt({ reason }: { reason?: string | null }) {
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const byCode = async () => {
    setBusy(true)
    try {
      await join({ code })
    } catch (err) {
      setError(errorMessage(err))
      setBusy(false)
    }
  }
  return (
    <main className="ph ph--center">
      <h1 className="ph-title"><B ko="노트북 화면의 QR 코드를 스캔하세요" en="Scan the QR code on the laptop" /></h1>
      {reason && <p className="ph-error" role="alert"><Tx>{serverText(reason)}</Tx></p>}
      <ol className="ph-steps">
        <li><B ko={<>노트북 대시보드에서 <b>휴대폰 연결</b>을 누르면 QR 코드가 나와요.</>} en="On the laptop, tap Connect phone to show a QR code." /></li>
        <li><B ko="휴대폰 카메라로 QR 코드를 비추고, 뜨는 링크를 여세요." en="Point the camera at it and open the link." /></li>
        <li><B ko="바로 대화 화면이 열려요. 주소를 입력할 필요가 없어요." en="The talk screen opens. No address to type." /></li>
      </ol>
      <details className="ph-fallback">
        <summary><B ko="카메라를 쓸 수 없나요? 6자리 코드로 연결" en="No camera? Use the 6-digit code" inline /></summary>
        <p className="ph-hint"><B ko="QR 코드 아래에 보이는 6자리 숫자를 입력하세요." en="Enter the 6 digits under the QR code." /></p>
        <input className="ph-code" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code} placeholder="000000"
          onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))} aria-label={plain(bi('연결 코드', 'Join code'))} />
        <button type="button" className="ph-primary" disabled={code.length !== 6 || busy} onClick={() => void byCode()}><B ko="연결" en="Connect" /></button>
        {error && <p className="ph-error" role="alert"><Tx>{serverText(error)}</Tx></p>}
      </details>
    </main>
  )
}
