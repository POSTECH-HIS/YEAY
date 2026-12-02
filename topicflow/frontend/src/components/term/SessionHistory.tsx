// Session history (phone and dashboard): every session stays in the server database. A list, and per session the
// transcript and every recommendation that was shown, with the profile versions each one used.

import { useCallback, useEffect, useState } from 'react'
import { api, errorMessage, type SessionRecord, type SessionSummary, type Viewer } from '../../api/client'
import { cardView, speakerLabel, sourceLabel, termHash } from '../../term/model'
import { useConfirm } from '../../hooks/useConfirm'
import { B, Tx } from '../Tx'
import { bi, koOf, parts, plain, serverText } from '../../i18n'

const STATUS: Record<SessionSummary['status'], string> = { active: bi('진행 중', 'Active'), ended: bi('종료됨', 'Ended'), archived: bi('보관됨', 'Archived') }

function when(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '—'
}

export function SessionList({ view, onOpen, onResume, onChanged, refreshKey = 0 }: {
  view: 'phone' | 'operator'; onOpen: (id: string) => void; onResume?: (id: string) => void; onChanged?: () => void; refreshKey?: number
}) {
  const [rows, setRows] = useState<SessionSummary[] | null>(null)
  const [archived, setArchived] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [picked, setPicked] = useState<Set<string>>(() => new Set())
  const [deleting, setDeleting] = useState(false)
  const [dialog, ask] = useConfirm()
  const canDelete = view === 'operator'
  const load = useCallback(async () => {
    try {
      setRows((await api.sharedList(archived)).sessions)
      setError(null)
    } catch (err) {
      setError(errorMessage(err))
    }
  }, [archived])
  useEffect(() => {
    void load() // eslint-disable-line react-hooks/set-state-in-effect -- fetch result
  }, [load, refreshKey])
  const toggle = (id: string) => setPicked((prev) => {
    const next = new Set(prev)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    return next
  })
  const erase = async (ids: string[]) => {
    const n = ids.length
    const withActive = rows?.some((r) => r.active && ids.includes(r.id)) ?? false
    const ok = await ask({
      title: bi(`세션 ${n}개의 기록을 삭제할까요?`, `Delete the record of ${n} session${n === 1 ? '' : 's'}?`),
      confirm: bi(`${n}개 삭제`, `Delete ${n}`), danger: true,
      body: bi(`서버에서 지우며 되돌릴 수 없어요.${withActive ? ' 진행 중인 현재 세션도 포함돼요: 녹음이 멈추고 연결된 휴대폰이 끊겨요.' : ''}`,
        `Erased from the server; this can’t be undone.${withActive ? ' This includes the current session: recording stops and its phones are disconnected.' : ''}`),
      removes: [bi('전사', 'Transcripts'), bi('추천과 그 근거 기록', 'Suggestions and their evidence'), bi('그 세션에 연결된 휴대폰의 접근', 'Access of phones joined to them')],
      keeps: [bi('두 사람의 관심사 프로필', 'Both interest profiles'), bi('다른 세션', 'Other sessions')],
    })
    if (!ok) return
    setDeleting(true)
    const failed: string[] = []
    for (const id of ids) {
      try {
        await api.sharedErase(id)
      } catch (err) {
        failed.push(id)
        setError(errorMessage(err))
      }
    }
    setPicked(new Set(failed))
    setDeleting(false)
    onChanged?.()
    await load()
  }
  if (error) return <div className="alert" role="alert"><span><Tx>{serverText(error)}</Tx></span><button type="button" className="btn btn--small" onClick={() => void load()}><B ko="다시 시도" en="Try again" /></button></div>
  if (!rows) return <div className="skeleton" aria-busy="true" />
  return (
    <section className={`hist hist--${view}`}>
      {dialog}
      {canDelete && rows.length > 0 && (
        <div className="hist-bulk">
          <label className="hist-pick"><input type="checkbox" aria-label={plain(bi('모두 선택', 'Select all'))}
            checked={picked.size > 0 && rows.every((r) => picked.has(r.id))}
            onChange={(e) => setPicked(e.target.checked ? new Set(rows.map((r) => r.id)) : new Set())} /> <B ko="모두 선택" en="Select all" inline /></label>
          <button type="button" className="btn btn--small btn--danger" disabled={picked.size === 0 || deleting}
            onClick={() => void erase([...picked])}><Tx inline>{bi(`선택한 ${picked.size}개 삭제`, `Delete ${picked.size} selected`)}</Tx></button>
        </div>
      )}
      {rows.length === 0 && <p className="ph-hint"><B ko="아직 기록된 세션이 없어요." en="No sessions recorded yet." /></p>}
      <ul className="hist-list">
        {rows.map((r) => (
          <li key={r.id} className={`hist-row ${r.active ? 'is-active' : ''}`}>
            {canDelete && <input type="checkbox" className="hist-row__pick" checked={picked.has(r.id)} disabled={deleting}
              aria-label={plain(bi('이 세션 선택', 'Select this session'))} onChange={() => toggle(r.id)} />}
            <button type="button" className="hist-row__main" onClick={() => onOpen(r.id)}>
              <span className="hist-row__title">{r.current_topic ?? <Tx>{bi('주제 없음', 'No topic')}</Tx>}</span>
              <span className="hist-row__meta">
                {when(r.created_at)} · <Tx inline>{bi(
                  `발화 ${r.turn_count} · 추천 ${r.recommendation_count} · A ${koOf(sourceLabel(r.participants.A?.kind))} / B ${koOf(sourceLabel(r.participants.B?.kind))}`,
                  `${r.turn_count} turns · ${r.recommendation_count} suggestions · A ${parts(sourceLabel(r.participants.A?.kind)).en} / B ${parts(sourceLabel(r.participants.B?.kind)).en}`,
                )}</Tx>
              </span>
            </button>
            <span className={`chip chip--${r.active ? 'live' : r.status}`}><Tx inline>{r.active ? bi('현재 세션', 'Current') : STATUS[r.status]}</Tx></span>
            {onResume && r.status === 'active' && !r.active && <button type="button" className="btn btn--small" onClick={() => onResume(r.id)}><B ko="이어가기" en="Resume" /></button>}
            {canDelete && <button type="button" className="btn btn--small btn--ghost hist-row__del" disabled={deleting}
              aria-label={plain(bi('이 세션 기록 삭제', 'Delete this session record'))} onClick={() => void erase([r.id])}><B ko="삭제" en="Delete" inline /></button>}
          </li>
        ))}
      </ul>
      <label className="hist-archived"><input type="checkbox" checked={archived} onChange={(e) => setArchived(e.target.checked)} /> <B ko="보관한 세션도 보기" en="Show archived" inline /></label>
    </section>
  )
}

