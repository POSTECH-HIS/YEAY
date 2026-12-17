// One confirmation dialog for actions that change or delete data. It says exactly what happens and what stays, the two
// buttons are equal in size and say what they do, and nothing is pre-selected or hidden (no "are you sure you want to
// lose …?" wording). Escape / the backdrop / "돌아가기" all dismiss; the dismiss button never reuses the action's verb
// ("취소" next to "분석 취소" would read as the same thing).

import { useEffect, useRef, type ReactNode } from 'react'
import { B, Tx } from './Tx'
import { bi, plain } from '../i18n'

// Strings may be bi() strings (Korean with English): they are rendered with <Tx>.
export type ConfirmSpec = {
  title: string
  body?: ReactNode
  removes?: string[] // what this deletes
  keeps?: string[] // what stays
  confirm: string // the action, e.g. '시청 기록 삭제'
  danger?: boolean
}

export function ConfirmDialog({ spec, onDone }: { spec: ConfirmSpec; onDone: (ok: boolean) => void }) {
  const cancel = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    cancel.current?.focus()
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') onDone(false) }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [onDone])
  return (
    <div className="dlg" role="presentation">
      <button type="button" className="dlg__backdrop" aria-label={plain(bi('닫기', 'Close'))} tabIndex={-1} onClick={() => onDone(false)} />
      <div className="dlg__panel" role="alertdialog" aria-modal="true" aria-labelledby="dlg-title">
        <h2 id="dlg-title"><Tx>{spec.title}</Tx></h2>
        {spec.body && <div className="dlg__body">{typeof spec.body === 'string' ? <Tx>{spec.body}</Tx> : spec.body}</div>}
        {(spec.removes?.length || spec.keeps?.length) ? (
          <div className="dlg__lists">
            {spec.removes?.length ? <div><h3><B ko="삭제되는 것" en="Deleted" /></h3><ul>{spec.removes.map((x) => <li key={x}><Tx>{x}</Tx></li>)}</ul></div> : null}
            {spec.keeps?.length ? <div><h3><B ko="남는 것" en="Kept" /></h3><ul>{spec.keeps.map((x) => <li key={x}><Tx>{x}</Tx></li>)}</ul></div> : null}
          </div>
        ) : null}
        <div className="dlg__actions">
          <button ref={cancel} type="button" className="btn" onClick={() => onDone(false)}><B ko="돌아가기" en="Go back" /></button>
          <button type="button" className={`btn ${spec.danger ? 'btn--danger-solid' : 'btn--primary'}`} onClick={() => onDone(true)}><Tx>{spec.confirm}</Tx></button>
        </div>
      </div>
    </div>
  )
}
