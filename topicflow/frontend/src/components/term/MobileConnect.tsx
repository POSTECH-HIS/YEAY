// "휴대폰 연결" on the dashboard: a large QR code for the current session (readable from a projector), the time left,
// a new code on demand, a 6-digit fallback, and the moment the phone has joined (it appears in the session's `mobile`
// list over the event stream). Closing the modal makes the code on screen useless. Nothing here changes or creates a
// session.

import { useEffect, useMemo, useState } from 'react'
import { api, errorMessage, type DeviceInfo, type JoinTokenOut } from '../../api/client'
import { countdown, joinUrl, micAllowedAt } from '../../term/model'
import { qrMatrix, qrPath } from '../../term/qr'
import { B, Tx } from '../Tx'
import { bi, plain, serverText } from '../../i18n'

export function QrCode({ text, label }: { text: string; label: string }) {
  const { d, size } = useMemo(() => qrPath(qrMatrix(text)), [text])
  return (
    <svg className="qr" viewBox={`0 0 ${size} ${size}`} role="img" aria-label={label} shapeRendering="crispEdges">
      <rect width={size} height={size} fill="#fff" />
      <path d={d} fill="#000" />
    </svg>
  )
}

export function MobileConnectModal({ sessionId, phones, onClose }: { sessionId: string; phones: DeviceInfo[]; onClose: () => void }) {
  const [join, setJoin] = useState<JoinTokenOut | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [now, setNow] = useState(() => Date.now())
  const [known] = useState(() => new Set(phones.map((p) => p.id))) // phones already there when the modal opened
  const joined = phones.find((p) => !known.has(p.id)) ?? null

  const issue = async () => {
    setError(null)
    try {
      setJoin(await api.joinToken(sessionId))
    } catch (err) {
      setError(errorMessage(err))
    }
  }
  useEffect(() => {
    void issue() // eslint-disable-line react-hooks/set-state-in-effect -- fetch result
    const t = window.setInterval(() => setNow(Date.now()), 500)
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => {
      window.clearInterval(t)
      window.removeEventListener('keydown', onKey)
      void api.cancelJoinToken(sessionId).catch(() => undefined) // the code on screen stops working
    }
  }, [sessionId]) // eslint-disable-line react-hooks/exhaustive-deps -- once per session; onClose is stable enough

  useEffect(() => {
    if (!joined) return
    const t = window.setTimeout(onClose, 2500)
    return () => window.clearTimeout(t)
  }, [joined, onClose])

  const url = join ? joinUrl(join, window.location.origin) : null
  const left = join ? join.expires_at * 1000 - now : 0
  const expired = !!join && left <= 0
  return (
    <div className="qr-modal" role="dialog" aria-modal="true" aria-label={plain(bi('휴대폰 연결', 'Connect phone'))}>
      <button type="button" className="qr-modal__backdrop" aria-label={plain(bi('닫기', 'Close'))} onClick={onClose} />
      <div className="qr-modal__panel">
        <h2><B ko="휴대폰으로 이 대화에 참여하기" en="Join this talk from a phone" /></h2>
        {joined ? (
          <div className="qr-modal__done" role="status">
            <span className="qr-modal__check" aria-hidden>✓</span>
            <p><b>{joined.label}</b> <B ko="연결됨 — 휴대폰에 대화 화면이 열렸어요." en="connected — the talk screen is open on the phone." /></p>
          </div>
        ) : (
          <>
            <p className="op-small"><Tx>{bi(`휴대폰 카메라로 QR 코드를 비추고 링크를 여세요. 이 세션(${sessionId.slice(0, 8)})에만 연결되고, 한 번만 쓸 수 있어요.`, `Point the phone camera at the QR code and open the link. It joins only this session (${sessionId.slice(0, 8)}) and works once.`)}</Tx></p>
            <div className={`qr-modal__code ${expired ? 'is-expired' : ''}`}>
              {url ? <QrCode text={url} label={plain(bi('휴대폰 연결용 QR 코드', 'QR code to connect a phone'))} /> : <div className="skeleton qr" aria-busy="true" />}
              {expired && <div className="qr-modal__overlay"><p><B ko="만료됨" en="Expired" /></p><button type="button" className="btn btn--primary" onClick={() => void issue()}><B ko="새 QR 만들기" en="Make a new QR" /></button></div>}
            </div>
            {join && !expired && <p className="qr-modal__timer" aria-live="off">{countdown(left)} <B ko="남음" en="left" inline /></p>}
            {join && !expired && <p className="qr-modal__fallback"><B ko="카메라를 쓸 수 없으면 휴대폰에서 코드 입력" en="No camera? Enter this code on the phone" inline />: <strong>{join.code}</strong></p>}
            {url && !micAllowedAt(url) && (
              <p className="op-warn"><Tx>{bi(`이 주소(${new URL(url).origin})에서는 휴대폰 브라우저가 마이크를 막아요. https 주소나 USB adb reverse(localhost)를 쓰세요.`, `Phone browsers block the mic at ${new URL(url).origin}. Use an https address or USB adb reverse (localhost).`)}</Tx></p>
            )}
            {url && micAllowedAt(url) && new URL(url).hostname === 'localhost' && (
              <p className="op-small"><B ko={<>QR 주소는 {new URL(url).origin}이에요. 휴대폰에서 먼저 USB <code>adb reverse tcp:8000 tcp:8000</code>을 켜 두세요.</>} en={`The QR address is ${new URL(url).origin}. Run USB adb reverse tcp:8000 tcp:8000 for the phone first.`} /></p>
            )}
          </>
        )}
        {error && <p className="op-warn" role="alert"><Tx>{serverText(error)}</Tx></p>}
        <div className="ov-actions">
          {!joined && <button type="button" className="btn btn--small" disabled={!join} onClick={() => void issue()}><B ko="새 QR" en="New QR" /></button>}
          <button type="button" className="btn btn--small btn--ghost" onClick={onClose}><B ko="닫기" en="Close" /></button>
        </div>
      </div>
    </div>
  )
}

/** The phones connected to this session (dashboard: session card). */
export function ConnectedPhones({ phones, onRevoke }: { phones: DeviceInfo[]; onRevoke: (d: DeviceInfo) => void }) {
  if (phones.length === 0) return <p className="op-small"><B ko="연결된 휴대폰 없음" en="No phone connected" /></p>
  return (
    <ul className="dev-list dev-list--compact">
      {phones.map((d) => (
        <li key={d.id}>
          <span className={`ph-dot ph-dot--${d.online ? 'live' : 'idle'}`} aria-hidden />
          <b>{d.label}</b> <span className="op-small">{d.online ? <B ko="접속 중" en="Online" inline /> : <B ko="오프라인" en="Offline" inline />}</span>
          <button type="button" className="btn btn--small btn--ghost" onClick={() => onRevoke(d)}><B ko="연결 해제" en="Disconnect" /></button>
        </li>
      ))}
    </ul>
  )
}
