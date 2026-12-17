// 프로필 → 관심사 detail panel: the evidence (real records), what the strength rests on, the model's wording, actions.

import { Fragment, useEffect } from 'react'
import { ValidationButtons } from './ProfileValidation'
import type { Evidence, InterestPatch, UserInterest, UserModelState } from '../../api/client'
import {
  CATEGORY_LABEL,
  ENGAGEMENT_LABEL,
  EVIDENCE_KIND_LABEL,
  LABEL_TEXT,
  SOURCE_LABEL,
  STATE_LABEL,
  evidenceSummary,
  interestState,
  strengthDots,
  strengthReasons,
  usableNow,
} from '../../usermodel/view'
import { bi, koOf, plain } from '../../i18n'
import { B, Tx } from '../Tx'
import { editsLocked, formatDate, enOf, askName, type Ops, type Ask } from './profileShared'
import { Dots } from './InterestBoard'

const VIA_LABEL: Record<string, string> = {
  oauth: bi('YouTube 계정', 'YouTube account'), takeout: 'Takeout', api_file: bi('API 파일 (예전)', 'API file (old)'), user_list: bi('직접 입력 (예전)', 'Added by hand (old)'),
}

/** Days and plays (watch records) or the date (likes, saves, subscriptions), then how it was collected. */
function evidenceNum(e: Evidence): string {
  const counted = e.active_days != null && !['liked', 'saved', 'subscription'].includes(e.kind ?? '')
  const via = e.collected_via ? VIA_LABEL[e.collected_via] ?? e.collected_via : null
  const ko = `${counted ? `${e.active_days}일 · ${e.plays}회` : formatDate(e.timestamp)}${via ? ` · ${koOf(via)}` : ''}`
  const en = `${counted ? `${e.active_days} days · ${e.plays} plays` : formatDate(e.timestamp)}${via ? ` · ${enOf(via)}` : ''}`
  return bi(ko, en)
}

function EvidenceList({ items }: { items: Evidence[] | undefined }) {
  if (!items) return <p className="pf-muted"><B ko="근거를 불러오는 중…" en="Loading evidence…" /></p>
  if (!items.length) return <p className="pf-muted"><B ko="연결된 기록이 없어요 (직접 추가한 관심사)." en="No linked records (an interest added by hand)." /></p>
  return (
    <ul className="pf-evidence">
      {items.slice(0, 12).map((e) => (
        <li key={e.evidence_id}>
          <span className="pf-evidence__kind"><Tx>{e.kind ? EVIDENCE_KIND_LABEL[e.kind] : SOURCE_LABEL[e.source_type]}</Tx></span>
          <span className="pf-evidence__title">{e.url ? <a href={e.url} target="_blank" rel="noopener noreferrer">{e.title}</a> : e.title}</span>
          {e.kind === 'video' && e.channel_title && <span className="pf-muted">{e.channel_title}</span>}
          {e.kind !== 'video' && e.detail && <span className="pf-muted pf-evidence__detail">{e.detail}</span>}
          <Tx className="pf-evidence__num" inline>{evidenceNum(e)}</Tx>
        </li>
      ))}
      {items.length > 12 && <li className="pf-muted"><Tx inline>{bi(`외 ${items.length - 12}개`, `+${items.length - 12} more`)}</Tx></li>}
    </ul>
  )
}

