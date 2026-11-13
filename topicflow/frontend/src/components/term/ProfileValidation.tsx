// The person checks what the system inferred from their YouTube data: 맞아요 / 아니에요 / 잘 모르겠어요 per interest.
// Answers are stored on the server (backend usermodel, per profile, revisioned) and survive reloads; they can be changed
// at any time. 아니에요 = never used for recommendations; 잘 모르겠어요 = left as inferred (neither yes nor no).

import { useState } from 'react'
import type { UserInterest, Validation } from '../../api/client'
import { useUserModel } from '../../hooks/useUserModel'
import { CATEGORY_LABEL, VALIDATION_LABEL } from '../../term/model'
import { YouTubeConnect } from './YouTubeConnect'

const SOURCE: Record<string, string> = {
  subscription: '구독', liked_video: '좋아요', playlist_item: '재생목록', watch_history: '시청 기록', search_history: '검색 기록', user_provided: '직접 입력',
}

export function ValidationButtons({ value, busy, onAnswer }: { value: Validation | null; busy: boolean; onAnswer: (v: Validation | 'clear') => void }) {
  return (
    <div className="vb" role="group" aria-label="이 관심사가 맞나요?">
      {(['confirmed', 'rejected', 'unsure'] as Validation[]).map((v) => (
        <button key={v} type="button" className={`vb__btn vb__btn--${v} ${value === v ? 'is-on' : ''}`} aria-pressed={value === v} disabled={busy}
          onClick={() => onAnswer(value === v ? 'clear' : v)}>
          {VALIDATION_LABEL[v]}
        </button>
      ))}
    </div>
  )
}

function Row({ i, busy, onAnswer }: { i: UserInterest; busy: boolean; onAnswer: (v: Validation | 'clear') => void }) {
  const sources = Object.entries(i.evidence_sources).map(([k, n]) => `${SOURCE[k] ?? k} ${n}`).join(' · ')
  return (
    <li className={`pv-item ${i.validation ? `pv-item--${i.validation}` : ''}`}>
      <div className="pv-item__head">
        <strong>{i.canonical_name}</strong>
        <span className="pv-item__meta">{i.categories.map((c) => CATEGORY_LABEL[c] ?? c).join(' · ')}</span>
      </div>
      <p className="pv-item__why">
        {i.origin === 'manual' ? '직접 추가한 관심사' : `근거: ${sources || '없음'} (${i.evidence_count}개)`} · 신뢰도 {Math.round(i.confidence * 100)}%
      </p>
      <ValidationButtons value={i.validation} busy={busy} onAnswer={onAnswer} />
    </li>
  )
}

/** Phone "프로필" tab: pick whose profile, connect YouTube, then answer per interest. */
export function ProfileValidation() {
  const um = useUserModel(true)
  const [showDone, setShowDone] = useState(false)
  const s = um.state
  if (!s) return <section className="pv"><div className="skeleton" aria-busy="true" /><p className="ph-hint">프로필을 불러오는 중…</p></section>
  if (!s.enabled) return <section className="pv"><p className="ph-hint">이 서버에서는 프로필 기능이 꺼져 있어요 (접근 토큰 미설정).</p></section>
  const model = s.model
  const interests = (model?.interests ?? []).filter((i) => i.status === 'active')
  const open = interests.filter((i) => !i.validation)
  const answered = interests.filter((i) => i.validation)
  const building = s.job.status === 'running'
  return (
    <section className="pv">
      <div className="pv-profiles" role="tablist" aria-label="누구의 프로필">
        {s.profiles.map((p) => (
          <button key={p.id} type="button" role="tab" aria-selected={p.id === s.active_id} className={p.id === s.active_id ? 'is-on' : ''}
            disabled={um.busy} onClick={() => p.id !== s.active_id && void um.activateSlot(p.id)}>
            {p.name}
          </button>
        ))}
        <button type="button" className="pv-add" disabled={um.busy || s.profiles.length >= 10}
          onClick={() => { const n = window.prompt('새 프로필 이름 (예: 참가자 B)', ''); if (n?.trim()) void um.createSlot(n.trim().slice(0, 40)) }}>+ 새 프로필</button>
      </div>
      {um.error && <div className="alert" role="alert"><span>{um.error}</span><button type="button" className="alert__close" onClick={um.dismissError} aria-label="닫기">×</button></div>}
      {!s.active_id ? (
        <p className="ph-hint">먼저 프로필을 만들고 YouTube 계정을 연결하세요.</p>
      ) : (
        <>
          <YouTubeConnect compact slotId={s.active_id} returnTo="#phone/profile" />
          {building && <p className="ph-hint" role="status">YouTube 기록에서 관심사를 분석하는 중이에요 ({Math.round(s.job.progress * 100)}%). 몇 분 걸려요.</p>}
          {!model && !building && <p className="ph-hint">아직 관심사 모델이 없어요. YouTube 계정을 연결하면 자동으로 만들어져요.</p>}
          {model && (
            <>
              <p className="pv-progress">
                <b>{answered.length}/{interests.length}</b> 확인함 · 모델 버전 {model.revision}
                <span className="ph-small"> — YouTube 기록에서 추정한 것이라 틀릴 수 있어요. 아니라고 한 관심사는 추천에 쓰지 않아요.</span>
              </p>
              {open.length === 0 && <p className="ph-hint">모든 관심사를 확인했어요. 언제든 답을 바꿀 수 있어요.</p>}
              <ul className="pv-list">{open.map((i) => <Row key={i.interest_id} i={i} busy={um.busy} onAnswer={(v) => void um.patch(i.interest_id, { validation: v })} />)}</ul>
              {answered.length > 0 && (
                <>
                  <button type="button" className="ph-link" onClick={() => setShowDone((x) => !x)} aria-expanded={showDone}>
                    확인한 관심사 {answered.length}개 {showDone ? '접기' : '보기 · 답 바꾸기'}
                  </button>
                  {showDone && <ul className="pv-list">{answered.map((i) => <Row key={i.interest_id} i={i} busy={um.busy} onAnswer={(v) => void um.patch(i.interest_id, { validation: v })} />)}</ul>}
                </>
              )}
            </>
          )}
        </>
      )}
    </section>
  )
}
