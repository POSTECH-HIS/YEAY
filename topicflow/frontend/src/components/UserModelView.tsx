// Dashboard "프로필" tab: one person's interest profile. Data in (Google Takeout watch history = main input, YouTube
// account connection = extra), what the interest profiler inferred with its real evidence, the person's answers
// (맞아요 / 아니에요 / 잘 모르겠어요, 숨기기), and the profile's versions.

import { useState, type ChangeEvent } from 'react'
import { ValidationButtons } from './term/ProfileValidation'
import { YouTubeConnect } from './term/YouTubeConnect'
import { VALIDATION_LABEL } from '../term/model'
import type { Category, Evidence, InterestPatch, ProfileSlot, TakeoutSummary, UserInterest, UserModelState } from '../api/client'
import { useUserModel } from '../hooks/useUserModel'
import {
  BAND_LABEL,
  CATEGORY_HINT,
  CATEGORY_LABEL,
  CATEGORY_ORDER,
  ENGAGEMENT_LABEL,
  EVIDENCE_KIND_LABEL,
  LABEL_TEXT,
  SOURCE_LABEL,
  evidenceSummary,
  groupByCategory,
  interestBand,
  recencyLabel,
  usable,
} from '../usermodel/view'

function formatDate(iso: string | null) {
  return iso ? new Date(iso).toLocaleDateString('ko-KR') : '—'
}

function askName(message: string, initial: string, max = 20) {
  const name = window.prompt(message, initial)?.trim()
  return name ? name.slice(0, max) : null
}

function Slots({ state, busy, ops }: { state: UserModelState; busy: boolean; ops: ReturnType<typeof useUserModel> }) {
  const active = state.profiles.find((p) => p.id === state.active_id)
  return (
    <section className="panel">
      <div className="panel__bar">
        <h2>사용자 (프로필)</h2>
        <div className="interest__actions">
          {active && (
            <button type="button" className="link" disabled={busy} onClick={() => { const n = askName('프로필 이름', active.name); if (n) void ops.renameSlot(active.id, n) }}>
              이름 변경
            </button>
          )}
          <button
            type="button"
            className="btn btn--small"
            disabled={busy || state.profiles.length >= 10}
            onClick={() => { const n = askName('새 프로필 이름 (예: 사람 B)', `프로필 ${state.profiles.length + 1}`); if (n) void ops.createSlot(n) }}
          >
            + 새 프로필
          </button>
        </div>
      </div>
      {state.profiles.length === 0 ? (
        <p className="hint">아직 프로필이 없어요. 데이터를 가져오면 첫 프로필이 만들어져요.</p>
      ) : (
        <div className="segmented segmented--wrap" role="radiogroup" aria-label="사용할 프로필">
          {state.profiles.map((p: ProfileSlot) => (
            <button key={p.id} type="button" role="radio" aria-checked={p.id === state.active_id} className={p.id === state.active_id ? 'is-active' : ''}
              disabled={busy} onClick={() => p.id !== state.active_id && void ops.activateSlot(p.id)}>
              {p.name}
              <span className="muted"> · {p.building ? '분석 중' : p.has_model ? `관심사 ${p.interest_count}` : '비어 있음'}</span>
            </button>
          ))}
        </div>
      )}
      <p className="hint">선택한 프로필의 사용자 모델이 개인화 추천에 쓰여요. 사람마다 프로필을 따로 만드세요. 상대방의 비공개 관심사는 추천에 쓰이지 않아요.</p>
    </section>
  )
}

const EXCLUDED_LABEL: Record<string, string> = { ad: '광고', out_of_range: '분석 기간 밖', unavailable: '삭제·비공개 영상' }

