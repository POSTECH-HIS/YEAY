// Dashboard "프로필" tab: one person's interest profile as a workspace.
//   header     whose profile, how it was built (interest profiler vs the retired pipeline), version, answer progress
//   관심사      the fixed five categories as a board: compact rows, one-click answers, state filter; detail panel with
//              the evidence (real records), what the strength rests on, the model's wording (marked as such), actions
//   지도        the same interests on a map drawn only from profile data (categories, roll-up members)
//   데이터·분석  Takeout upload (main input), YouTube account (extra), sources, analysis stages
//   버전        every build / edit, never overwritten

import { useEffect, useMemo, useState, type ChangeEvent } from 'react'
import type { ConfirmSpec } from '../ConfirmDialog'
import { useConfirm } from '../../hooks/useConfirm'
import { AnalysisPanel } from './AnalysisPanel'
import { ValidationButtons } from './ProfileValidation'
import { YouTubeConnect } from './YouTubeConnect'
import { InterestUniverse } from './InterestUniverse'
import type { Category, Evidence, InterestPatch, TakeoutSummary, UserInterest, UserModelState } from '../../api/client'
import { useUserModel } from '../../hooks/useUserModel'
import { jobExplaining } from '../../usermodel/job'
import {
  CATEGORY_HINT,
  CATEGORY_LABEL,
  CATEGORY_ORDER,
  ENGAGEMENT_LABEL,
  coverageText,
  EVIDENCE_KIND_LABEL,
  LABEL_TEXT,
  SOURCE_LABEL,
  STATE_LABEL,
  STATE_ORDER,
  evidenceSummary,
  interestState,
  stateCounts,
  strengthDots,
  strengthReasons,
  usableNow,
  type InterestState,
} from '../../usermodel/view'

type Ops = ReturnType<typeof useUserModel>
type Ask = (spec: ConfirmSpec) => Promise<boolean>

function analysing(ops: Ops): boolean {
  return ops.job?.status === 'running' || ops.job?.status === 'cancelling'
}
/** Answers and edits wait for a running analysis, except while it only writes descriptions (profile already saved). */
function editsLocked(ops: Ops): boolean {
  return analysing(ops) && !jobExplaining(ops.job)
}
type View = 'board' | 'map' | 'data' | 'versions'

function formatDate(iso: string | null | undefined) {
  return iso ? new Date(iso).toLocaleDateString('ko-KR') : '—'
}

function askName(message: string, initial: string, max = 20) {
  const name = window.prompt(message, initial)?.trim()
  return name ? name.slice(0, max) : null
}

// ---------------------------------------------------------------- header

