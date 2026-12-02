// Dashboard "프로필" tab: one person's interest profile as a workspace.
//   header     whose profile, how it was built (interest profiler vs the retired pipeline), version, answer progress
//   관심사      the fixed five categories as a board: compact rows, one-click answers, state filter; detail panel with
//              the evidence (real records), what the strength rests on, the model's wording (marked as such), actions
//   지도        the same interests on a map drawn only from profile data (categories, roll-up members)
//   데이터·분석  Takeout upload (main input), YouTube account (extra), sources, analysis stages
//   버전        every build / edit, never overwritten

import { Fragment, useEffect, useMemo, useState, type ChangeEvent } from 'react'
import type { ConfirmSpec } from '../ConfirmDialog'
import { useConfirm } from '../../hooks/useConfirm'
import { AnalysisPanel } from './AnalysisPanel'
import { AnalysisModelChoice } from './AnalysisModelChoice'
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
import { bi, koOf, parts, plain, serverText } from '../../i18n'
import { B, Tx } from '../Tx'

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

const enOf = (s: string) => parts(s).en || parts(s).ko

function askName(message: string, initial: string, max = 20) {
  const name = window.prompt(plain(message), initial)?.trim()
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
        <div className="pf-slots" role="radiogroup" aria-label={plain(bi('누구의 프로필', 'Whose profile'))}>
          {state.profiles.map((p) => (
            <button key={p.id} type="button" role="radio" aria-checked={p.id === state.active_id} className={p.id === state.active_id ? 'is-on' : ''}
              disabled={ops.busy} onClick={() => p.id !== state.active_id && void ops.activateSlot(p.id)}>
              {p.name}<span className="pf-slots__n">{p.building ? <B ko="분석 중" en="Analysing" inline /> : p.has_model ? p.interest_count : '—'}</span>
            </button>
          ))}
          <button type="button" className="pf-slots__add" disabled={ops.busy || state.profiles.length >= 10}
            onClick={() => { const n = askName(bi('새 프로필 이름 (예: 참가자 B)', 'New profile name (e.g. Participant B)'), `참가자 ${state.profiles.length + 1}`); if (n) void ops.createSlot(n) }}>+ <B ko="프로필" en="Profile" inline /></button>
        </div>
        {active && (
          <div className="pf-head__tools">
            <button type="button" className="link" disabled={ops.busy} onClick={() => { const n = askName(bi('프로필 이름', 'Profile name'), active.name); if (n) void ops.renameSlot(active.id, n) }}><B ko="이름 변경" en="Rename" inline /></button>
          </div>
        )}
      </div>
      {model ? (
        <div className="pf-summary">
          <div className="pf-stat"><span className="pf-stat__v">{total}</span><span className="pf-stat__k"><B ko="관심사" en="Interests" /></span></div>
          <div className="pf-stat"><span className="pf-stat__v">{answered}<small>/{total - counts.hidden}</small></span><span className="pf-stat__k"><B ko="본인 확인" en="Confirmed by person" /></span></div>
          <div className="pf-stat"><span className="pf-stat__v">{(model.interests ?? []).filter((i) => usableNow(i, state.min_confidence)).length}</span><span className="pf-stat__k"><B ko="추천에 쓰임" en="Used for suggestions" /></span></div>
          <div className="pf-stat"><span className="pf-stat__v">v{model.revision}</span><span className="pf-stat__k"><B ko="프로필 버전" en="Profile version" /></span></div>
          <div className="pf-engine">
            {model.build.engine
              ? <Tx className="pf-muted">{bi(
                  `${formatDate(model.updated_at ?? model.created_at)} 분석${model.build.data_first ? ` · 기록 ${formatDate(model.build.data_first)} ~ ${formatDate(model.build.data_last)}` : ''}`,
                  `Analysed ${formatDate(model.updated_at ?? model.created_at)}${model.build.data_first ? ` · records ${formatDate(model.build.data_first)} – ${formatDate(model.build.data_last)}` : ''}`)}</Tx>
              : <span className="pf-muted"><span className="pf-badge pf-badge--warn"><B ko="예전 방식" en="Old method" inline /></span> <B ko="2026-11-18 이전 결과 — Takeout을 올리면 새로 분석해요" en="Result from before 2026-11-18 — upload a Takeout to analyse again" /></span>}
          </div>
        </div>
      ) : (
        <p className="pf-muted"><Tx>{!state.active_id ? bi('먼저 프로필을 만드세요 (한 사람에 하나).', 'Create a profile first (one per person).')
          : building ? bi('분석이 끝나면 관심사가 여기에 나타나요.', 'Interests appear here when the analysis ends.')
          : state.inputs.takeout ? bi('아직 관심사가 없어요. ‘데이터·분석’에서 분석을 시작할 수 있어요.', 'No interests yet. You can start the analysis in ‘Data & analysis’.')
          : bi('아직 관심사가 없어요. ‘데이터·분석’에서 Takeout 시청 기록을 올려 주세요.', 'No interests yet. Upload a Takeout watch history in ‘Data & analysis’.')}</Tx></p>
      )}
      {building && job && (
        <button type="button" className="pf-jobline" onClick={() => setView('data')}>
          <span className="an__dot an__dot--run" aria-hidden />
          <Tx inline>{job.status === 'cancelling' ? bi('분석 취소하는 중', 'Cancelling the analysis')
            : job.waiting === 'model_busy' ? bi('분석 대기 — 분석 모델을 다른 분석이 쓰는 중', 'Analysis waiting — another analysis is using the model')
            : job.waiting ? bi('분석 잠시 멈춤 — 대화 녹음 중', 'Analysis paused — recording a conversation')
            : stageLine(serverText(activeStage?.label ?? job.stage ?? ''), activeStage?.total ? ` ${activeStage.done}/${activeStage.total}` : '')}</Tx>
          <span className="pf-jobline__go"><B ko="자세히" en="Details" inline /></span>
        </button>
      )}
      <nav className="pf-tabs" aria-label={plain(bi('프로필 보기', 'Profile views'))}>
        {([['data', bi('데이터·분석', 'Data & analysis')], ['board', bi('관심사', 'Interests')], ['map', bi('관심사 지도', 'Interest map')], ['versions', bi('버전', 'Versions')]] as const).map(([v, label]) => (
          <button key={v} type="button" className={view === v ? 'is-on' : ''} aria-current={view === v ? 'page' : undefined} onClick={() => setView(v)}><Tx>{label}</Tx></button>
        ))}
      </nav>
    </section>
  )
}