function TakeoutGuide({ period }: { period: string[] | null }) {
  return (
    <details className="interest__evidence">
      <summary>Takeout 받는 방법</summary>
      <ol className="steps">
        <li>PC 브라우저에서 <b>takeout.google.com</b>에 본인 Google 계정으로 로그인해요. 분석 기간({period ? `${period[0]} ~ ${period[1]}` : '설정된 기간'})에 쓴 계정이어야 하고, YouTube 시청 기록이 ‘사용’ 상태여야 해요.</li>
        <li><b>모두 선택 해제</b> → <b>YouTube 및 YouTube Music</b>만 체크 → <b>포함된 모든 YouTube 데이터</b>에서 <b>기록</b>만 체크 → 형식이 <b>HTML</b>인지 확인(JSON은 읽을 수 없어요).</li>
        <li><b>내보내기 생성</b>(이메일 링크, 1회, .zip). 몇 분~몇 시간 걸릴 수 있어요.</li>
        <li>받은 <b>zip을 압축 풀지 말고</b> 아래에 올려요. 압축이 풀렸다면 <code>Takeout › YouTube 및 YouTube Music › 기록 › 시청 기록.html</code>(영어: <code>watch-history.html</code>)을 올려요.</li>
      </ol>
      <p>서버는 zip에서 시청 기록 파일만 읽고 원본 파일은 바로 지워요. 분석 기간 안의 기록(영상 제목·채널·날짜·YouTube/Music 구분)만 저장하고, 광고·삭제된 영상·기간 밖 기록은 버려요. 분석은 서버의 로컬 모델로만 해요(외부 AI 서비스로 보내지 않아요).</p>
    </details>
  )
}

function TakeoutStatus({ t, onDelete, busy }: { t: TakeoutSummary; onDelete: () => void; busy: boolean }) {
  const excluded = Object.entries(t.excluded).map(([k, n]) => `${EXCLUDED_LABEL[k] ?? k} ${n}`).join(', ')
  return (
    <div className="hint">
      <p>
        <b>올린 시청 기록</b> ({formatDate(t.uploaded_at)}): 읽은 기록 {t.parsed}개 · 분석 기간 안 <b>{t.kept}개</b>
        {' '}(YouTube {t.kept_by_product.youtube ?? 0}, YouTube Music {t.kept_by_product.youtube_music ?? 0})
        {excluded && ` · 제외 ${excluded}`}{t.failed > 0 && ` · 읽지 못한 항목 ${t.failed}`} · 파일의 기록 범위 {formatDate(t.earliest)} ~ {formatDate(t.latest)}
      </p>
      {t.coverage_warnings.length > 0 && <p className="op-warn">기록이 분석 기간을 다 덮지 않아요: {t.coverage_warnings.join(' / ')}</p>}
      <button type="button" className="link" disabled={busy}
        onClick={() => window.confirm('저장된 시청 기록을 서버에서 지울까요? 이미 만든 관심사와 답은 남고, 다시 분석하려면 파일을 다시 올려야 해요.') && onDelete()}>
        저장된 시청 기록 삭제
      </button>
    </div>
  )
}