function Header({ state, ops, view, setView }: { state: UserModelState; ops: Ops; view: View; setView: (v: View) => void }) {
  const model = state.model
  const counts = stateCounts(model?.interests ?? [])
  const total = model?.interests.length ?? 0
  const answered = total - counts.unanswered - counts.hidden
  const active = state.profiles.find((p) => p.id === state.active_id)
  const building = analysing(ops)
  const job = ops.job
  const activeStage = job?.stages?.find((x) => x.state === 'active')
  return (
    <section className="pf-head">
      <div className="pf-head__row">
        <div className="pf-slots" role="radiogroup" aria-label="누구의 프로필">
          {state.profiles.map((p) => (
            <button key={p.id} type="button" role="radio" aria-checked={p.id === state.active_id} className={p.id === state.active_id ? 'is-on' : ''}
              disabled={ops.busy} onClick={() => p.id !== state.active_id && void ops.activateSlot(p.id)}>
              {p.name}<span className="pf-slots__n">{p.building ? '분석 중' : p.has_model ? p.interest_count : '—'}</span>
            </button>
          ))}
          <button type="button" className="pf-slots__add" disabled={ops.busy || state.profiles.length >= 10}
            onClick={() => { const n = askName('새 프로필 이름 (예: 참가자 B)', `참가자 ${state.profiles.length + 1}`); if (n) void ops.createSlot(n) }}>+ 프로필</button>
        </div>
        {active && (
          <div className="pf-head__tools">
            <button type="button" className="link" disabled={ops.busy} onClick={() => { const n = askName('프로필 이름', active.name); if (n) void ops.renameSlot(active.id, n) }}>이름 변경</button>
          </div>
        )}
      </div>
      {model ? (
        <div className="pf-summary">
          <div className="pf-stat"><span className="pf-stat__v">{total}</span><span className="pf-stat__k">관심사</span></div>
          <div className="pf-stat"><span className="pf-stat__v">{answered}<small>/{total - counts.hidden}</small></span><span className="pf-stat__k">본인 확인</span></div>
          <div className="pf-stat"><span className="pf-stat__v">{(model.interests ?? []).filter((i) => usableNow(i, state.min_confidence)).length}</span><span className="pf-stat__k">추천에 쓰임</span></div>
          <div className="pf-stat"><span className="pf-stat__v">v{model.revision}</span><span className="pf-stat__k">프로필 버전</span></div>
          <div className="pf-engine">
            {model.build.engine
              ? <span className="pf-muted">{formatDate(model.updated_at ?? model.created_at)} 분석{model.build.data_first ? ` · 기록 ${formatDate(model.build.data_first)} ~ ${formatDate(model.build.data_last)}` : ''}</span>
              : <span className="pf-muted"><span className="pf-badge pf-badge--warn">예전 방식</span> 2026-11-18 이전 결과 — Takeout을 올리면 새로 분석해요</span>}
          </div>
        </div>
      ) : (
        <p className="pf-muted">{!state.active_id ? '먼저 프로필을 만드세요 (한 사람에 하나).' : building ? '분석이 끝나면 관심사가 여기에 나타나요.' : state.inputs.takeout ? '아직 관심사가 없어요. ‘데이터·분석’에서 분석을 시작할 수 있어요.' : '아직 관심사가 없어요. ‘데이터·분석’에서 Takeout 시청 기록을 올려 주세요.'}</p>
      )}
      {building && job && (
        <button type="button" className="pf-jobline" onClick={() => setView('data')}>
          <span className="an__dot an__dot--run" aria-hidden />
          {job.status === 'cancelling' ? '분석 취소하는 중' : job.waiting === 'model_busy' ? '분석 대기 — 분석 모델을 다른 분석이 쓰는 중' : job.waiting ? '분석 잠시 멈춤 — 대화 녹음 중' : `분석 중 · ${activeStage?.label ?? job.stage ?? ''}${activeStage?.total ? ` ${activeStage.done}/${activeStage.total}` : ''}`}
          <span className="pf-jobline__go">자세히</span>
        </button>
      )}
      <nav className="pf-tabs" aria-label="프로필 보기">
        {([['board', '관심사'], ['map', '관심사 지도'], ['data', '데이터·분석'], ['versions', '버전']] as const).map(([v, label]) => (
          <button key={v} type="button" className={view === v ? 'is-on' : ''} aria-current={view === v ? 'page' : undefined} onClick={() => setView(v)}>{label}</button>
        ))}
      </nav>
    </section>
  )
}

// ---------------------------------------------------------------- board

function Dots({ n }: { n: number }) {
  return <span className="pf-dots" aria-label={`근거 등급 ${n}/3`}>{[1, 2, 3].map((k) => <i key={k} className={k <= n ? 'on' : ''} />)}</span>
}

function QuickAnswer({ i, busy, onPatch }: { i: UserInterest; busy: boolean; onPatch: (p: InterestPatch) => void }) {
  const v = i.validation
  return (
    <span className="pf-quick" role="group" aria-label={`${i.canonical_name}: 맞나요?`} onClick={(e) => e.stopPropagation()}>
      {([['confirmed', '맞아요'], ['unsure', '모름'], ['rejected', '아니에요']] as const).map(([val, label]) => (
        <button key={val} type="button" className={`pf-quick__${val} ${v === val ? 'is-on' : ''}`} aria-pressed={v === val} disabled={busy}
          onClick={() => onPatch({ validation: v === val ? 'clear' : val })}>{label}</button>
      ))}
    </span>
  )
}

function Row({ i, selected, busy, onSelect, onPatch }: { i: UserInterest; selected: boolean; busy: boolean; onSelect: () => void; onPatch: (p: InterestPatch) => void }) {
  const st = interestState(i)
  return (
    <li className={`pf-row pf-row--${st} ${selected ? 'is-selected' : ''}`}>
      <button type="button" className="pf-row__main" onClick={onSelect} aria-expanded={selected}>
        <span className="pf-row__name">{i.canonical_name}{(i.aliases ?? []).length > 0 && <small> {i.aliases!.slice(0, 2).join(', ')}</small>}</span>
        <Dots n={strengthDots(i)} />
      </button>
      {/* unanswered: answer right here; answered / hidden: the answer, changeable in the detail panel */}
      {st === 'unanswered' ? <QuickAnswer i={i} busy={busy} onPatch={onPatch} /> : <span className={`pf-state pf-state--${st}`}>{STATE_LABEL[st]}</span>}
    </li>
  )
}