export function Detail({ i, state, ops, ask, onClose, related = [], onPick }: {
  i: UserInterest; state: UserModelState; ops: Ops; ask: Ask; onClose: () => void; related?: UserInterest[]; onPick?: (id: string) => void
}) {
  const st = interestState(i)
  const lock = ops.busy || editsLocked(ops)
  const evidence = ops.evidence[i.interest_id]
  const reasons = strengthReasons(i)
  const patch = (p: InterestPatch) => void ops.patch(i.interest_id, p)
  const { loadEvidence } = ops
  useEffect(() => {
    if (evidence === undefined) void loadEvidence(i.interest_id)
  }, [evidence, loadEvidence, i.interest_id])
  return (
    <aside className="pf-detail" aria-label={`${i.canonical_name} · ${plain(bi('자세히', 'Details'))}`}>
      <header className="pf-detail__head">
        <div>
          <p className="pf-muted"><Tx inline>{CATEGORY_LABEL[i.categories[0]]}</Tx>{i.sub_category ? ` · ${i.sub_category}` : ''}{i.culture && i.culture !== i.sub_category ? ` · ${i.culture}` : ''}</p>
          <h3>{i.canonical_name}</h3>
          {(i.aliases ?? []).length > 0 && <p className="pf-muted"><B ko="다른 이름" en="Also called" inline />: {i.aliases!.join(', ')}</p>}
        </div>
        <button type="button" className="pf-x" onClick={onClose} aria-label={plain(bi('닫기', 'Close'))}>×</button>
      </header>
      <div className="pf-detail__status">
        <span className={`pf-state pf-state--${st}`}><Tx>{STATE_LABEL[st]}</Tx></span>
        <Tx className="pf-muted">{usableNow(i, state.min_confidence) ? bi('대화 추천에 쓰여요', 'Used for suggestions')
          : st === 'rejected' || st === 'hidden' ? bi('추천에 쓰지 않아요', 'Not used for suggestions')
          : bi('근거가 적어 ‘맞아요’ 전에는 추천에 쓰지 않아요', 'Thin evidence: not used for suggestions until answered ‘That\'s me’')}</Tx>
      </div>
      <ValidationButtons value={i.validation} busy={lock} onAnswer={(v) => patch({ validation: v })} />
      {i.description && <p className="pf-detail__desc">{i.description}</p>}
      {((i.quality?.flags as string[] | undefined) ?? []).includes('description_echo') && <p className="pf-muted"><B ko="모델 설명이 이름만 반복해서, 근거 기록을 요약한 문장으로 바꿨어요." en="The model's description only repeated the name, so it was replaced with a summary of the evidence." /></p>}
      <dl className="pf-facts">
        <dt><B ko="근거 등급" en="Evidence level" /></dt>
        <dd><Dots n={strengthDots(i)} /> <Tx inline>{i.user_confirmed ? bi('본인 확인', 'Confirmed by person') : i.confidence_label ? LABEL_TEXT[i.confidence_label] : bi(`값 ${i.confidence.toFixed(2)} (예전 방식)`, `value ${i.confidence.toFixed(2)} (old method)`)}</Tx></dd>
        {reasons.length > 0 && <><dt><B ko="등급 근거" en="Why this level" /></dt><dd>{reasons.map((x, k) => <Fragment key={k}>{k > 0 && ' · '}<Tx inline>{x}</Tx></Fragment>)}</dd></>}
        <dt><B ko="기록" en="Records" /></dt><dd><Tx inline>{evidenceSummary(i)}</Tx> · <Tx inline>{ENGAGEMENT_LABEL[i.engagement_type]}</Tx></dd>
        {(i.includes ?? []).length > 0 && <><dt><B ko="묶인 관심사" en="Grouped interests" /></dt><dd>{i.includes!.join(' · ')}</dd></>}
        {i.related_topics.length > 0 && <><dt><B ko="대화 연결어" en="Conversation links" /></dt><dd>{i.related_topics.join(' · ')}</dd></>}
      </dl>
      {related.length > 0 && (
        <div className="pf-related">
          <h4><B ko="가까운 관심사" en="Nearby interests" /> <span className="pf-muted"><B ko="(이름·연결어·같은 출처·묶음 관계가 비슷한 순)" en="(ordered by similar name, links, shared sources and grouping)" /></span></h4>
          <div>{related.map((r) => (
            <button key={r.interest_id} type="button" className="uv__chip" onClick={() => onPick?.(r.interest_id)}>
              <i className={`uv__dot uv__dot--${r.categories[0]}`} />{r.canonical_name}
            </button>
          ))}</div>
        </div>
      )}
      <h4><B ko="근거 기록" en="Evidence records" /></h4>
      <EvidenceList items={evidence} />
      {i.rationale && <p className="pf-note"><B ko="모델이 쓴 추론 이유(틀릴 수 있어요)" en="The model's reasoning (may be wrong)" inline />: {i.rationale}</p>}
      <div className="pf-actions">
        <button type="button" className="btn btn--small" disabled={lock} title={plain(bi('맞는 관심사지만 대화 추천에는 쓰지 않아요', 'A right interest, but not used for suggestions'))}
          onClick={() => patch({ status: i.status === 'active' ? 'disabled' : 'active' })}>{i.status === 'active' ? <B ko="숨기기" en="Hide" /> : <B ko="숨기기 해제" en="Unhide" />}</button>
        <button type="button" className="btn btn--small" disabled={lock} onClick={() => patch({ visibility: i.visibility === 'private' ? 'shareable' : 'private' })}>
          {i.visibility === 'private' ? <B ko="상대 화면에 공개" en="Show on partner's screen" /> : <B ko="비공개로" en="Make private" />}</button>
        <button type="button" className="btn btn--small" disabled={lock} title={plain(bi('영상만 보는 게 아니라 실제로 하고 있다면', 'If they actually do it, not just watch videos'))}
          onClick={() => patch({ participation_confirmed: i.engagement_type !== 'confirmed_participation' })}>{i.engagement_type === 'confirmed_participation' ? <B ko="직접 참여 취소" en="Undo ‘I do it’" /> : <B ko="직접 해요" en="I do it" />}</button>
        <button type="button" className="btn btn--small" disabled={lock} onClick={() => { const n = askName(bi('관심사 이름', 'Interest name'), i.canonical_name, 40); if (n) patch({ canonical_name: n }) }}><B ko="이름 수정" en="Rename" /></button>
        <button type="button" className="btn btn--small btn--danger" disabled={lock}
          onClick={() => void ask({
            title: bi(`‘${i.canonical_name}’ 삭제`, `Delete ‘${i.canonical_name}’`), confirm: bi('관심사 삭제', 'Delete interest'), danger: true,
            body: <Tx>{bi('잘못 추론된 관심사로 기록해 다시 분석해도 나타나지 않게 해요. 추천에 쓰지 않기만 하려면 ‘숨기기’를 쓰세요.', 'Recorded as a wrongly inferred interest so it won\'t come back on the next analysis. To only keep it out of suggestions, use ‘Hide’.')}</Tx>,
            removes: [bi('이 관심사와 내 답', 'This interest and the answer')], keeps: [bi('다른 관심사', 'Other interests'), bi('이 관심사의 근거였던 시청 기록', 'The watch records behind it')],
          }).then((ok) => ok && void ops.remove(i.interest_id).then(onClose))}><B ko="삭제" en="Delete" /></button>
      </div>
    </aside>
  )
}
