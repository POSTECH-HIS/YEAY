import { useState, type ChangeEvent } from 'react'
import { ValidationButtons } from './term/ProfileValidation'
import { YouTubeConnect } from './term/YouTubeConnect'
import { VALIDATION_LABEL } from '../term/model'
import type { Category, Evidence, InterestPatch, ProfileSlot, UserInterest, UserModelState } from '../api/client'
import { useUserModel } from '../hooks/useUserModel'
import {
  BAND_LABEL,
  CATEGORY_HINT,
  CATEGORY_LABEL,
  CATEGORY_ORDER,
  ENGAGEMENT_LABEL,
  SOURCE_LABEL,
  confidenceBand,
  evidenceSummary,
  groupByCategory,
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

function DataImport({ state, busy, ops }: { state: UserModelState; busy: boolean; ops: ReturnType<typeof useUserModel> }) {
  const job = state.job
  const running = job.status === 'running'
  const anyBuilding = running || state.profiles.some((p) => p.building)
  const onFile = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (file) void ops.importFile(file)
  }
  const sources = state.model?.sources ?? []
  return (
    <section className="panel">
      <h2>데이터 가져오기 · 연결 상태</h2>
      <h3>YouTube 계정 연결 (LIVE)</h3>
      <YouTubeConnect slotId={state.active_id} returnTo="#operator/profile" />
      <h3>파일 가져오기 (IMPORTED)</h3>
      <ul className="steps">
        <li><b>Takeout 추출 파일</b>: 내 컴퓨터에서 <code>python3 takeout_extract.py takeout.zip -o youtube_extract.json</code> (시청·검색 기록, 구독)</li>
        <li><b>YouTube Data API 응답 JSON</b>: 구독(subscriptions, mine=true), 좋아요(videos, myRating=like), 내 재생목록 항목(playlistItems)</li>
        <li><b>직접 만든 목록</b>: <code>{'{"format": "topicflow-user-videos", "items": [{"title": "…"}]}'}</code></li>
      </ul>
      <p className="hint">시청 기록과 ‘나중에 볼 동영상’은 YouTube Data API로 읽을 수 없어요(Takeout으로만 가능). 파일은 서버에 비공개로 저장되고 서버의 로컬 모델로만 분석돼요. 여러 파일을 차례로 가져오면 근거가 합쳐져요.</p>
      <div className="row">
        <label className={`btn btn--primary file ${busy || anyBuilding ? 'is-disabled' : ''}`}>
          JSON 파일 선택
          <input type="file" accept="application/json,.json" onChange={onFile} disabled={busy || anyBuilding} hidden />
        </label>
        {state.legacy_extract && !state.model && (
          <button type="button" className="btn" disabled={busy || anyBuilding} onClick={() => void ops.rebuild()}>
            예전에 올린 추출 파일로 만들기
          </button>
        )}
      </div>
      {running && (
        <div className="job" role="status">
          <span>{job.stage ?? '분석 중'}… (로컬 모델로 2~3분 걸릴 수 있어요)</span>
          <progress max={1} value={job.progress} />
        </div>
      )}
      {anyBuilding && !running && <p className="hint">다른 프로필을 분석하는 중이에요.</p>}
      {job.status === 'error' && <p className="alert">{job.error}</p>}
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

const VIA_LABEL: Record<string, string> = { oauth: 'YouTube 계정(API)', takeout: 'Takeout', api_file: 'API 파일', user_list: '직접 입력' }

function EvidenceList({ items }: { items: Evidence[] | undefined }) {
  if (!items) return <p className="muted">불러오는 중…</p>
  return (
    <ul className="evidence">
      {items.slice(0, 20).map((e) => (
        <li key={e.evidence_id}>
          <span className="badge badge--muted">{SOURCE_LABEL[e.source_type]}</span>
          {e.collected_via && <span className="badge badge--muted">{VIA_LABEL[e.collected_via] ?? e.collected_via}</span>} {e.title}
          {e.channel_title && e.source_type !== 'subscription' && <span className="muted"> — {e.channel_title}</span>}
          <span className="muted"> · {formatDate(e.timestamp)}{e.weight > 1 ? ` · ${e.weight}회` : ''}</span>
          {(e.tags.length > 0 || e.topic_categories.length > 0) && <span className="muted"> · 추출 신호: {[...e.topic_categories, ...e.tags.slice(0, 5)].join(', ')}</span>}
          {e.extracted_topics.length > 0 && <span className="muted"> → 관심사: {e.extracted_topics.join(', ')}</span>}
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
  const band = confidenceBand(i.confidence, min)
  const br = i.confidence_breakdown
  return (
    <li className={`interest ${i.status === 'disabled' ? 'is-disabled' : ''}`}>
      <div className="interest__head">
        <strong>{i.canonical_name}</strong>
        {i.origin === 'manual' && <span className="badge badge--muted">직접 추가</span>}
        {i.validation && <span className={`badge badge--${i.validation}`}>본인: {VALIDATION_LABEL[i.validation]}</span>}
        {i.status === 'disabled' && <span className="badge badge--muted">추천에 안 씀</span>}
        {i.visibility === 'shareable' && <span className="badge">상대와 공유 가능</span>}
        <span className={`conf conf--${band}`} title={br ? `${br.formula} (${br.weights_version})` : ''}>
          신뢰도 {BAND_LABEL[band]} · {i.confidence.toFixed(2)}
        </span>
      </div>
      <div className="meter" aria-hidden><span style={{ width: `${Math.round(i.confidence * 100)}%` }} /></div>
      <div className="interest__tags">
        <span className="interest__signals">{evidenceSummary(i)} · {recencyLabel(i.recency_days)} · {ENGAGEMENT_LABEL[i.engagement_type]}</span>
      </div>
      {i.related_topics.length > 0 && <p className="interest__kw">관련 주제: {i.related_topics.join(' · ')}</p>}
      {!usable(i, min) && i.status === 'active' && <p className="interest__kw">근거가 약해서 추천에는 쓰지 않아요.</p>}
      <details className="interest__evidence" onToggle={(e) => (e.currentTarget as HTMLDetailsElement).open && !evidence && onEvidence()}>
        <summary>근거와 신뢰도 계산 보기</summary>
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
        <button type="button" className="link" disabled={busy} onClick={() => onPatch({ status: i.status === 'active' ? 'disabled' : 'active' })}>
          {i.status === 'active' ? '추천에 쓰지 않기' : '다시 쓰기'}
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
            모델 {model.build.model ?? '—'} · 프롬프트 {Object.values(model.build.prompt_versions).join(', ')} · 신뢰도 {model.build.weights_version} · 분석 항목 {model.build.analyzed_items} ·
            실패 {model.build.failed_chunks} · 민감 주제 제외 {model.build.excluded_sensitive} · 근거 없는 라벨 제외 {model.build.dropped_unsupported} ·
            기간 {formatDate(model.build.data_first)} ~ {formatDate(model.build.data_last)}
            {model.rejected.length > 0 && ` · 삭제한 관심사 ${model.rejected.length}개(다시 분석해도 제외)`}
          </p>
        </section>
      )}

      {(model || state.legacy_extract) && (
        <section className="panel panel--actions">
          <button type="button" className="btn" disabled={lock || !model}
            onClick={() => window.confirm('저장된 근거로 사용자 모델을 다시 만들까요? 확인·수정·삭제한 내용은 유지돼요.') && void ops.rebuild()}>
            다시 분석
          </button>
          <button type="button" className="btn btn--danger" disabled={busy}
            onClick={() => window.confirm(`'${activeName ?? '프로필'}'의 사용자 모델과 가져온 모든 YouTube 데이터를 서버에서 삭제할까요?`) && void ops.deleteData()}>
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