function Board({ state, ops, selected, onSelect }: { state: UserModelState; ops: Ops; selected: string | null; onSelect: (id: string | null) => void }) {
  const [filter, setFilter] = useState<InterestState | 'all'>('all')
  const interests = useMemo(() => state.model?.interests ?? [], [state.model])
  const counts = stateCounts(interests)
  const lock = ops.busy || editsLocked(ops)
  const shown = interests.filter((i) => filter === 'all' || interestState(i) === filter)
  return (
    <>
      <div className="pf-filter" role="radiogroup" aria-label="상태로 거르기">
        {(['all', ...STATE_ORDER] as const).map((f) => (
          <button key={f} type="button" role="radio" aria-checked={filter === f} className={filter === f ? 'is-on' : ''} onClick={() => setFilter(f)}>
            {f === 'all' ? '전체' : STATE_LABEL[f]} <span>{f === 'all' ? interests.length : counts[f]}</span>
          </button>
        ))}
      </div>
      <div className="pf-board">
        {CATEGORY_ORDER.map((c) => {
          const items = shown.filter((i) => i.categories[0] === c).sort((a, b) => (b.support_days ?? 0) - (a.support_days ?? 0) || b.confidence - a.confidence)
          return (
            <section key={c} className="pf-cat" aria-label={CATEGORY_LABEL[c]}>
              <header className={`pf-cat__head pf-cat__head--${c}`}><h3>{CATEGORY_LABEL[c]}</h3><span>{items.length}</span></header>
              {items.length === 0 ? <p className="pf-empty">{filter === 'all' ? CATEGORY_HINT[c] : '해당 없음'}</p> : (
                <ul className="pf-rows">
                  {items.map((i) => <Row key={i.interest_id} i={i} selected={selected === i.interest_id} busy={lock}
                    onSelect={() => onSelect(selected === i.interest_id ? null : i.interest_id)} onPatch={(p) => void ops.patch(i.interest_id, p)} />)}
                </ul>
              )}
            </section>
          )
        })}
      </div>
      <AddInterest busy={lock} onAdd={(name, cats, p) => void ops.add({ canonical_name: name, categories: cats, participation_confirmed: p })} />
    </>
  )
}

// ---------------------------------------------------------------- detail panel

const VIA_LABEL: Record<string, string> = { oauth: 'YouTube 계정', takeout: 'Takeout', api_file: 'API 파일 (예전)', user_list: '직접 입력 (예전)' }

function EvidenceList({ items }: { items: Evidence[] | undefined }) {
  if (!items) return <p className="pf-muted">근거를 불러오는 중…</p>
  if (!items.length) return <p className="pf-muted">연결된 기록이 없어요 (직접 추가한 관심사).</p>
  return (
    <ul className="pf-evidence">
      {items.slice(0, 12).map((e) => (
        <li key={e.evidence_id}>
          <span className="pf-evidence__kind">{e.kind ? EVIDENCE_KIND_LABEL[e.kind] : SOURCE_LABEL[e.source_type]}</span>
          <span className="pf-evidence__title">{e.url ? <a href={e.url} target="_blank" rel="noopener noreferrer">{e.title}</a> : e.title}</span>
          {e.kind === 'video' && e.channel_title && <span className="pf-muted">{e.channel_title}</span>}
          {e.kind !== 'video' && e.detail && <span className="pf-muted pf-evidence__detail">{e.detail}</span>}
          <span className="pf-evidence__num">
            {e.active_days != null && !['liked', 'saved', 'subscription'].includes(e.kind ?? '') ? `${e.active_days}일 · ${e.plays}회` : formatDate(e.timestamp)}
            {e.collected_via ? ` · ${VIA_LABEL[e.collected_via] ?? e.collected_via}` : ''}
          </span>
        </li>
      ))}
      {items.length > 12 && <li className="pf-muted">외 {items.length - 12}개</li>}
    </ul>
  )
}

