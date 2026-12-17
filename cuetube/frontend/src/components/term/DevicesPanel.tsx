// Dashboard 기기: every phone that joined a session by QR code: state, session, revoke.

import { useEffect, useState } from 'react'
import { api, errorMessage, type DeviceInfo } from '../../api/client'
import type { ConfirmSpec } from '../ConfirmDialog'
import { B, Tx } from '../Tx'
import { bi, serverText } from '../../i18n'

type Ask = (spec: ConfirmSpec) => Promise<boolean>

const DEVICE_STATE: Record<DeviceInfo['state'], string> = {
  active: bi('연결됨', 'Connected'), revoked: bi('해제됨', 'Revoked'), expired: bi('만료됨', 'Expired'), no_session: bi('다시 연결 필요', 'Needs reconnecting'),
}

export function Devices({ currentSession, ask }: { currentSession: string | null; ask: Ask }) {
  const [list, setList] = useState<DeviceInfo[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const load = async () => {
    try {
      setList((await api.devices()).devices)
    } catch (err) {
      setError(errorMessage(err))
    }
  }
  useEffect(() => {
    void load() // eslint-disable-line react-hooks/set-state-in-effect -- fetch result
  }, [])
  return (
    <section className="dev">
      <h2 className="page-title"><B ko="휴대폰" en="Phones" /></h2>
      <p className="page-lead"><B ko="휴대폰은 진행 탭의 ‘휴대폰 연결’ QR로 한 세션에만 들어와요. 그 세션의 대화·추천·기록만 볼 수 있고 나머지는 서버가 막아요." en="A phone joins one session via the ‘Connect phone’ QR on Live. It sees only that session’s talk, suggestions and history; the server blocks the rest." /></p>
      {error && <p className="op-warn"><Tx>{serverText(error)}</Tx></p>}
      {!list ? <div className="skeleton" /> : list.length === 0 ? <p className="empty-line"><B ko="아직 연결된 휴대폰이 없어요." en="No phones connected yet." /></p> : (
        <table className="tbl">
          <thead><tr><th><B ko="휴대폰" en="Phone" /></th><th><B ko="상태" en="Status" /></th><th><B ko="세션" en="Session" /></th><th><B ko="마지막 사용" en="Last used" /></th><th><B ko="만료" en="Expires" /></th><th /></tr></thead>
          <tbody>
            {list.map((d) => (
              <tr key={d.id}>
                <td><span className={`sdot sdot--${d.online ? 'ok' : 'off'}`} aria-hidden />{d.label}</td>
                <td><Tx inline>{DEVICE_STATE[d.state]}</Tx>{d.online ? <> · <B ko="접속 중" en="online" inline /></> : ''}</td>
                <td>{d.session_id ? <>{d.session_id.slice(0, 8)}{d.session_id === currentSession ? <> (<B ko="지금 세션" en="current" inline />)</> : ''}</> : '—'}</td>
                <td>{d.last_seen ? new Date(d.last_seen).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '—'}</td>
                <td>{d.expires_at && d.state === 'active' ? new Date(d.expires_at * 1000).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '—'}</td>
                <td className="tbl__act">{d.state === 'active' && (
                  <button type="button" className="btn btn--small" onClick={() => void ask({
                    title: bi(`‘${d.label}’ 연결을 해제할까요?`, `Disconnect ‘${d.label}’?`), confirm: bi('연결 해제', 'Disconnect'),
                    body: bi('그 휴대폰은 바로 접근이 끊기고, 다시 쓰려면 QR을 스캔해야 해요. 대화 기록은 그대로예요.', 'That phone loses access at once and must scan the QR again. The conversation history stays.'),
                  }).then((ok) => ok && void api.deviceRevoke(d.id).then(load))}><B ko="연결 해제" en="Disconnect" /></button>
                )}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}
