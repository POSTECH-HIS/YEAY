// "왜 이 주제?" — the Interest Map of one recommendation, for the dashboard. Built only from stored data
// (GET /api/shared/{id}/explanation/{suggestion}): the conversation turns the suggestion was verified against, the one
// interest it used (whose, the person's answer, data source, YouTube records), the partner's connected interest, each
// person's other long-term interests (faded: part of their model, not used here) and the interests they rejected
// (never used). Only verified relations are drawn; model claims that did not check out are listed, never drawn.

import { useEffect, useState } from 'react'
import { api, errorMessage, type Explanation, type MapInterest, type Speaker } from '../../api/client'
import { CATEGORY_LABEL, SOURCE_TEXT, VALIDATION_LABEL, confidenceDots } from '../../term/model'

const W = 920
const COL = 210 // interest column width
const ROW = 40
const RECORD: Record<string, string> = { subscription: '구독', liked_video: '좋아요', playlist_item: '재생목록', watch_history: '시청', music_history: 'Music', search_history: '검색', user_provided: '직접' }

function short(text: string, n = 22) {
  return text.length > n ? `${text.slice(0, n - 1)}…` : text
}

export function InterestMap({ sessionId, suggestionId, onOpenInterest }: {
  sessionId: string; suggestionId: string
  /** jump to the used interest in its owner's Interest Universe (profile slot ref, raw interest id) */
  onOpenInterest?: (slotRef: string, interestId: string) => void
}) {
  const [data, setData] = useState<{ id: string; e: Explanation } | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    let alive = true
    api.sharedExplanation(sessionId, suggestionId).then(
      (e) => alive && setData({ id: suggestionId, e }),
      (err) => alive && setError(errorMessage(err)),
    )
    return () => { alive = false }
  }, [sessionId, suggestionId])
  if (error) return <div className="alert" role="alert"><span>{error}</span></div>
  if (!data || data.id !== suggestionId) return <div className="skeleton skeleton--map" aria-busy="true" />
  const e = data.e
  const used = e.used_interest
  const owner = (used?.participant ?? null) as Speaker | null
  const partnerName = e.partner_link?.partner_interest ?? null
  const partnerOwner: Speaker | null = owner === 'A' ? 'B' : owner === 'B' ? 'A' : null

  const column = (sp: Speaker): (MapInterest & { role: 'used' | 'partner' | 'context' })[] => {
    const list = e.people[sp]?.long_term ?? []
    const out = list.map((i) => ({ ...i, role: (used && i.id === used.id ? 'used' : sp === partnerOwner && partnerName && i.name === partnerName ? 'partner' : 'context') as 'used' | 'partner' | 'context' }))
    if (used && owner === sp && !out.some((i) => i.role === 'used')) {
      out.unshift({ id: used.id, name: used.name ?? '비공개 관심사', confidence: used.confidence, validation: used.validation ?? null, categories: [], evidence_count: used.evidence_count, role: 'used' })
    }
    return out.sort((a, b) => (a.role === 'context' ? 1 : 0) - (b.role === 'context' ? 1 : 0))
  }
  const A = column('A')
  const B = column('B')
  const turns = e.conversation
  const rows = Math.max(A.length, B.length, 3)
  const H = 70 + rows * ROW + (turns.length ? 120 : 30)
  const cx = W / 2
  const cy = 60 + Math.min(rows, 4) * ROW / 2
  const y = (k: number) => 60 + k * ROW
  const pos = new Map<string, { x: number; y: number }>()
  A.forEach((i, k) => pos.set(i.id, { x: 20 + COL, y: y(k) }))
  B.forEach((i, k) => pos.set(i.id, { x: W - 20 - COL, y: y(k) }))
  const usedPos = used ? pos.get(used.id) : undefined
  const partnerNode = [...A, ...B].find((i) => i.role === 'partner')
  const partnerPos = partnerNode ? pos.get(partnerNode.id) : undefined
  const turnY = 70 + rows * ROW + 50
  const turnX = (k: number) => cx + (k - (turns.length - 1) / 2) * 200

  const node = (i: MapInterest & { role: string }, sp: Speaker, k: number) => {
    const x = sp === 'A' ? 20 : W - 20 - COL
    return (
      <g key={i.id} className={`im-int im-int--${i.role} im-int--${sp}`}>
        <rect x={x} y={y(k) - 15} width={COL} height={30} rx={8} />
        <text x={x + 10} y={y(k) + 5}>{short(i.name, 14)}</text>
        <text x={x + COL - 8} y={y(k) + 5} textAnchor="end" className="im-meta">
          {i.validation ? VALIDATION_LABEL[i.validation] : confidenceDots(i.confidence)}
        </text>
        <title>{`${sp}의 관심사 · ${i.name} · ${i.categories.map((c) => CATEGORY_LABEL[c] ?? c).join(', ')} · 근거 등급 ${confidenceDots(i.confidence)} · 근거 ${i.evidence_count}개${i.validation ? ` · 본인 답: ${VALIDATION_LABEL[i.validation]}` : ' · 아직 확인 안 함'}`}</title>
      </g>
    )
  }

  return (
    <div className="im">
      <div className="im-head">
        <h2>왜 “{e.suggestion.topic}”?</h2>
        {used && owner && onOpenInterest && (() => {
          const v = e.model_versions?.[owner]
          const raw = used.id.includes(':') ? used.id.split(':').slice(1).join(':') : used.id
          return v?.ref && v.kind !== 'demo' ? (
            <button type="button" className="btn btn--small im-open" onClick={() => onOpenInterest(v.ref!, raw)}>
              관심사 지도에서 보기 · {owner} 프로필 v{e.people[owner]?.revision_used ?? v.revision ?? '?'}
            </button>
          ) : null
        })()}
        <p>{e.suggestion.explanation ?? (used ? '관심사와 지금 대화의 연결' : '지금 대화에서 이어지는 주제')}
          {e.suggestion.created_at && <span className="im-when"> · {new Date(e.suggestion.created_at).toLocaleTimeString('ko-KR')} 추천{e.suggestion.status === 'replaced' ? ' (지금은 다른 추천으로 바뀜)' : ''}</span>}</p>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`추천 '${e.suggestion.topic}'의 근거 지도`} className="im-svg">
        <text x={20 + COL / 2} y={28} textAnchor="middle" className="im-col">A · {SOURCE_TEXT[e.people.A?.kind ?? 'none']}</text>
        <text x={W - 20 - COL / 2} y={28} textAnchor="middle" className="im-col">B · {SOURCE_TEXT[e.people.B?.kind ?? 'none']}</text>
        {usedPos && <path d={`M${usedPos.x + (owner === 'B' ? -COL : 0)} ${usedPos.y} C ${cx - (owner === 'A' ? 120 : -120)} ${usedPos.y}, ${cx - (owner === 'A' ? 120 : -120)} ${cy}, ${cx + (owner === 'A' ? -120 : 120)} ${cy}`}
          className="im-edge im-edge--used"><title>이 관심사가 추천에 쓰였어요</title></path>}
        {usedPos && partnerPos && (
          <path d={`M${usedPos.x + (owner === 'B' ? -COL : 0)} ${usedPos.y + 8} Q ${cx} ${Math.max(usedPos.y, partnerPos.y) + 120} ${partnerPos.x + (owner === 'A' ? -COL : 0)} ${partnerPos.y + 8}`}
            className="im-edge im-edge--partner"><title>{e.partner_link?.kind === 'same' ? '두 사람의 같은 관심사' : `연결: ${e.partner_link?.bridge ?? ''}`}</title></path>
        )}
        {turns.map((t, k) => <line key={t.n} x1={turnX(k)} y1={turnY - 18} x2={cx} y2={cy + 24} className="im-edge im-edge--turn" />)}
        <g className="im-sugg">
          <rect x={cx - 120} y={cy - 24} width={240} height={48} rx={12} />
          <text x={cx} y={cy + 6} textAnchor="middle">{short(e.suggestion.topic, 18)}</text>
        </g>
        {A.map((i, k) => node(i, 'A', k))}
        {B.map((i, k) => node(i, 'B', k))}
        {turns.map((t, k) => (
          <g key={t.n} className={`im-turn im-turn--${t.speaker}`}>
            <rect x={turnX(k) - 92} y={turnY - 18} width={184} height={40} rx={8} />
            <text x={turnX(k)} y={turnY + 6} textAnchor="middle">{t.speaker} · {short(t.text, 16)}</text>
            <title>{`발화 ${t.n} · ${t.speaker}: ${t.text}`}</title>
          </g>
        ))}
      </svg>
      <div className="im-legend">
        <span><i className="im-key im-key--used" /> 이 추천에 쓰인 관심사</span>
        <span><i className="im-key im-key--partner" /> 상대에게도 연결된 관심사</span>
        <span><i className="im-key im-key--context" /> 장기 관심사 (이번엔 안 쓰임)</span>
        <span><i className="im-key im-key--turn" /> 근거가 된 대화</span>
      </div>
      <div className="im-panels">
        <section>
          <h3>쓰인 관심사</h3>
          {used ? (
            <>
              <p><b>{used.participant}</b>의 <b>{used.name ?? '비공개 관심사'}</b> · {SOURCE_TEXT[used.data_source ?? 'none']} · 근거 {used.evidence_count}개 · 대화와 연결: {used.connection.type}
                {used.connection.matched_terms.length ? ` (“${used.connection.matched_terms.join('”, “')}”)` : ''}</p>
              <p>본인 확인: {used.validation ? VALIDATION_LABEL[used.validation] : '아직 안 함'}{used.validation_now !== (used.validation ?? null) ? ` → 지금은 ${used.validation_now ? VALIDATION_LABEL[used.validation_now] : '답 없음'}` : ''}</p>
              {used.records.length > 0 && (
                <ul className="im-records">
                  {used.records.map((r, k) => <li key={k}><span className="chip">{RECORD[r.source_type] ?? r.source_type}</span> {r.title}{r.channel && r.channel !== r.title ? ` · ${r.channel}` : ''}{r.active_days != null ? ` · ${r.active_days}일` : ''}</li>)}
                </ul>
              )}
            </>
          ) : <p>관심사 없이 지금 대화만으로 만든 추천이에요.</p>}
        </section>
        <section>
          <h3>프로필 버전 · 제외된 관심사</h3>
          {(['A', 'B'] as Speaker[]).map((sp) => {
            const p = e.people[sp]
            if (!p) return null
            return (
              <p key={sp}><b>{sp}</b> {p.label ?? SOURCE_TEXT[p.kind]}
                {p.revision_used != null ? ` · 추천 당시 v${p.revision_used}${p.revision_now !== p.revision_used ? ` (지금 v${p.revision_now})` : ''}` : ''}
                {p.rejected.length ? ` · “아니에요” → 추천에 안 씀: ${p.rejected.join(', ')}` : ''}</p>
            )
          })}
          {e.unverified_claims.length > 0 && <p className="op-warn">모델이 댔지만 확인되지 않은 근거 (그리지 않음): {e.unverified_claims.join(', ')}</p>}
        </section>
      </div>
    </div>
  )
}