function Detail({ i, state, ops, ask, onClose, related = [], onPick }: {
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
    <aside className="pf-detail" aria-label={`${i.canonical_name} 자세히`}>
      <header className="pf-detail__head">
        <div>
          <p className="pf-muted">{CATEGORY_LABEL[i.categories[0]]}{i.sub_category ? ` · ${i.sub_category}` : ''}{i.culture && i.culture !== i.sub_category ? ` · ${i.culture}` : ''}</p>
          <h3>{i.canonical_name}</h3>
          {(i.aliases ?? []).length > 0 && <p className="pf-muted">다른 이름: {i.aliases!.join(', ')}</p>}
        </div>
        <button type="button" className="pf-x" onClick={onClose} aria-label="닫기">×</button>
      </header>
      <div className="pf-detail__status">
        <span className={`pf-state pf-state--${st}`}>{STATE_LABEL[st]}</span>
        <span className="pf-muted">{usableNow(i, state.min_confidence) ? '대화 추천에 쓰여요' : st === 'rejected' || st === 'hidden' ? '추천에 쓰지 않아요' : '근거가 적어 ‘맞아요’ 전에는 추천에 쓰지 않아요'}</span>
      </div>
      <ValidationButtons value={i.validation} busy={lock} onAnswer={(v) => patch({ validation: v })} />
      {i.description && <p className="pf-detail__desc">{i.description}</p>}
      {((i.quality?.flags as string[] | undefined) ?? []).includes('description_echo') && <p className="pf-muted">모델 설명이 이름만 반복해서, 근거 기록을 요약한 문장으로 바꿨어요.</p>}
      <dl className="pf-facts">
        <dt>근거 등급</dt>
        <dd><Dots n={strengthDots(i)} /> {i.user_confirmed ? '본인 확인' : i.confidence_label ? LABEL_TEXT[i.confidence_label] : `값 ${i.confidence.toFixed(2)} (예전 방식)`}</dd>
        {reasons.length > 0 && <><dt>등급 근거</dt><dd>{reasons.join(' · ')}</dd></>}
        <dt>기록</dt><dd>{evidenceSummary(i)} · {ENGAGEMENT_LABEL[i.engagement_type]}</dd>
        {(i.includes ?? []).length > 0 && <><dt>묶인 관심사</dt><dd>{i.includes!.join(' · ')}</dd></>}
        {i.related_topics.length > 0 && <><dt>대화 연결어</dt><dd>{i.related_topics.join(' · ')}</dd></>}
      </dl>
      {related.length > 0 && (
        <div className="pf-related">
          <h4>가까운 관심사 <span className="pf-muted">(이름·연결어·같은 출처·묶음 관계가 비슷한 순)</span></h4>
          <div>{related.map((r) => (
            <button key={r.interest_id} type="button" className="uv__chip" onClick={() => onPick?.(r.interest_id)}>
              <i className={`uv__dot uv__dot--${r.categories[0]}`} />{r.canonical_name}
            </button>
          ))}</div>
        </div>
      )}
      <h4>근거 기록</h4>
      <EvidenceList items={evidence} />
      {i.rationale && <p className="pf-note">모델이 쓴 추론 이유(틀릴 수 있어요): {i.rationale}</p>}
      <div className="pf-actions">
        <button type="button" className="btn btn--small" disabled={lock} title="맞는 관심사지만 대화 추천에는 쓰지 않아요"
          onClick={() => patch({ status: i.status === 'active' ? 'disabled' : 'active' })}>{i.status === 'active' ? '숨기기' : '숨기기 해제'}</button>
        <button type="button" className="btn btn--small" disabled={lock} onClick={() => patch({ visibility: i.visibility === 'private' ? 'shareable' : 'private' })}>
          {i.visibility === 'private' ? '상대 화면에 공개' : '비공개로'}</button>
        <button type="button" className="btn btn--small" disabled={lock} title="영상만 보는 게 아니라 실제로 하고 있다면"
          onClick={() => patch({ participation_confirmed: i.engagement_type !== 'confirmed_participation' })}>{i.engagement_type === 'confirmed_participation' ? '직접 참여 취소' : '직접 해요'}</button>
        <button type="button" className="btn btn--small" disabled={lock} onClick={() => { const n = askName('관심사 이름', i.canonical_name, 40); if (n) patch({ canonical_name: n }) }}>이름 수정</button>
        <button type="button" className="btn btn--small btn--danger" disabled={lock}
          onClick={() => void ask({
            title: `‘${i.canonical_name}’ 삭제`, confirm: '관심사 삭제', danger: true,
            body: '잘못 추론된 관심사로 기록해 다시 분석해도 나타나지 않게 해요. 추천에 쓰지 않기만 하려면 ‘숨기기’를 쓰세요.',
            removes: ['이 관심사와 내 답'], keeps: ['다른 관심사', '이 관심사의 근거였던 시청 기록'],
          }).then((ok) => ok && void ops.remove(i.interest_id).then(onClose))}>삭제</button>
      </div>
    </aside>
  )
}