function DataImport({ state, busy, ops }: { state: UserModelState; busy: boolean; ops: ReturnType<typeof useUserModel> }) {
  const job = state.job
  const running = job.status === 'running'
  const anyBuilding = running || state.profiles.some((p) => p.building)
  const onFile = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (file) void ops.uploadTakeout(file)
  }
  const sources = state.model?.sources ?? []
  const takeout = state.inputs.takeout
  return (
    <section className="panel">
      <h2>YouTube 데이터 · 분석 상태</h2>
      <h3>1. Google Takeout 시청 기록 (주 데이터)</h3>
      <p className="hint">YouTube Data API로는 시청 기록을 읽을 수 없어서, 관심사는 본인이 내려받은 Takeout 시청 기록에서 추론해요.
        분석 기간 {state.engine.period ? `${state.engine.period[0]} ~ ${state.engine.period[1]}` : '—'} · 서버 로컬 모델 {state.engine.model ?? '—'}</p>
      <TakeoutGuide period={state.engine.period} />
      <div className="row">
        <label className={`btn btn--primary file ${busy || anyBuilding ? 'is-disabled' : ''}`}>
          Takeout zip / 시청 기록.html 올리기
          <input type="file" accept=".zip,.html,application/zip,text/html" onChange={onFile} disabled={busy || anyBuilding} hidden />
        </label>
        {busy && !running && <span className="op-small">올리는 중… (파일을 읽고 분석 기간의 기록만 저장해요)</span>}
      </div>
      {takeout && <TakeoutStatus t={takeout} busy={busy || anyBuilding} onDelete={() => void ops.deleteTakeout()} />}
      <h3>2. YouTube 계정 연결 (보조 데이터: 구독·좋아요·내 재생목록)</h3>
      <YouTubeConnect slotId={state.active_id} returnTo="#operator/profile" />
      {state.inputs.account_records > 0 && <p className="hint">계정 연결로 읽은 기록 {state.inputs.account_records}개가 같은 분석에 함께 쓰여요.</p>}
      {running && (
        <div className="job" role="status">
          <span>{job.stage ?? '분석 중'}… (로컬 모델로 수십 분 걸릴 수 있어요. 창을 닫아도 서버에서 계속돼요)</span>
          <progress max={1} value={job.progress} />
        </div>
      )}
      {anyBuilding && !running && <p className="hint">다른 프로필을 분석하는 중이에요. 한 번에 한 명씩 분석해요.</p>}
      {job.status === 'error' && <p className="alert">{job.error}</p>}
      {state.legacy_model && (
        <p className="alert">이 프로필은 예전 방식(2026-11-18 이전)으로 만든 거예요. Takeout 시청 기록을 올리면 새 방식으로 다시 분석하고, 이미 한 답(맞아요 등)은 같은 이름의 관심사로 이어져요.</p>
      )}
      {sources.length > 0 && (
        <table className="sources">
          <thead><tr><th>출처</th><th>기록</th><th>비고</th></tr></thead>
          <tbody>
            {sources.map((s) => (
              <tr key={s.source_type} className={s.available ? '' : 'is-off'}>
                <td>{SOURCE_LABEL[s.source_type]}</td>
                <td>{s.available ? s.records : '없음'}</td>
                <td className="muted">{s.note}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}

const VIA_LABEL: Record<string, string> = { oauth: 'YouTube 계정(API)', takeout: 'Takeout', api_file: 'API 파일 (예전)', user_list: '직접 입력 (예전)' }

function EvidenceList({ items }: { items: Evidence[] | undefined }) {
  if (!items) return <p className="muted">불러오는 중…</p>
  return (
    <ul className="evidence">
      {items.slice(0, 20).map((e) => (
        <li key={e.evidence_id}>
          <span className="badge badge--muted">{e.kind ? EVIDENCE_KIND_LABEL[e.kind] : SOURCE_LABEL[e.source_type]}</span>
          {e.collected_via && <span className="badge badge--muted">{VIA_LABEL[e.collected_via] ?? e.collected_via}</span>}{' '}
          {e.url ? <a href={e.url} target="_blank" rel="noopener noreferrer">{e.title}</a> : e.title}
          {e.kind === 'video' && e.channel_title && <span className="muted"> — {e.channel_title}</span>}
          {e.kind !== 'video' && e.detail && <span className="muted"> — {e.detail}</span>}
          {e.active_days != null && e.kind !== 'liked' && e.kind !== 'saved' && e.kind !== 'subscription'
            ? <span className="muted"> · {e.active_days}일 · {e.plays}회</span>
            : <span className="muted"> · {formatDate(e.timestamp)}{e.weight > 1 ? ` · ${e.weight}회` : ''}</span>}
          {(e.tags.length > 0 || e.topic_categories.length > 0) && <span className="muted"> · 추출 신호: {[...e.topic_categories, ...e.tags.slice(0, 5)].join(', ')}</span>}
          {e.collected_at && <span className="muted"> · 수집 {formatDate(e.collected_at)}</span>}
          <code className="muted"> {e.evidence_id}</code>
        </li>
      ))}
      {items.length > 20 && <li className="muted">외 {items.length - 20}개</li>}
    </ul>
  )
}

function InterestCard({ i, min, busy, evidence, onPatch, onRemove, onEvidence }: {
  i: UserInterest
  min: number
  busy: boolean
  evidence: Evidence[] | undefined
  onPatch: (p: InterestPatch) => void
  onRemove: () => void
  onEvidence: () => void
}) {
  const band = interestBand(i, min)
  const br = i.confidence_breakdown
  const aliases = i.aliases ?? []
  const includes = i.includes ?? []
  return (
    <li className={`interest ${i.status === 'disabled' ? 'is-disabled' : ''}`}>
      <div className="interest__head">
        <strong>{i.canonical_name}</strong>
        {aliases.length > 0 && <span className="muted">({aliases.join(', ')})</span>}
        {i.origin === 'manual' && <span className="badge badge--muted">직접 추가</span>}
        {i.validation ? <span className={`badge badge--${i.validation}`}>본인: {VALIDATION_LABEL[i.validation]}</span>
          : i.origin !== 'manual' && <span className="badge badge--muted">아직 확인 안 함 (추정)</span>}
        {i.status === 'disabled' && <span className="badge badge--muted">숨김 · 추천에 안 씀</span>}
        {i.visibility === 'shareable' && <span className="badge">상대와 공유 가능</span>}
        {i.confidence_label ? (
          <span className={`conf conf--${band}`} title="확률이 아니라 근거의 양을 나타내는 등급이에요 (prof-v1)">
            {i.user_confirmed ? '본인 확인' : LABEL_TEXT[i.confidence_label]}{!usable(i, min) && i.status === 'active' ? ' · 추천에 사용 안 함' : ''}
          </span>
        ) : (
          <span className={`conf conf--${band}`} title={br ? `${br.formula} (${br.weights_version})` : ''}>
            신뢰도 {BAND_LABEL[band]} · {i.confidence.toFixed(2)}
          </span>
        )}
      </div>
      {!i.confidence_label && <div className="meter" aria-hidden><span style={{ width: `${Math.round(i.confidence * 100)}%` }} /></div>}
      <div className="interest__tags">
        <span className="interest__signals">
          {[i.sub_category, i.culture && i.culture !== i.sub_category ? i.culture : null].filter(Boolean).join(' · ')}{i.sub_category ? ' · ' : ''}
          {evidenceSummary(i)}{i.support_days == null && ` · ${recencyLabel(i.recency_days)}`} · {ENGAGEMENT_LABEL[i.engagement_type]}
        </span>
      </div>
      {i.description && <p className="interest__kw">{i.description}</p>}
      {includes.length > 0 && <p className="interest__kw">묶인 관심사: {includes.join(' · ')}</p>}
      {i.related_topics.length > 0 && <p className="interest__kw">대화에서 연결되는 말: {i.related_topics.join(' · ')}</p>}
      {!usable(i, min) && i.status === 'active' && !i.confidence_label && <p className="interest__kw">근거가 약해서 추천에는 쓰지 않아요.</p>}
      {!usable(i, min) && i.status === 'active' && i.confidence_label && <p className="interest__kw">근거가 적어서, ‘맞아요’라고 답하기 전에는 추천에 쓰지 않아요.</p>}
      <details className="interest__evidence" onToggle={(e) => (e.currentTarget as HTMLDetailsElement).open && !evidence && onEvidence()}>
        <summary>근거(실제 기록) 보기</summary>
        {i.rationale && <p>추론 이유 (모델이 쓴 설명, 틀릴 수 있어요): {i.rationale}</p>}
        {br && (
          <p className="muted">
            독립 근거 {br.distinct_items} · 채널 {br.distinct_channels} · 출처 {br.source_types.map((s) => SOURCE_LABEL[s]).join(', ')} · 양 {br.volume} · 다양성 {br.diversity} ·
            신뢰성 {br.reliability} · 최근성 {br.recency} · 구체성 {br.specificity} · 한 채널 집중 {br.concentration}
          </p>
        )}
        <EvidenceList items={evidence} />
      </details>
      <ValidationButtons value={i.validation} busy={busy} onAnswer={(v) => onPatch({ validation: v })} />
      <div className="interest__actions">
        {i.engagement_type !== 'confirmed_participation' ? (
          <button type="button" className="link" disabled={busy} title="영상만 보는 게 아니라 실제로 하고 있다면" onClick={() => onPatch({ participation_confirmed: true })}>직접 해요</button>
        ) : (
          <button type="button" className="link" disabled={busy} onClick={() => onPatch({ participation_confirmed: false })}>직접 참여 취소</button>
        )}
        <button type="button" className="link" disabled={busy} title="맞는 관심사지만 대화 추천에는 쓰지 않아요"
          onClick={() => onPatch({ status: i.status === 'active' ? 'disabled' : 'active' })}>
          {i.status === 'active' ? '숨기기' : '숨기기 해제'}
        </button>
        <button type="button" className="link" disabled={busy} onClick={() => onPatch({ visibility: i.visibility === 'private' ? 'shareable' : 'private' })}>
          {i.visibility === 'private' ? '공유 허용' : '비공개로'}
        </button>
        <button type="button" className="link" disabled={busy} onClick={() => { const n = askName('관심사 이름', i.canonical_name, 40); if (n) onPatch({ canonical_name: n }) }}>
          이름 수정
        </button>
        <button type="button" className="link link--danger" disabled={busy}
          onClick={() => window.confirm(`'${i.canonical_name}'은(는) 잘못 추론된 관심사인가요? 삭제하면 다시 분석해도 나타나지 않아요.`) && onRemove()}>
          삭제
        </button>
      </div>
    </li>
  )
}

function AddInterest({ busy, onAdd }: { busy: boolean; onAdd: (name: string, cats: Category[], participation: boolean) => void }) {
  const [name, setName] = useState('')
  const [cat, setCat] = useState<Category>('hobbies_activities')
  const [participation, setParticipation] = useState(false)
  return (
    <form className="add-interest" onSubmit={(e) => { e.preventDefault(); if (name.trim()) { onAdd(name.trim(), [cat], participation); setName('') } }}>
      <input value={name} maxLength={40} placeholder="관심사 직접 추가 (예: 보드게임)" onChange={(e) => setName(e.target.value)} aria-label="추가할 관심사" />
      <select value={cat} onChange={(e) => setCat(e.target.value as Category)} aria-label="카테고리">
        {CATEGORY_ORDER.map((c) => <option key={c} value={c}>{CATEGORY_LABEL[c]}</option>)}
      </select>
      <label className="muted"><input type="checkbox" checked={participation} onChange={(e) => setParticipation(e.target.checked)} /> 직접 해요</label>
      <button type="submit" className="btn btn--small" disabled={busy || !name.trim()}>추가</button>
    </form>
  )
}

const ACTION_LABEL: Record<string, string> = { build: '분석', migrated: '이전 형식에서 옮김', patch: '답·수정', add: '직접 추가', remove: '삭제' }

function Versions({ current, ops }: { current: number; ops: ReturnType<typeof useUserModel> }) {
  return (
    <details className="interest__evidence" onToggle={(e) => (e.currentTarget as HTMLDetailsElement).open && void ops.loadVersions()}>
      <summary>프로필 버전 기록 (지금 버전 {current})</summary>
      <p>분석하거나 답을 바꿀 때마다 새 버전이 저장되고 이전 버전은 덮어쓰지 않아요. 추천마다 그때 쓴 버전이 기록돼요.</p>
      {!ops.versions ? <p className="muted">불러오는 중…</p> : (
        <table className="sources">
          <thead><tr><th>버전</th><th>시각</th><th>무엇</th><th>관심사</th><th>답한 것</th><th>추론</th></tr></thead>
          <tbody>
            {ops.versions.map((v) => (
              <tr key={v.revision}>
                <td>{v.revision}{v.revision === current ? ' (지금)' : ''}</td>
                <td>{new Date(v.at).toLocaleString('ko-KR')}</td>
                <td>{ACTION_LABEL[v.action] ?? v.action}</td>
                <td>{v.interest_count}</td>
                <td>{v.validated_count}</td>
                <td className="muted">{v.engine ?? '예전 방식'}{v.model ? ` · ${v.model}` : ''}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </details>
  )
}

export function UserModelView() {
  const ops = useUserModel(true)
  const { state, busy, error, evidence } = ops
  const [hideDisabled, setHideDisabled] = useState(false)

  if (!state) return <div className="profile">{error ? <p className="alert">{error}</p> : <p className="empty">불러오는 중…</p>}</div>
  if (!state.enabled) {
    return (
      <div className="profile">
        <section className="panel">
          <h2>YouTube 사용자 모델</h2>
          <p>개인 데이터 보호를 위해 서버에 <code>TOPICFLOW_ACCESS_TOKEN</code>이 설정된 경우에만 사용자 모델 기능이 켜져요. 없어도 대화 기반 추천은 그대로 쓸 수 있어요.</p>
        </section>
      </div>
    )
  }
  const model = state.model
  const lock = busy || state.job.status === 'running'
  const activeName = state.profiles.find((p) => p.id === state.active_id)?.name
  const groups = groupByCategory((model?.interests ?? []).filter((i) => !hideDisabled || i.status === 'active'))

  return (
    <div className="profile">
      {error && (
        <div className="alert" role="alert">
          <span>{error}</span>
          <button type="button" className="alert__close" onClick={ops.dismissError} aria-label="닫기">×</button>
        </div>
      )}
      <Slots state={state} busy={busy} ops={ops} />
      <DataImport state={state} busy={busy} ops={ops} />

      {model && (
        <section className="panel">
          <div className="panel__bar">
            <h2>추론된 관심사 {model.interests.length}개{activeName && <span className="muted"> · {activeName}</span>}</h2>
            <label className="muted"><input type="checkbox" checked={hideDisabled} onChange={(e) => setHideDisabled(e.target.checked)} /> 쓰지 않는 관심사 숨기기</label>
          </div>
          <p className="hint">{model.note} 관심사는 여러 카테고리에 동시에 속할 수 있어요. 신뢰도가 {state.min_confidence} 미만이면 추천에 쓰지 않아요.</p>
          <AddInterest busy={lock} onAdd={(name, cats, p) => void ops.add({ canonical_name: name, categories: cats, participation_confirmed: p })} />
          {groups.map((g) => (
            <div key={g.category} className="category">
              <h3>{CATEGORY_LABEL[g.category]} <span className="muted">{g.items.length}</span></h3>
              <p className="hint">{CATEGORY_HINT[g.category]}</p>
              {g.items.length === 0 ? (
                <p className="muted">—</p>
              ) : (
                <ul className="interests">
                  {g.items.map((i) => (
                    <InterestCard key={`${g.category}-${i.interest_id}-${i.updated_at}`} i={i} min={state.min_confidence} busy={lock}
                      evidence={evidence[i.interest_id]} onEvidence={() => void ops.loadEvidence(i.interest_id)}
                      onPatch={(p) => void ops.patch(i.interest_id, p)} onRemove={() => void ops.remove(i.interest_id)} />
                  ))}
                </ul>
              )}
            </div>
          ))}
          <p className="hint">
            {model.build.engine ? `관심사 추론 ${model.build.engine} (${model.build.prompt_versions.source ?? ''})` : '예전 추론 방식'} · 모델 {model.build.model ?? '—'} ·
            프롬프트 {Object.entries(model.build.prompt_versions).filter(([k]) => k !== 'source').map(([, v]) => v).join(', ')} · 신뢰도 {model.build.weights_version} ·
            {model.build.engine ? ` 시청 기록 ${model.build.watch_events ?? 0}개 · 계정 기록 ${model.build.account_records ?? 0}개 · 모델에 보낸 항목 ${model.build.analyzed_items} · 모델 호출 ${model.build.llm_calls ?? 0}회` : ` 분석 항목 ${model.build.analyzed_items} · 실패 ${model.build.failed_chunks}`} ·
            민감 주제 제외 {model.build.excluded_sensitive} · 근거 없는 관심사 제외 {model.build.dropped_unsupported} ·
            기록 {formatDate(model.build.data_first)} ~ {formatDate(model.build.data_last)}
            {model.rejected.length > 0 && ` · 삭제한 관심사 ${model.rejected.length}개(다시 분석해도 제외)`}
          </p>
          <Versions current={model.revision} ops={ops} />
        </section>
      )}

      {model && (
        <section className="panel panel--actions">
          <button type="button" className="btn" disabled={lock || !model}
            onClick={() => window.confirm('저장된 시청 기록(과 계정 기록)으로 다시 분석할까요? 이전 버전은 남고, 답·수정·삭제한 내용은 이어져요.') && void ops.rebuild()}>
            다시 분석
          </button>
          <button type="button" className="btn btn--danger" disabled={busy}
            onClick={() => window.confirm(`'${activeName ?? '프로필'}'의 관심사·버전 기록·저장된 시청 기록·계정 기록을 서버에서 모두 삭제할까요? (계정 연결 자체는 위에서 따로 해제해요)`) && void ops.deleteData()}>
            데이터 삭제
          </button>
          {state.active_id && (
            <button type="button" className="btn btn--danger" disabled={busy}
              onClick={() => window.confirm(`'${activeName ?? '프로필'}' 프로필 자체를 삭제할까요?`) && void ops.deleteSlot(state.active_id!)}>
              프로필 삭제
            </button>
          )}
        </section>
      )}
    </div>
  )
}
