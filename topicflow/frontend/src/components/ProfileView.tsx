import { useState, type ChangeEvent } from 'react'
import type { Interest, InterestUpdate, ProfileSlot } from '../api/client'
import { useProfile } from '../hooks/useProfile'

type Filter = 'all' | 'recent' | 'search'

function formatDate(iso: string | null) {
  return iso ? new Date(iso).toLocaleDateString('ko-KR') : '—'
}

function InterestCard({
  interest,
  busy,
  onSave,
  onDelete,
}: {
  interest: Interest
  busy: boolean
  onSave: (update: InterestUpdate) => void
  onDelete: () => void
}) {
  const [editing, setEditing] = useState(false)
  const [name, setName] = useState(interest.name)
  const [keywords, setKeywords] = useState(interest.keywords.join(', '))
  const s = interest.signals
  const total = s.watch + s.search + s.subscription

  if (editing) {
    return (
      <li className="interest interest--editing">
        <label>
          이름
          <input value={name} maxLength={30} onChange={(e) => setName(e.target.value)} />
        </label>
        <label>
          키워드 (쉼표로 구분)
          <input value={keywords} onChange={(e) => setKeywords(e.target.value)} />
        </label>
        <div className="interest__actions">
          <button
            type="button"
            className="btn btn--primary"
            disabled={busy || !name.trim()}
            onClick={() => {
              onSave({ name: name.trim(), keywords: keywords.split(',').map((k) => k.trim()).filter(Boolean).slice(0, 10) })
              setEditing(false)
            }}
          >
            저장
          </button>
          <button type="button" className="btn" onClick={() => setEditing(false)}>
            취소
          </button>
        </div>
      </li>
    )
  }

  return (
    <li className="interest">
      <div className="interest__head">
        <strong>{interest.name}</strong>
        {interest.category && <span className="interest__cat">{interest.category}</span>}
        <span className={`conf conf--${interest.confidence_label}`} title={`신뢰도 점수 ${interest.confidence}`}>
          신뢰도 {interest.confidence_label}
        </span>
      </div>
      <div className="interest__tags">
        {interest.recent_ratio >= 0.5 && <span className="badge">최근</span>}
        {s.search > 0 && <span className="badge">검색</span>}
        {total >= 5 && <span className="badge">반복</span>}
        {interest.user_edited && <span className="badge badge--muted">수정됨</span>}
        <span className="interest__signals">
          시청 {s.watch} · 검색 {s.search} · 구독 {s.subscription} · 마지막 {formatDate(interest.last_seen)}
        </span>
      </div>
      {interest.keywords.length > 0 && <p className="interest__kw">{interest.keywords.join(' · ')}</p>}
      {interest.evidence.length > 0 && (
        <details className="interest__evidence">
          <summary>근거 보기</summary>
          <ul>
            {interest.evidence.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
          {interest.top_channels.length > 0 && <p>채널: {interest.top_channels.join(', ')}</p>}
        </details>
      )}
      <div className="interest__actions">
        <button type="button" className="link" disabled={busy} onClick={() => setEditing(true)}>
          수정
        </button>
        <button
          type="button"
          className="link link--danger"
          disabled={busy}
          onClick={() => window.confirm(`'${interest.name}' 관심사를 삭제할까요?`) && onDelete()}
        >
          삭제
        </button>
      </div>
    </li>
  )
}

function askName(message: string, initial: string) {
  const name = window.prompt(message, initial)?.trim()
  return name ? name.slice(0, 20) : null
}

function ProfileSwitcher({
  profiles,
  activeId,
  busy,
  onActivate,
  onCreate,
  onRename,
}: {
  profiles: ProfileSlot[]
  activeId: string | null
  busy: boolean
  onActivate: (id: string) => void
  onCreate: (name: string) => void
  onRename: (id: string, name: string) => void
}) {
  const active = profiles.find((p) => p.id === activeId)
  return (
    <section className="panel">
      <div className="panel__bar">
        <h2>프로필</h2>
        <div className="interest__actions">
          {active && (
            <button
              type="button"
              className="link"
              disabled={busy}
              onClick={() => {
                const name = askName('프로필 이름', active.name)
                if (name) onRename(active.id, name)
              }}
            >
              이름 변경
            </button>
          )}
          <button
            type="button"
            className="btn btn--small"
            disabled={busy || profiles.length >= 10}
            onClick={() => {
              const name = askName('새 프로필 이름 (예: 사람 B)', `프로필 ${profiles.length + 1}`)
              if (name) onCreate(name)
            }}
          >
            + 새 프로필
          </button>
        </div>
      </div>
      {profiles.length === 0 ? (
        <p className="hint">아직 프로필이 없어요. 추출 파일을 가져오면 첫 프로필이 만들어져요.</p>
      ) : (
        <>
          <div className="segmented segmented--wrap" role="radiogroup" aria-label="사용할 프로필">
            {profiles.map((p) => (
              <button
                key={p.id}
                type="button"
                role="radio"
                aria-checked={p.id === activeId}
                className={p.id === activeId ? 'is-active' : ''}
                disabled={busy}
                onClick={() => p.id !== activeId && onActivate(p.id)}
              >
                {p.name}
                <span className="muted"> · {p.building ? '분석 중' : p.has_profile ? `관심사 ${p.interest_count}` : '비어 있음'}</span>
              </button>
            ))}
          </div>
          <p className="hint">선택한 프로필이 개인화 추천에 쓰여요. 사람마다 프로필을 따로 만들고 추출 파일을 각각 가져오세요.</p>
        </>
      )}
    </section>
  )
}

export function ProfileView() {
  const {
    state,
    busy,
    error,
    importFile,
    refresh,
    updateInterest,
    deleteInterest,
    deleteProfile,
    createSlot,
    activateSlot,
    renameSlot,
    dismissError,
  } = useProfile(true)
  const [filter, setFilter] = useState<Filter>('all')

  const onFile = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (file) void importFile(file)
  }

  if (!state) {
    return <div className="profile">{error ? <p className="alert">{error}</p> : <p className="empty">불러오는 중…</p>}</div>
  }
  if (!state.enabled) {
    return (
      <div className="profile">
        <section className="panel">
          <h2>YouTube 프로필</h2>
          <p>
            개인 데이터 보호를 위해 서버에 <code>TOPICFLOW_ACCESS_TOKEN</code>이 설정된 경우에만 프로필 기능이 켜져요. 프로필 없이도 대화 추천은
            그대로 사용할 수 있어요.
          </p>
        </section>
      </div>
    )
  }

  const { job, profile } = state
  const running = job.status === 'running'
  const anyBuilding = running || state.profiles.some((p) => p.building)
  const activeName = state.profiles.find((p) => p.id === state.active_id)?.name
  const interests = (profile?.interests ?? []).filter((i) =>
    filter === 'recent' ? i.recent_ratio >= 0.5 : filter === 'search' ? i.signals.search > 0 : true,
  )

  return (
    <div className="profile">
      {error && (
        <div className="alert" role="alert">
          <span>{error}</span>
          <button type="button" className="alert__close" onClick={dismissError} aria-label="닫기">
            ×
          </button>
        </div>
      )}

      <ProfileSwitcher
        profiles={state.profiles}
        activeId={state.active_id}
        busy={busy}
        onActivate={(id) => void activateSlot(id)}
        onCreate={(name) => void createSlot(name)}
        onRename={(id, name) => void renameSlot(id, name)}
      />

      <section className="panel">
        <h2>YouTube 데이터 가져오기{activeName && <span className="muted"> → {activeName}</span>}</h2>
        <ol className="steps">
          <li>
            Google Takeout에서 <b>YouTube 및 YouTube Music</b> 내보내기 (기록 형식은 HTML·JSON 모두 가능)
          </li>
          <li>
            <b>내 컴퓨터에서</b> 실행: <code>python3 takeout_extract.py takeout.zip -o youtube_extract.json</code>
          </li>
          <li>만들어진 youtube_extract.json 선택</li>
        </ol>
        <p className="hint">
          원본 Takeout은 업로드되지 않아요. 영상 제목·채널·시각, 검색어, 구독 채널명만 담긴 추출 파일이 서버에 비공개로 저장되고, 서버의 로컬 모델로만
          분석됩니다.
        </p>
        <label className={`btn btn--primary file ${busy || anyBuilding ? 'is-disabled' : ''}`}>
          추출 파일 선택
          <input type="file" accept="application/json,.json" onChange={onFile} disabled={busy || anyBuilding} hidden />
        </label>
        {anyBuilding && !running && <p className="hint">다른 프로필을 분석하는 중이에요. 끝난 뒤에 가져올 수 있어요.</p>}
        {running && (
          <div className="job" role="status">
            <span>{job.stage ?? '분석 중'}… (수 분 걸릴 수 있어요)</span>
            <progress max={1} value={job.progress} />
          </div>
        )}
        {job.status === 'error' && <p className="alert">{job.error}</p>}
      </section>

      {profile && (
        <>
          <section className="panel">
            <div className="panel__bar">
              <h2>관심사 {profile.interests.length}개</h2>
              <div className="segmented segmented--small" role="radiogroup" aria-label="관심사 필터">
                {(
                  [
                    ['all', '전체'],
                    ['recent', '최근'],
                    ['search', '검색'],
                  ] as const
                ).map(([value, label]) => (
                  <button key={value} type="button" role="radio" aria-checked={filter === value} className={filter === value ? 'is-active' : ''} onClick={() => setFilter(value)}>
                    {label}
                  </button>
                ))}
              </div>
            </div>
            <p className="hint">{profile.note}</p>
            {interests.length === 0 ? (
              <p className="empty">해당하는 관심사가 없어요.</p>
            ) : (
              <ul className="interests">
                {interests.map((i) => (
                  <InterestCard
                    key={`${i.id}-${i.name}-${i.keywords.join()}`}
                    interest={i}
                    busy={busy || running}
                    onSave={(u) => void updateInterest(i.id, u)}
                    onDelete={() => void deleteInterest(i.id)}
                  />
                ))}
              </ul>
            )}
          </section>

          <section className="panel">
            <h2>자주 시청한 채널</h2>
            <ol className="channels">
              {profile.top_channels.slice(0, 8).map((c) => (
                <li key={c.name}>
                  {c.name} <span className="muted">{c.watch_count}회{c.subscribed ? ' · 구독' : ''}</span>
                </li>
              ))}
            </ol>
            <p className="hint">
              기록: 시청 {profile.summary.watch_count} · 검색 {profile.summary.search_count} · 구독 {profile.summary.subscription_count} ·{' '}
              {formatDate(profile.summary.first_time)} ~ {formatDate(profile.summary.last_time)} · 분석 항목 {profile.summary.analyzed_items}
            </p>
          </section>
        </>
      )}

      {(profile || state.has_extract) && (
        <section className="panel panel--actions">
          <button
            type="button"
            className="btn"
            disabled={busy || anyBuilding || !state.has_extract}
            onClick={() => window.confirm('저장된 추출 파일로 프로필을 다시 분석할까요? 직접 수정한 내용은 사라져요.') && void refresh()}
          >
            프로필 새로고침
          </button>
          <button
            type="button"
            className="btn btn--danger"
            disabled={busy}
            onClick={() => window.confirm(`'${activeName ?? '프로필'}' 프로필과 업로드한 추출 파일을 서버에서 삭제할까요?`) && void deleteProfile()}
          >
            이 프로필 삭제
          </button>
        </section>
      )}
    </div>
  )
}