function AddInterest({ busy, onAdd }: { busy: boolean; onAdd: (name: string, cats: Category[], participation: boolean) => void }) {
  const [name, setName] = useState('')
  const [cat, setCat] = useState<Category>('hobbies_activities')
  const [participation, setParticipation] = useState(false)
  return (
    <form className="pf-add" onSubmit={(e) => { e.preventDefault(); if (name.trim()) { onAdd(name.trim(), [cat], participation); setName('') } }}>
      <input value={name} maxLength={40} placeholder="빠진 관심사 직접 추가 (예: 보드게임)" onChange={(e) => setName(e.target.value)} aria-label="추가할 관심사" />
      <select value={cat} onChange={(e) => setCat(e.target.value as Category)} aria-label="카테고리">
        {CATEGORY_ORDER.map((c) => <option key={c} value={c}>{CATEGORY_LABEL[c]}</option>)}
      </select>
      <label className="pf-muted"><input type="checkbox" checked={participation} onChange={(e) => setParticipation(e.target.checked)} /> 직접 해요</label>
      <button type="submit" className="btn btn--small" disabled={busy || !name.trim()}>추가</button>
    </form>
  )
}

// ---------------------------------------------------------------- data & analysis

const EXCLUDED_LABEL: Record<string, string> = { ad: '광고', out_of_range: '분석 기간 밖', unavailable: '삭제·비공개 영상' }

function TakeoutStatus({ t }: { t: TakeoutSummary }) {
  const excluded = Object.entries(t.excluded).map(([k, n]) => `${EXCLUDED_LABEL[k] ?? k} ${n}`).join(', ')
  return (
    <div className="pf-takeout">
      <dl className="pf-facts">
        <dt>올린 시각</dt><dd>{new Date(t.uploaded_at).toLocaleString('ko-KR')}</dd>
        <dt>읽은 기록</dt><dd>{t.parsed.toLocaleString()}개{t.failed > 0 ? ` (읽지 못함 ${t.failed})` : ''} · 파일 범위 {formatDate(t.earliest)} ~ {formatDate(t.latest)}</dd>
        <dt>분석에 쓰는 기록</dt><dd><b>{t.kept.toLocaleString()}개</b> — YouTube {(t.kept_by_product.youtube ?? 0).toLocaleString()}, YouTube Music {(t.kept_by_product.youtube_music ?? 0).toLocaleString()}{excluded && ` · 제외 ${excluded}`}</dd>
      </dl>
      {t.coverage_warnings.length > 0 && <p className="pf-alert pf-alert--soft">기록이 분석 기간을 다 덮지 않아요 — {t.coverage_warnings.map(coverageText).join(' · ')}</p>}
    </div>
  )
}