export function SessionDetail({ id, viewer, onBack, onChanged }: {
  id: string; viewer: Viewer; onBack: () => void; onChanged?: () => void
}) {
  const [rec, setRec] = useState<SessionRecord | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [dialog, ask] = useConfirm()
  const load = useCallback(async () => {
    try {
      setRec(await api.sharedRecord(id, viewer))
      setError(null)
    } catch (err) {
      setError(errorMessage(err))
    }
  }, [id, viewer])
  useEffect(() => {
    void load() // eslint-disable-line react-hooks/set-state-in-effect -- fetch result
  }, [load])
  const run = async (fn: () => Promise<unknown>, after?: () => void) => {
    setBusy(true)
    try {
      await fn()
      after?.()
      onChanged?.()
      await load()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }
  return (
    <section className="hist-detail">
      {dialog}
      <button type="button" className="ph-link" onClick={onBack}>← <B ko="목록" en="List" inline /></button>
      {error && <div className="alert" role="alert"><span><Tx>{serverText(error)}</Tx></span></div>}
      {!rec ? <div className="skeleton" aria-busy="true" /> : (
        <>
          <h2 className="hist-detail__title"><B ko="세션 기록" en="Session record" /> <span className={`chip chip--${rec.status}`}><Tx inline>{STATUS[rec.status]}</Tx></span></h2>
          {viewer === 'operator' && (
            <div className="hist-actions">
              {rec.status === 'active' && <button type="button" className="btn btn--small" disabled={busy}
                onClick={() => void ask({
                  title: bi('이 세션을 끝낼까요?', 'End this session?'), confirm: bi('세션 끝내기', 'End session'),
                  body: bi('끝낸 세션은 더 바꿀 수 없어요.', 'An ended session can’t be changed.'), keeps: [bi('전사와 추천', 'Transcript and suggestions')],
                })
                  .then((ok) => ok && void run(() => api.sharedEnd(id)))}><B ko="세션 끝내기" en="End session" /></button>}
              {rec.status !== 'archived' && <button type="button" className="btn btn--small btn--ghost" disabled={busy}
                onClick={() => void run(() => api.sharedArchive(id))}><B ko="보관" en="Archive" /></button>}
              <button type="button" className="btn btn--small btn--danger" disabled={busy}
                onClick={() => void ask({
                  title: bi('이 세션의 기록을 삭제할까요?', 'Delete this session’s record?'), confirm: bi('기록 삭제', 'Delete record'), danger: true,
                  body: bi('서버에서 지우며 되돌릴 수 없어요.', 'Erased from the server; this can’t be undone.'),
                  removes: [bi('이 세션의 전사', 'This session’s transcript'), bi('추천과 그 근거 기록', 'Suggestions and their evidence'), bi('이 세션에 연결된 휴대폰의 접근', 'Access of phones joined to it')],
                  keeps: [bi('두 사람의 관심사 프로필', 'Both interest profiles'), bi('다른 세션', 'Other sessions')],
                }).then((ok) => ok && void run(() => api.sharedErase(id), onBack))}><B ko="기록 삭제" en="Delete record" /></button>
            </div>
          )}
          <div className="hist-cols">
            <div>
              <h3><B ko={`대화 (${rec.turns.length})`} en={`Talk (${rec.turns.length})`} /></h3>
              <ol className="hist-turns">
                {rec.turns.map((t, i) => {
                  const l = speakerLabel(t)
                  return <li key={t.utterance_id ?? i}><span className={`ph-spk ph-spk--${l.tone}`} title={plain(l.detail)}><Tx inline>{l.text}</Tx></span> {t.text}</li>
                })}
              </ol>
              {rec.turns.length === 0 && <p className="ph-hint"><B ko="발화가 없어요." en="No turns." /></p>}
            </div>
            <div>
              <h3><B ko={`추천 (${rec.recommendations.length})`} en={`Suggestions (${rec.recommendations.length})`} /></h3>
              <ul className="hist-recs">
                {rec.recommendations.map((r) => {
                  const c = cardView(r.suggestion)
                  return (
                    <li key={r.id} className={r.status === 'shown' ? 'is-shown' : ''}>
                      <b>{c.topic}</b> <span className="chip"><Tx inline>{c.ownerLabel}</Tx></span>
                      <span className="hist-recs__meta"><Tx inline>{bi(
                        `발화 ${r.based_on_turn_count}개 기준 · ${when(r.created_at)} · ${r.status === 'shown' ? '마지막 추천' : '이전 추천'}`
                          + Object.entries(r.model_versions ?? {}).filter(([, v]) => v.revision != null).map(([sp, v]) => ` · ${sp} 프로필 v${v.revision}`).join(''),
                        `from ${r.based_on_turn_count} turns · ${r.status === 'shown' ? 'latest' : 'earlier'}`
                          + Object.entries(r.model_versions ?? {}).filter(([, v]) => v.revision != null).map(([sp, v]) => ` · ${sp} profile v${v.revision}`).join(''),
                      )}</Tx></span>
                    </li>
                  )
                })}
              </ul>
              {rec.recommendations.length === 0 && <p className="ph-hint"><B ko="추천이 없어요." en="No suggestions." /></p>}
            </div>
          </div>
          <p className="ph-small"><B ko="이 기록은 서버에만 저장돼요 (원본 음성은 저장하지 않아요)." en="Stored on the server only (no raw audio)." /> <B ko="링크" en="Link" inline />: {termHash({ view: viewer === 'phone' ? 'phone' : 'operator', tab: 'history', id })}</p>
        </>
      )}
    </section>
  )
}