/** "분석 중 · <stage> 3/10" with the stage label (server text) split into its Korean and English. */
function stageLine(stage: string, count: string): string {
  return bi(`분석 중 · ${koOf(stage)}${count}`, `Analysing · ${enOf(stage)}${count}`)
}

// ---------------------------------------------------------------- board

function Dots({ n }: { n: number }) {
  return <span className="pf-dots" aria-label={`${plain(bi('근거 등급', 'Evidence level'))} ${n}/3`}>{[1, 2, 3].map((k) => <i key={k} className={k <= n ? 'on' : ''} />)}</span>
}

function QuickAnswer({ i, busy, onPatch }: { i: UserInterest; busy: boolean; onPatch: (p: InterestPatch) => void }) {
  const v = i.validation
  return (
    <span className="pf-quick" role="group" aria-label={`${i.canonical_name}: ${plain(bi('맞나요?', 'Is this right?'))}`} onClick={(e) => e.stopPropagation()}>
      {([['confirmed', bi('맞아요', "That's me")], ['unsure', bi('모름', 'Not sure')], ['rejected', bi('아니에요', 'Not me')]] as const).map(([val, label]) => (
        <button key={val} type="button" className={`pf-quick__${val} ${v === val ? 'is-on' : ''}`} aria-pressed={v === val} disabled={busy}
          onClick={() => onPatch({ validation: v === val ? 'clear' : val })}><Tx>{label}</Tx></button>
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
      {st === 'unanswered' ? <QuickAnswer i={i} busy={busy} onPatch={onPatch} /> : <span className={`pf-state pf-state--${st}`}><Tx>{STATE_LABEL[st]}</Tx></span>}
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
      <div className="pf-filter" role="radiogroup" aria-label={plain(bi('상태로 거르기', 'Filter by answer'))}>
        {(['all', ...STATE_ORDER] as const).map((f) => (
          <button key={f} type="button" role="radio" aria-checked={filter === f} className={filter === f ? 'is-on' : ''} onClick={() => setFilter(f)}>
            <Tx>{f === 'all' ? bi('전체', 'All') : STATE_LABEL[f]}</Tx> <span>{f === 'all' ? interests.length : counts[f]}</span>
          </button>
        ))}
      </div>
      <div className="pf-board">
        {CATEGORY_ORDER.map((c) => {
          const items = shown.filter((i) => i.categories[0] === c).sort((a, b) => (b.support_days ?? 0) - (a.support_days ?? 0) || b.confidence - a.confidence)
          return (
            <section key={c} className="pf-cat" aria-label={plain(CATEGORY_LABEL[c])}>
              <header className={`pf-cat__head pf-cat__head--${c}`}><h3><Tx>{CATEGORY_LABEL[c]}</Tx></h3><span>{items.length}</span></header>
              {items.length === 0 ? <p className="pf-empty"><Tx>{filter === 'all' ? CATEGORY_HINT[c] : bi('해당 없음', 'None')}</Tx></p> : (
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

function AddInterest({ busy, onAdd }: { busy: boolean; onAdd: (name: string, cats: Category[], participation: boolean) => void }) {
  const [name, setName] = useState('')
  const [cat, setCat] = useState<Category>('hobbies_activities')
  const [participation, setParticipation] = useState(false)
  return (
    <form className="pf-add" onSubmit={(e) => { e.preventDefault(); if (name.trim()) { onAdd(name.trim(), [cat], participation); setName('') } }}>
      <input value={name} maxLength={40} placeholder={plain(bi('빠진 관심사 직접 추가 (예: 보드게임)', 'Add a missing interest (e.g. board games)'))} onChange={(e) => setName(e.target.value)} aria-label={plain(bi('추가할 관심사', 'Interest to add'))} />
      <select value={cat} onChange={(e) => setCat(e.target.value as Category)} aria-label={plain(bi('카테고리', 'Category'))}>
        {CATEGORY_ORDER.map((c) => <option key={c} value={c}>{plain(CATEGORY_LABEL[c])}</option>)}
      </select>
      <label className="pf-muted"><input type="checkbox" checked={participation} onChange={(e) => setParticipation(e.target.checked)} /> <B ko="직접 해요" en="I do it" inline /></label>
      <button type="submit" className="btn btn--small" disabled={busy || !name.trim()}><B ko="추가" en="Add" /></button>
    </form>
  )
}

// ---------------------------------------------------------------- data & analysis

const EXCLUDED_LABEL: Record<string, string> = { ad: bi('광고', 'ads'), out_of_range: bi('분석 기간 밖', 'outside the period'), unavailable: bi('삭제·비공개 영상', 'deleted / private videos') }

function TakeoutStatus({ t }: { t: TakeoutSummary }) {
  const excluded = (pick: (s: string) => string) => Object.entries(t.excluded).map(([k, n]) => `${EXCLUDED_LABEL[k] ? pick(EXCLUDED_LABEL[k]) : k} ${n}`).join(', ')
  const products = `YouTube ${(t.kept_by_product.youtube ?? 0).toLocaleString()}, YouTube Music ${(t.kept_by_product.youtube_music ?? 0).toLocaleString()}`
  const coverage = t.coverage_warnings.map(coverageText)
  return (
    <div className="pf-takeout">
      <dl className="pf-facts">
        <dt><B ko="올린 시각" en="Uploaded" /></dt><dd>{new Date(t.uploaded_at).toLocaleString('ko-KR', { hour12: false })}</dd>
        <dt><B ko="읽은 기록" en="Records read" /></dt><dd><Tx inline>{bi(
          `${t.parsed.toLocaleString()}개${t.failed > 0 ? ` (읽지 못함 ${t.failed})` : ''} · 파일 범위 ${formatDate(t.earliest)} ~ ${formatDate(t.latest)}`,
          `${t.parsed.toLocaleString()}${t.failed > 0 ? ` (${t.failed} unreadable)` : ''} · file covers ${formatDate(t.earliest)} – ${formatDate(t.latest)}`)}</Tx></dd>
        <dt><B ko="분석에 쓰는 기록" en="Records analysed" /></dt><dd><Tx inline>{bi(
          `${t.kept.toLocaleString()}개 — ${products}${excluded(koOf) && ` · 제외 ${excluded(koOf)}`}`,
          `${t.kept.toLocaleString()} — ${products}${excluded(enOf) && ` · excluded ${excluded(enOf)}`}`)}</Tx></dd>
      </dl>
      {coverage.length > 0 && <p className="pf-alert pf-alert--soft"><Tx>{bi(
        `기록이 분석 기간을 다 덮지 않아요 — ${coverage.map(koOf).join(' · ')}`,
        `The history doesn't cover the whole analysis period — ${coverage.map(enOf).join(' · ')}`)}</Tx></p>}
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
  const slotName = state.profiles.find((p) => p.id === state.active_id)?.name
  const name = slotName ?? '이 프로필'
  const nameEn = slotName ?? 'this profile'
  const job = ops.job ?? state.job
  return (
    <div className="pf-data">
      <div className="pf-data__main">
        <AnalysisPanel state={state} job={job} jobState={ops.jobState} link={ops.link} busy={ops.busy}
          onCancel={() => void ask({
            title: bi('분석을 취소할까요?', 'Cancel the analysis?'), confirm: bi('분석 취소', 'Cancel analysis'),
            body: <Tx>{bi('진행 중인 모델 호출을 끊고 분석을 멈춰요.', 'Stops the model call in progress and halts the analysis.')}</Tx>,
            removes: [bi('이번 분석의 남은 진행', 'The rest of this analysis')],
            keeps: [model ? bi(`지금 프로필 v${model.revision} (그대로 대화 추천에 쓰여요)`, `Current profile v${model.revision} (still used for suggestions)`) : bi('저장된 기록', 'Saved records'),
              bi('지금까지 받은 모델 답 (다시 분석하면 다시 써요)', 'Model answers received so far (reused on the next analysis)')],
          }).then((ok) => ok && void ops.cancelBuild())}
          onRebuild={() => void ask({
            title: model ? bi('다시 분석할까요?', 'Analyse again?') : bi('분석을 시작할까요?', 'Start the analysis?'),
            confirm: model ? bi('다시 분석', 'Analyse again') : bi('분석 시작', 'Start analysis'),
            body: <Tx>{state.engine.external
              ? bi(`Claude(${state.engine.model ?? '—'})가 저장된 시청 기록${state.inputs.account_records ? '과 계정 기록' : ''}을 읽고 관심사를 찾아요. 영상 제목·채널 이름이 Anthropic으로 전송되고 비용이 들어요. 창을 닫아도 계속돼요.`,
                `Claude (${state.engine.model ?? '—'}) reads the saved watch history${state.inputs.account_records ? ' and account records' : ''} and finds interests. Video titles and channel names are sent to Anthropic, and it costs money. It continues if you close the window.`)
              : bi(`서버의 로컬 모델(${state.engine.model ?? '—'})이 저장된 시청 기록${state.inputs.account_records ? '과 계정 기록' : ''}을 읽고 관심사를 찾아요. 이 서버에서는 수십 분 걸릴 수 있고, 창을 닫아도 계속돼요.`,
                `The server's local model (${state.engine.model ?? '—'}) reads the saved watch history${state.inputs.account_records ? ' and account records' : ''} and finds interests. On this server it can take tens of minutes, and it continues if you close the window.`)}</Tx>,
            keeps: model ? [bi(`지금 프로필 v${model.revision} (새 분석이 끝날 때까지 쓰이고, 버전 기록에 남아요)`, `Current profile v${model.revision} (used until the new analysis ends, kept in Versions)`),
              bi('내 답·이름 수정·삭제한 관심사', 'Answers, renames and deleted interests')] : undefined,
          }).then((ok) => ok && void ops.rebuild())} />

        <section className="pf-sect" aria-labelledby="src-title">
          <h3 id="src-title"><B ko="분석하는 데이터" en="Data analysed" /></h3>
          <AnalysisModelChoice disabled={running} onChanged={() => void ops.refresh()} />
          <div className="pf-src">
            <div className="pf-src__head">
              <b><B ko="Google Takeout 시청 기록" en="Google Takeout watch history" /></b>
              <span className="pf-muted"><B ko="분석 기간" en="Analysis period" inline /> {state.engine.period ? `${state.engine.period[0]} ~ ${state.engine.period[1]}` : '—'}</span>
            </div>
            <p className="pf-muted"><B ko="YouTube API로는 시청 기록을 읽을 수 없어서, 본인이 Google Takeout에서 내려받은 시청 기록을 써요. 올린 파일은 읽은 직후 지우고, 분석 기간 안의 영상·채널·날짜만 저장해요." en="The YouTube API can't read watch history, so we use the watch history each person downloads from Google Takeout. The uploaded file is deleted right after reading; only videos, channels and dates inside the analysis period are kept." /></p>
            {takeout ? <TakeoutStatus t={takeout} /> : <p className="pf-muted"><B ko="아직 올린 시청 기록이 없어요." en="No watch history uploaded yet." /></p>}
            <div className="pf-actions">
              <label className={`btn ${takeout ? '' : 'btn--primary'} pf-upload ${lock ? 'is-disabled' : ''}`}>
                {takeout ? <B ko="새 파일로 바꾸기" en="Replace with a new file" /> : <B ko="Takeout 파일 올리기" en="Upload Takeout file" />}
                <input type="file" accept=".zip,.html,application/zip,text/html" onChange={onFile} disabled={lock} hidden />
              </label>
              <TakeoutGuide period={state.engine.period} />
            </div>
            {ops.busy && !running && <p className="pf-muted" role="status"><B ko="올리는 중… 파일을 읽고 분석 기간의 기록만 저장해요. 올린 뒤 분석이 바로 시작돼요." en="Uploading… The file is read and only records in the analysis period are kept. The analysis starts right after." /></p>}
          </div>
          <div className="pf-src">
            <div className="pf-src__head"><b><B ko="YouTube 계정 연결" en="YouTube account" /></b><span className="pf-muted"><B ko="선택 · 읽기 전용" en="Optional · read only" /></span></div>
            <YouTubeConnect slotId={state.active_id} returnTo="#operator/profile" />
            {state.inputs.account_records > 0 && <p className="pf-muted"><Tx>{bi(`계정에서 읽은 기록 ${state.inputs.account_records}개가 같은 분석에 함께 쓰여요.`, `${state.inputs.account_records} records read from the account are used in the same analysis.`)}</Tx></p>}
          </div>
        </section>
      </div>

      <aside className="pf-sect pf-privacy" aria-labelledby="priv-title">
        <h3 id="priv-title"><B ko="데이터와 개인정보" en="Data & privacy" /></h3>
        <ul className="pf-stored">
          <li><B ko={<><b>시청 기록</b> 분석 기간 안의 영상·채널·날짜만 이 서버에 저장해요. 올린 원본 파일은 바로 지워요.</>}
            en="Watch history: only videos, channels and dates inside the analysis period are stored on this server. The uploaded file is deleted at once." /></li>
          <li><B ko={<><b>관심사와 근거</b> 이 운영자 화면에서만 보여요. 숨기거나 ‘아니에요’로 답한 관심사는 추천에 쓰지 않아요.</>}
            en="Interests and evidence: shown only on this operator screen. Hidden interests and ones answered ‘Not me’ are not used for suggestions." /></li>
          <li><B ko={<><b>두 사람이 보는 휴대폰</b> 추천 주제와 그 이유(연결된 관심사 이름, 대화 문장)만 보여요. 관심사 목록과 시청 기록은 보이지 않아요.</>}
            en="The two people's phones: show only suggested topics and why (linked interest names, conversation lines). Interest lists and watch history are not shown." /></li>
          <li><B ko={<><b>YouTube 계정</b> 읽기 전용 권한(youtube.readonly)만 써요. 토큰은 이 서버의 비공개 파일에 있어요.</>}
            en="YouTube account: read-only permission (youtube.readonly) only. The token is in a private file on this server." /></li>
          <li><B ko={<><b>대화</b> 전사와 추천은 서버의 세션 기록에 남고, 음성 원본은 저장하지 않아요.</>}
            en="Conversation: transcripts and suggestions stay in the server's session history; raw audio is never stored." /></li>
        </ul>
        <h4><B ko="지우기" en="Delete" /></h4>
        <ul className="pf-deletes">
          <li>
            <div><b><B ko="시청 기록 삭제" en="Delete watch history" /></b><span><Tx>{bi(`저장된 시청 기록${takeout ? ` ${takeout.kept.toLocaleString()}개` : ''}과 모델 답 저장분을 지워요. 관심사와 내 답은 남아요.`,
              `Deletes the saved watch history${takeout ? ` (${takeout.kept.toLocaleString()} records)` : ''} and the saved model answers. Interests and answers stay.`)}</Tx></span></div>
            <button type="button" className="btn btn--small btn--danger" disabled={ops.busy || !takeout}
              onClick={() => void ask({
                title: bi('시청 기록을 삭제할까요?', 'Delete the watch history?'), confirm: bi('시청 기록 삭제', 'Delete watch history'), danger: true,
                removes: [bi('서버에 저장된 분석 기간의 시청 기록', 'The watch history for the analysis period stored on the server'), bi('모델 답 저장분(다음 분석은 처음부터)', 'Saved model answers (the next analysis starts from scratch)')],
                keeps: [bi('관심사, 근거 요약, 내 답', 'Interests, evidence summaries, answers'), bi('버전 기록', 'Version history'), bi('YouTube 계정 연결', 'YouTube account connection')],
                body: running ? <Tx>{bi('진행 중인 분석도 멈춰요.', 'The running analysis stops too.')}</Tx> : undefined,
              }).then((ok) => ok && void ops.deleteTakeout())}><B ko="삭제" en="Delete" /></button>
          </li>
          <li>
            <div><b><B ko="YouTube 연결 해제" en="Disconnect YouTube" /></b><span><B ko="위 ‘YouTube 계정 연결’에서 해요. 서버의 토큰을 지우고 Google에 권한 취소를 요청하며, Google의 답(취소됨 / 이미 만료 / 실패)을 따로 알려 드려요." en="Done under ‘YouTube account’ above. The server's token is deleted and Google is asked to revoke the permission; Google's answer (revoked / already expired / failed) is shown separately." /></span></div>
          </li>
          <li>
            <div><b><B ko="관심사 데이터 삭제" en="Delete interest data" /></b><span><Tx>{bi(`‘${name}’의 관심사·버전·시청 기록·계정 기록을 모두 지워요. 프로필 이름은 남아요.`, `Deletes all interests, versions, watch history and account records of ‘${nameEn}’. The profile name stays.`)}</Tx></span></div>
            <button type="button" className="btn btn--small btn--danger" disabled={ops.busy || (!model && !takeout && !state.inputs.account_records)}
              onClick={() => void ask({
                title: bi(`‘${name}’의 데이터를 삭제할까요?`, `Delete the data of ‘${nameEn}’?`), confirm: bi('데이터 삭제', 'Delete data'), danger: true,
                removes: [bi('관심사와 근거, 내 답', 'Interests, evidence and answers'), bi('모든 버전 기록', 'All version history'), bi('저장된 시청 기록과 계정 기록', 'Saved watch history and account records'), bi('모델 답 저장분, 관심사 지도 배치', 'Saved model answers, interest map layout')],
                keeps: [bi('프로필 이름', 'Profile name'), bi('YouTube 계정 연결 (따로 해제)', 'YouTube account connection (disconnect separately)'), bi('지난 대화 기록', 'Past conversation history')],
              }).then((ok) => ok && void ops.deleteData())}><B ko="삭제" en="Delete" /></button>
          </li>
          {state.active_id && (
            <li>
              <div><b><B ko="프로필 삭제" en="Delete profile" /></b><span><B ko="프로필과 그 데이터를 모두 지우고, 연결된 YouTube 권한 취소를 Google에 요청해요." en="Deletes the profile and all its data, and asks Google to revoke the connected YouTube permission." /></span></div>
              <button type="button" className="btn btn--small btn--danger" disabled={ops.busy}
                onClick={() => void ask({
                  title: bi(`‘${name}’ 프로필을 삭제할까요?`, `Delete the profile ‘${nameEn}’?`), confirm: bi('프로필 삭제', 'Delete profile'), danger: true,
                  removes: [bi('프로필과 그 모든 데이터', 'The profile and all its data'), bi('이 서버의 YouTube 토큰 (Google 권한 취소도 요청)', "This server's YouTube token (Google is asked to revoke too)")],
                  keeps: [bi('지난 대화 기록 (기록 탭에서 따로 삭제)', 'Past conversation history (delete it in the History tab)'), bi('다른 프로필', 'Other profiles')],
                }).then((ok) => ok && void ops.deleteSlot(state.active_id!))}><B ko="삭제" en="Delete" /></button>
            </li>
          )}
          <li>
            <div><b><B ko="대화 기록 삭제" en="Delete conversation history" /></b><span><B ko="기록 탭에서 세션마다 지워요 (전사, 추천, 그 세션의 휴대폰 연결)." en="Done per session in the History tab (transcript, suggestions, that session's phone links)." /></span></div>
            <a className="btn btn--small" href="#operator/history"><B ko="기록 탭" en="History tab" /></a>
          </li>
        </ul>
      </aside>
    </div>
  )
}

function TakeoutGuide({ period }: { period: string[] | null }) {
  const range = period ? `${period[0]} ~ ${period[1]}` : ''
  return (
    <details className="pf-guide">
      <summary><B ko="파일 받는 방법" en="How to get the file" inline /></summary>
      <ol>
        <li><B ko={<><b>takeout.google.com</b>에 본인 계정으로 로그인 (분석 기간 {range}에 쓴 계정, 시청 기록 ‘사용’ 상태).</>}
          en={`Sign in to takeout.google.com with your own account (the one used during the analysis period ${range}, with watch history turned on).`} /></li>
        <li><B ko={<><b>모두 선택 해제</b> → <b>YouTube 및 YouTube Music</b>만 체크 → <b>포함된 모든 YouTube 데이터</b>에서 <b>기록</b>만 → 형식 <b>HTML</b>.</>}
          en="Deselect all → check only YouTube and YouTube Music → in All YouTube data included, keep only history → format HTML." /></li>
        <li><B ko={<><b>내보내기 생성</b>(이메일 링크, 1회, .zip) — 몇 분~몇 시간.</>} en="Create export (email link, once, .zip) — takes minutes to hours." /></li>
        <li><B ko={<>zip을 <b>풀지 말고</b> 올려요. 풀렸다면 <code>시청 기록.html</code> / <code>watch-history.html</code>.</>}
          en="Upload the zip without unzipping it. If it was unzipped, upload 시청 기록.html / watch-history.html." /></li>
      </ol>
    </details>
  )
}

// ---------------------------------------------------------------- versions

const ACTION_LABEL: Record<string, string> = {
  build: bi('분석', 'Analysis'), migrated: bi('이전 형식에서 옮김', 'Moved from old format'), patch: bi('답·수정', 'Answer / edit'),
  add: bi('직접 추가', 'Added by hand'), remove: bi('삭제', 'Delete'), describe: bi('설명 추가', 'Descriptions added'),
}

function Versions({ current, ops }: { current: number; ops: Ops }) {
  const { versions, loadVersions } = ops
  useEffect(() => {
    void loadVersions()
  }, [loadVersions, current])
  return (
    <section className="pf-card">
      <h3><B ko="프로필 버전" en="Profile versions" /></h3>
      <p className="pf-muted"><B ko="분석하거나 답을 바꿀 때마다 새 버전이 저장되고 이전 버전은 덮어쓰지 않아요. 추천마다 그때 쓴 버전이 기록돼요." en="Every analysis or answer change saves a new version; earlier versions are never overwritten. Each suggestion records the version it used." /></p>
      {!versions ? <p className="pf-muted"><B ko="불러오는 중…" en="Loading…" /></p> : (
        <table className="pf-table">
          <thead><tr><th><B ko="버전" en="Version" /></th><th><B ko="시각" en="Time" /></th><th><B ko="무엇" en="What" /></th><th><B ko="관심사" en="Interests" /></th><th><B ko="답한 것" en="Answered" /></th><th><B ko="추론" en="Inference" /></th></tr></thead>
          <tbody>
            {versions.map((v) => (
              <tr key={v.revision} className={v.revision === current ? 'is-current' : ''}>
                <td>v{v.revision}{v.revision === current && <> · <B ko="지금" en="current" inline /></>}</td><td>{new Date(v.at).toLocaleString('ko-KR', { hour12: false })}</td>
                <td><Tx inline>{ACTION_LABEL[v.action] ?? v.action}</Tx></td><td>{v.interest_count}</td><td>{v.validated_count}</td>
                <td>{v.engine ?? <B ko="예전 방식" en="Old method" inline />}{v.model ? ` · ${v.model}` : ''}</td>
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

  if (!state) return <div className="pf">{error ? <p className="pf-alert"><Tx>{serverText(error)}</Tx></p> : <div className="skeleton" aria-busy="true" />}</div>
  if (!state.enabled) {
    return (
      <div className="pf">
        <section className="pf-card"><h3><B ko="YouTube 관심사 프로필" en="YouTube interest profile" /></h3>
          <p><B ko={<>개인 데이터 보호를 위해 서버에 <code>TOPICFLOW_ACCESS_TOKEN</code>이 설정된 경우에만 프로필 기능이 켜져요. 없어도 대화 기반 추천은 그대로 쓸 수 있어요.</>}
            en="To protect personal data, profiles are only enabled when TOPICFLOW_ACCESS_TOKEN is set on the server. Conversation-based suggestions work without it." /></p></section>
      </div>
    )
  }
  const model = state.model
  const current = model?.interests.find((i) => i.interest_id === selected) ?? null
  return (
    <div className="pf">
      {error && <div className="pf-alert" role="alert"><Tx>{serverText(error)}</Tx><button type="button" className="pf-x" onClick={ops.dismissError} aria-label={plain(bi('닫기', 'Close'))}>×</button></div>}
      {ops.notice && <div className={`pf-alert ${ops.notice.warn ? 'pf-alert--soft' : 'pf-alert--ok'}`} role="status"><Tx>{serverText(ops.notice.text)}</Tx><button type="button" className="pf-x" onClick={ops.dismissNotice} aria-label={plain(bi('닫기', 'Close'))}>×</button></div>}
      {dialog}
      <Header state={state} ops={ops} view={view} setView={setView} />
      {view === 'data' && <DataView state={state} ops={ops} ask={ask} />}
      {view === 'versions' && (model ? <Versions current={model.revision} ops={ops} /> : <p className="pf-muted"><B ko="아직 버전이 없어요." en="No versions yet." /></p>)}
      {(view === 'board' || view === 'map') && (!model ? (
        <section className="pf-card pf-empty-state">
          <h3><B ko="아직 관심사가 없어요" en="No interests yet" /></h3>
          <p className="pf-muted"><B ko="본인의 Google Takeout 시청 기록을 올리면 서버의 로컬 모델이 관심사를 찾고, 각 관심사의 실제 근거 기록을 보여 드려요." en="Upload your own Google Takeout watch history: the server's local model finds interests and shows the real records behind each one." /></p>
          <button type="button" className="btn btn--primary" onClick={() => setView('data')}><B ko="데이터 올리러 가기" en="Go upload data" /></button>
        </section>
      ) : (
        <div className={`pf-work ${current ? 'has-detail' : ''}`}>
          <div className="pf-work__main">
            {view === 'board'
              ? <Board state={state} ops={ops} selected={selected} onSelect={setSelected} />
              : <InterestUniverse interests={model.interests} revision={model.revision} min={state.min_confidence} selected={selected}
                  onSelect={setSelected} onNeighbours={setNeighbours} focus={focus}
                  highlight={liveUsed.filter((x) => x.ref === state.active_id).map((x) => x.id)} />}
            <p className="pf-foot"><Tx>{serverText(model.note)}</Tx> <B ko="근거 등급(●●●)은 확률이 아니라 근거의 양과 다양성이에요." en="The evidence level (●●●) is the amount and variety of evidence, not a probability." /></p>
          </div>
          {current && <Detail key={current.interest_id} i={current} state={state} ops={ops} ask={ask} onClose={() => setSelected(null)}
            related={(neighbours[current.interest_id] ?? []).map((id) => model.interests.find((x) => x.interest_id === id)).filter((x): x is UserInterest => !!x)}
            onPick={setSelected} />}
        </div>
      ))}
    </div>
  )
}