function DataView({ state, ops, ask }: { state: UserModelState; ops: Ops; ask: Ask }) {
  const running = analysing(ops)
  const anyBuilding = running || !!ops.jobState?.building_slot || state.profiles.some((p) => p.building)
  const lock = ops.busy || anyBuilding || !!state.live_conversation
  const onFile = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (file) void ops.uploadTakeout(file)
  }
  const model = state.model
  const takeout = state.inputs.takeout
  const name = state.profiles.find((p) => p.id === state.active_id)?.name ?? '이 프로필'
  const job = ops.job ?? state.job
  return (
    <div className="pf-data">
      <div className="pf-data__main">
        <AnalysisPanel state={state} job={job} jobState={ops.jobState} link={ops.link} busy={ops.busy}
          onCancel={() => void ask({
            title: '분석을 취소할까요?', confirm: '분석 취소',
            body: '진행 중인 모델 호출을 끊고 분석을 멈춰요.',
            removes: ['이번 분석의 남은 진행'],
            keeps: [model ? `지금 프로필 v${model.revision} (그대로 대화 추천에 쓰여요)` : '저장된 기록', '지금까지 받은 모델 답 (다시 분석하면 다시 써요)'],
          }).then((ok) => ok && void ops.cancelBuild())}
          onRebuild={() => void ask({
            title: model ? '다시 분석할까요?' : '분석을 시작할까요?', confirm: model ? '다시 분석' : '분석 시작',
            body: `서버의 로컬 모델(${state.engine.model ?? '—'})이 저장된 시청 기록${state.inputs.account_records ? '과 계정 기록' : ''}을 읽고 관심사를 찾아요. 이 서버에서는 수십 분 걸릴 수 있고, 창을 닫아도 계속돼요.`,
            keeps: model ? [`지금 프로필 v${model.revision} (새 분석이 끝날 때까지 쓰이고, 버전 기록에 남아요)`, '내 답·이름 수정·삭제한 관심사'] : undefined,
          }).then((ok) => ok && void ops.rebuild())} />

        <section className="pf-sect" aria-labelledby="src-title">
          <h3 id="src-title">분석하는 데이터</h3>
          <div className="pf-src">
            <div className="pf-src__head">
              <b>Google Takeout 시청 기록</b>
              <span className="pf-muted">분석 기간 {state.engine.period ? `${state.engine.period[0]} ~ ${state.engine.period[1]}` : '—'}</span>
            </div>
            <p className="pf-muted">YouTube API로는 시청 기록을 읽을 수 없어서, 본인이 Google Takeout에서 내려받은 시청 기록을 써요. 올린 파일은 읽은 직후 지우고, 분석 기간 안의 영상·채널·날짜만 저장해요.</p>
            {takeout ? <TakeoutStatus t={takeout} /> : <p className="pf-muted">아직 올린 시청 기록이 없어요.</p>}
            <div className="pf-actions">
              <label className={`btn ${takeout ? '' : 'btn--primary'} pf-upload ${lock ? 'is-disabled' : ''}`}>
                {takeout ? '새 파일로 바꾸기' : 'Takeout 파일 올리기'}
                <input type="file" accept=".zip,.html,application/zip,text/html" onChange={onFile} disabled={lock} hidden />
              </label>
              <TakeoutGuide period={state.engine.period} />
            </div>
            {ops.busy && !running && <p className="pf-muted" role="status">올리는 중… 파일을 읽고 분석 기간의 기록만 저장해요. 올린 뒤 분석이 바로 시작돼요.</p>}
          </div>
          <div className="pf-src">
            <div className="pf-src__head"><b>YouTube 계정 연결</b><span className="pf-muted">선택 · 읽기 전용</span></div>
            <YouTubeConnect slotId={state.active_id} returnTo="#operator/profile" />
            {state.inputs.account_records > 0 && <p className="pf-muted">계정에서 읽은 기록 {state.inputs.account_records}개가 같은 분석에 함께 쓰여요.</p>}
          </div>
        </section>
      </div>

      <aside className="pf-sect pf-privacy" aria-labelledby="priv-title">
        <h3 id="priv-title">데이터와 개인정보</h3>
        <ul className="pf-stored">
          <li><b>시청 기록</b> 분석 기간 안의 영상·채널·날짜만 이 서버에 저장해요. 올린 원본 파일은 바로 지워요.</li>
          <li><b>관심사와 근거</b> 이 운영자 화면에서만 보여요. 숨기거나 ‘아니에요’로 답한 관심사는 추천에 쓰지 않아요.</li>
          <li><b>두 사람이 보는 휴대폰</b> 추천 주제와 그 이유(연결된 관심사 이름, 대화 문장)만 보여요. 관심사 목록과 시청 기록은 보이지 않아요.</li>
          <li><b>YouTube 계정</b> 읽기 전용 권한(youtube.readonly)만 써요. 토큰은 이 서버의 비공개 파일에 있어요.</li>
          <li><b>대화</b> 전사와 추천은 서버의 세션 기록에 남고, 음성 원본은 저장하지 않아요.</li>
        </ul>
        <h4>지우기</h4>
        <ul className="pf-deletes">
          <li>
            <div><b>시청 기록 삭제</b><span>저장된 시청 기록{takeout ? ` ${takeout.kept.toLocaleString()}개` : ''}과 모델 답 저장분을 지워요. 관심사와 내 답은 남아요.</span></div>
            <button type="button" className="btn btn--small btn--danger" disabled={ops.busy || !takeout}
              onClick={() => void ask({
                title: '시청 기록을 삭제할까요?', confirm: '시청 기록 삭제', danger: true,
                removes: ['서버에 저장된 분석 기간의 시청 기록', '모델 답 저장분(다음 분석은 처음부터)'],
                keeps: ['관심사, 근거 요약, 내 답', '버전 기록', 'YouTube 계정 연결'],
                body: running ? '진행 중인 분석도 멈춰요.' : undefined,
              }).then((ok) => ok && void ops.deleteTakeout())}>삭제</button>
          </li>
          <li>
            <div><b>YouTube 연결 해제</b><span>위 ‘YouTube 계정 연결’에서 해요. 서버의 토큰을 지우고 Google에 권한 취소를 요청하며, Google의 답(취소됨 / 이미 만료 / 실패)을 따로 알려 드려요.</span></div>
          </li>
          <li>
            <div><b>관심사 데이터 삭제</b><span>‘{name}’의 관심사·버전·시청 기록·계정 기록을 모두 지워요. 프로필 이름은 남아요.</span></div>
            <button type="button" className="btn btn--small btn--danger" disabled={ops.busy || (!model && !takeout && !state.inputs.account_records)}
              onClick={() => void ask({
                title: `‘${name}’의 데이터를 삭제할까요?`, confirm: '데이터 삭제', danger: true,
                removes: ['관심사와 근거, 내 답', '모든 버전 기록', '저장된 시청 기록과 계정 기록', '모델 답 저장분, 관심사 지도 배치'],
                keeps: ['프로필 이름', 'YouTube 계정 연결 (따로 해제)', '지난 대화 기록'],
              }).then((ok) => ok && void ops.deleteData())}>삭제</button>
          </li>
          {state.active_id && (
            <li>
              <div><b>프로필 삭제</b><span>프로필과 그 데이터를 모두 지우고, 연결된 YouTube 권한 취소를 Google에 요청해요.</span></div>
              <button type="button" className="btn btn--small btn--danger" disabled={ops.busy}
                onClick={() => void ask({
                  title: `‘${name}’ 프로필을 삭제할까요?`, confirm: '프로필 삭제', danger: true,
                  removes: ['프로필과 그 모든 데이터', '이 서버의 YouTube 토큰 (Google 권한 취소도 요청)'],
                  keeps: ['지난 대화 기록 (기록 탭에서 따로 삭제)', '다른 프로필'],
                }).then((ok) => ok && void ops.deleteSlot(state.active_id!))}>삭제</button>
            </li>
          )}
          <li>
            <div><b>대화 기록 삭제</b><span>기록 탭에서 세션마다 지워요 (전사, 추천, 그 세션의 휴대폰 연결).</span></div>
            <a className="btn btn--small" href="#operator/history">기록 탭</a>
          </li>
        </ul>
      </aside>
    </div>
  )
}

