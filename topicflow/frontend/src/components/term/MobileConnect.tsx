// "휴대폰 연결" on the dashboard: a large QR code for the current session (readable from a projector), the time left,
// a new code on demand, a 6-digit fallback, and the moment the phone has joined (it appears in the session's `mobile`
// list over the event stream). Closing the modal makes the code on screen useless. Nothing here changes or creates a
// session.

import { useEffect, useMemo, useState } from 'react'
import { api, errorMessage, type DeviceInfo, type JoinTokenOut } from '../../api/client'
import { countdown, joinUrl, micAllowedAt } from '../../term/model'
import { qrMatrix, qrPath } from '../../term/qr'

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
    <div className="qr-modal" role="dialog" aria-modal="true" aria-label="휴대폰 연결">
      <button type="button" className="qr-modal__backdrop" aria-label="닫기" onClick={onClose} />
      <div className="qr-modal__panel">
        <h2>휴대폰으로 이 대화에 참여하기</h2>
        {joined ? (
          <div className="qr-modal__done" role="status">
            <span className="qr-modal__check" aria-hidden>✓</span>
            <p><b>{joined.label}</b> 연결됨 — 휴대폰에 대화 화면이 열렸어요.</p>
          </div>
        ) : (
          <>
            <p className="op-small">휴대폰 카메라로 QR 코드를 비추고 링크를 여세요. 이 세션({sessionId.slice(0, 8)})에만 연결되고, 한 번만 쓸 수 있어요.</p>
            <div className={`qr-modal__code ${expired ? 'is-expired' : ''}`}>
              {url ? <QrCode text={url} label="휴대폰 연결용 QR 코드" /> : <div className="skeleton qr" aria-busy="true" />}
              {expired && <div className="qr-modal__overlay"><p>만료됨</p><button type="button" className="btn btn--primary" onClick={() => void issue()}>새 QR 만들기</button></div>}
            </div>
            {join && !expired && <p className="qr-modal__timer" aria-live="off">{countdown(left)} 남음</p>}
            {join && !expired && <p className="qr-modal__fallback">카메라를 쓸 수 없으면 휴대폰에서 코드 입력: <strong>{join.code}</strong></p>}
            {url && !micAllowedAt(url) && (
              <p className="op-warn">이 주소({new URL(url).origin})에서는 휴대폰 브라우저가 마이크를 막아요. https 주소나 USB adb reverse(localhost)를 쓰세요.</p>
            )}
            {url && micAllowedAt(url) && new URL(url).hostname === 'localhost' && (
              <p className="op-small">QR 주소는 {new URL(url).origin}이에요. 휴대폰에서 먼저 USB <code>adb reverse tcp:8000 tcp:8000</code>을 켜 두세요.</p>
            )}
          </>
        )}
        {error && <p className="op-warn" role="alert">{error}</p>}
        <div className="ov-actions">
          {!joined && <button type="button" className="btn btn--small" disabled={!join} onClick={() => void issue()}>새 QR</button>}
          <button type="button" className="btn btn--small btn--ghost" onClick={onClose}>닫기</button>
        </div>
      </div>
    </div>
  )
}

/** The phones connected to this session (dashboard: session card). */
export function ConnectedPhones({ phones, onRevoke }: { phones: DeviceInfo[]; onRevoke: (d: DeviceInfo) => void }) {
  if (phones.length === 0) return <p className="op-small">연결된 휴대폰 없음</p>
  return (
    <ul className="dev-list dev-list--compact">
      {phones.map((d) => (
        <li key={d.id}>
          <span className={`ph-dot ph-dot--${d.online ? 'live' : 'idle'}`} aria-hidden />
          <b>{d.label}</b> <span className="op-small">{d.online ? '접속 중' : '오프라인'}</span>
          <button type="button" className="btn btn--small btn--ghost" onClick={() => onRevoke(d)}>연결 해제</button>
        </li>
      ))}
    </ul>
  )
}
