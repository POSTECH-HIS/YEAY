// Session history (phone and dashboard): every session stays in the server database. A list, and per session the
// transcript and every recommendation that was shown, with the profile versions each one used.

import { useCallback, useEffect, useState } from 'react'
import { api, errorMessage, type SessionRecord, type SessionSummary, type Viewer } from '../../api/client'
import { cardView, speakerLabel, SOURCE_LABEL, termHash } from '../../term/model'
import { useConfirm } from '../../hooks/useConfirm'

const STATUS: Record<SessionSummary['status'], string> = { active: '진행 중', ended: '종료됨', archived: '보관됨' }

function when(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '—'
}

export function SessionList({ view, onOpen, onResume, refreshKey = 0 }: {
  view: 'phone' | 'operator'; onOpen: (id: string) => void; onResume?: (id: string) => void; refreshKey?: number
}) {
  const [rows, setRows] = useState<SessionSummary[] | null>(null)
  const [archived, setArchived] = useState(false)
  const [error, setError] = useState<string | null>(null)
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
  if (error) return <div className="alert" role="alert"><span>{error}</span><button type="button" className="btn btn--small" onClick={() => void load()}>다시 시도</button></div>
  if (!rows) return <div className="skeleton" aria-busy="true" />
  return (
    <section className={`hist hist--${view}`}>
      {rows.length === 0 && <p className="ph-hint">아직 기록된 세션이 없어요.</p>}
      <ul className="hist-list">
        {rows.map((r) => (
          <li key={r.id} className={`hist-row ${r.active ? 'is-active' : ''}`}>
            <button type="button" className="hist-row__main" onClick={() => onOpen(r.id)}>
              <span className="hist-row__title">{r.current_topic ?? '주제 없음'}</span>
              <span className="hist-row__meta">
                {when(r.created_at)} · 발화 {r.turn_count} · 추천 {r.recommendation_count} · A {SOURCE_LABEL[r.participants.A?.kind ?? 'none']} / B {SOURCE_LABEL[r.participants.B?.kind ?? 'none']}
              </span>
            </button>
            <span className={`chip chip--${r.active ? 'live' : r.status}`}>{r.active ? '현재 세션' : STATUS[r.status]}</span>
            {onResume && r.status === 'active' && !r.active && <button type="button" className="btn btn--small" onClick={() => onResume(r.id)}>이어가기</button>}
          </li>
        ))}
      </ul>
      <label className="hist-archived"><input type="checkbox" checked={archived} onChange={(e) => setArchived(e.target.checked)} /> 보관한 세션도 보기</label>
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
      <button type="button" className="ph-link" onClick={onBack}>← 목록</button>
      {error && <div className="alert" role="alert"><span>{error}</span></div>}
      {!rec ? <div className="skeleton" aria-busy="true" /> : (
        <>
          <h2 className="hist-detail__title">세션 기록 <span className={`chip chip--${rec.status}`}>{STATUS[rec.status]}</span></h2>
          {viewer === 'operator' && (
            <div className="hist-actions">
              {rec.status === 'active' && <button type="button" className="btn btn--small" disabled={busy}
                onClick={() => void ask({ title: '이 세션을 끝낼까요?', confirm: '세션 끝내기', body: '끝낸 세션은 더 바꿀 수 없어요.', keeps: ['전사와 추천'] })
                  .then((ok) => ok && void run(() => api.sharedEnd(id)))}>세션 끝내기</button>}
              {rec.status !== 'archived' && <button type="button" className="btn btn--small btn--ghost" disabled={busy}
                onClick={() => void run(() => api.sharedArchive(id))}>보관</button>}
              <button type="button" className="btn btn--small btn--danger" disabled={busy}
                onClick={() => void ask({
                  title: '이 세션의 기록을 삭제할까요?', confirm: '기록 삭제', danger: true, body: '서버에서 지우며 되돌릴 수 없어요.',
                  removes: ['이 세션의 전사', '추천과 그 근거 기록', '이 세션에 연결된 휴대폰의 접근'], keeps: ['두 사람의 관심사 프로필', '다른 세션'],
                }).then((ok) => ok && void run(() => api.sharedErase(id), onBack))}>기록 삭제</button>
            </div>
          )}
          <div className="hist-cols">
            <div>
              <h3>대화 ({rec.turns.length})</h3>
              <ol className="hist-turns">
                {rec.turns.map((t, i) => {
                  const l = speakerLabel(t)
                  return <li key={t.utterance_id ?? i}><span className={`ph-spk ph-spk--${l.tone}`} title={l.detail}>{l.text}</span> {t.text}</li>
                })}
              </ol>
              {rec.turns.length === 0 && <p className="ph-hint">발화가 없어요.</p>}
            </div>
            <div>
              <h3>추천 ({rec.recommendations.length})</h3>
              <ul className="hist-recs">
                {rec.recommendations.map((r) => {
                  const c = cardView(r.suggestion)
                  return (
                    <li key={r.id} className={r.status === 'shown' ? 'is-shown' : ''}>
                      <b>{c.topic}</b> <span className="chip">{c.ownerLabel}</span>
                      <span className="hist-recs__meta">발화 {r.based_on_turn_count}개 기준 · {when(r.created_at)} · {r.status === 'shown' ? '마지막 추천' : '이전 추천'}
                        {Object.entries(r.model_versions ?? {}).filter(([, v]) => v.revision != null).map(([sp, v]) => ` · ${sp} 프로필 v${v.revision}`).join('')}</span>
                    </li>
                  )
                })}
              </ul>
              {rec.recommendations.length === 0 && <p className="ph-hint">추천이 없어요.</p>}
            </div>
          </div>
          <p className="ph-small">이 기록은 서버에만 저장돼요 (원본 음성은 저장하지 않아요). 링크: {termHash({ view: viewer === 'phone' ? 'phone' : 'operator', tab: 'history', id })}</p>
        </>
      )}
    </section>
  )
}