function TakeoutGuide({ period }: { period: string[] | null }) {
  return (
    <details className="pf-guide">
      <summary>파일 받는 방법</summary>
      <ol>
        <li><b>takeout.google.com</b>에 본인 계정으로 로그인 (분석 기간 {period ? `${period[0]} ~ ${period[1]}` : ''}에 쓴 계정, 시청 기록 ‘사용’ 상태).</li>
        <li><b>모두 선택 해제</b> → <b>YouTube 및 YouTube Music</b>만 체크 → <b>포함된 모든 YouTube 데이터</b>에서 <b>기록</b>만 → 형식 <b>HTML</b>.</li>
        <li><b>내보내기 생성</b>(이메일 링크, 1회, .zip) — 몇 분~몇 시간.</li>
        <li>zip을 <b>풀지 말고</b> 올려요. 풀렸다면 <code>시청 기록.html</code> / <code>watch-history.html</code>.</li>
      </ol>
    </details>
  )
}

// ---------------------------------------------------------------- versions

const ACTION_LABEL: Record<string, string> = { build: '분석', migrated: '이전 형식에서 옮김', patch: '답·수정', add: '직접 추가', remove: '삭제', describe: '설명 추가' }

function Versions({ current, ops }: { current: number; ops: Ops }) {
  const { versions, loadVersions } = ops
  useEffect(() => {
    void loadVersions()
  }, [loadVersions, current])
  return (
    <section className="pf-card">
      <h3>프로필 버전</h3>
      <p className="pf-muted">분석하거나 답을 바꿀 때마다 새 버전이 저장되고 이전 버전은 덮어쓰지 않아요. 추천마다 그때 쓴 버전이 기록돼요.</p>
      {!versions ? <p className="pf-muted">불러오는 중…</p> : (
        <table className="pf-table">
          <thead><tr><th>버전</th><th>시각</th><th>무엇</th><th>관심사</th><th>답한 것</th><th>추론</th></tr></thead>
          <tbody>
            {versions.map((v) => (
              <tr key={v.revision} className={v.revision === current ? 'is-current' : ''}>
                <td>v{v.revision}{v.revision === current ? ' · 지금' : ''}</td><td>{new Date(v.at).toLocaleString('ko-KR')}</td>
                <td>{ACTION_LABEL[v.action] ?? v.action}</td><td>{v.interest_count}</td><td>{v.validated_count}</td>
                <td>{v.engine ?? '예전 방식'}{v.model ? ` · ${v.model}` : ''}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}

// ---------------------------------------------------------------- page

export function UserModelView({ focus = null, liveUsed = [] }: {
  focus?: string | null // an interest to centre on (from a recommendation's explanation)
  liveUsed?: { ref: string; id: string }[] // interests the current recommendations used, per profile slot
} = {}) {
  const ops = useUserModel(true)
  const { state, error } = ops
  const [dialog, ask] = useConfirm()
  const [view, setView] = useState<View>(focus ? 'map' : 'board')
  const [selected, setSelected] = useState<string | null>(null)
  const [neighbours, setNeighbours] = useState<Record<string, string[]>>({}) // from the Interest Universe layout

  if (!state) return <div className="pf">{error ? <p className="pf-alert">{error}</p> : <div className="skeleton" aria-busy="true" />}</div>
  if (!state.enabled) {
    return (
      <div className="pf">
        <section className="pf-card"><h3>YouTube 관심사 프로필</h3>
          <p>개인 데이터 보호를 위해 서버에 <code>TOPICFLOW_ACCESS_TOKEN</code>이 설정된 경우에만 프로필 기능이 켜져요. 없어도 대화 기반 추천은 그대로 쓸 수 있어요.</p></section>
      </div>
    )
  }
  const model = state.model
  const current = model?.interests.find((i) => i.interest_id === selected) ?? null
  return (
    <div className="pf">
      {error && <div className="pf-alert" role="alert"><span>{error}</span><button type="button" className="pf-x" onClick={ops.dismissError} aria-label="닫기">×</button></div>}
      {ops.notice && <div className={`pf-alert ${ops.notice.warn ? 'pf-alert--soft' : 'pf-alert--ok'}`} role="status"><span>{ops.notice.text}</span><button type="button" className="pf-x" onClick={ops.dismissNotice} aria-label="닫기">×</button></div>}
      {dialog}
      <Header state={state} ops={ops} view={view} setView={setView} />
      {view === 'data' && <DataView state={state} ops={ops} ask={ask} />}
      {view === 'versions' && (model ? <Versions current={model.revision} ops={ops} /> : <p className="pf-muted">아직 버전이 없어요.</p>)}
      {(view === 'board' || view === 'map') && (!model ? (
        <section className="pf-card pf-empty-state">
          <h3>아직 관심사가 없어요</h3>
          <p className="pf-muted">본인의 Google Takeout 시청 기록을 올리면 서버의 로컬 모델이 관심사를 찾고, 각 관심사의 실제 근거 기록을 보여 드려요.</p>
          <button type="button" className="btn btn--primary" onClick={() => setView('data')}>데이터 올리러 가기</button>
        </section>
      ) : (
        <div className={`pf-work ${current ? 'has-detail' : ''}`}>
          <div className="pf-work__main">
            {view === 'board'
              ? <Board state={state} ops={ops} selected={selected} onSelect={setSelected} />
              : <InterestUniverse interests={model.interests} revision={model.revision} min={state.min_confidence} selected={selected}
                  onSelect={setSelected} onNeighbours={setNeighbours} focus={focus}
                  highlight={liveUsed.filter((x) => x.ref === state.active_id).map((x) => x.id)} />}
            <p className="pf-foot">{model.note} 근거 등급(●●●)은 확률이 아니라 근거의 양과 다양성이에요.</p>
          </div>
          {current && <Detail key={current.interest_id} i={current} state={state} ops={ops} ask={ask} onClose={() => setSelected(null)}
            related={(neighbours[current.interest_id] ?? []).map((id) => model.interests.find((x) => x.interest_id === id)).filter((x): x is UserInterest => !!x)}
            onPick={setSelected} />}
        </div>
      ))}
    </div>
  )
}
