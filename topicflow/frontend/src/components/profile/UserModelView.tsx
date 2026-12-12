// Dashboard "프로필" tab: one person's interest profile as a workspace.
//   header     whose profile, how it was built (interest profiler vs the retired pipeline), version, answer progress
//   관심사      the fixed five categories as a board: compact rows, one-click answers, state filter; detail panel with
//              the evidence (real records), what the strength rests on, the model's wording (marked as such), actions
//   지도        the same interests on a map drawn only from profile data (categories, roll-up members)
//   데이터·분석  Takeout upload (main input), YouTube account (extra), sources, analysis stages
//   버전        every build / edit, never overwritten

import { useState } from 'react'
import { useConfirm } from '../../hooks/useConfirm'
import { InterestUniverse } from './InterestUniverse'
import type { UserInterest, UserModelState } from '../../api/client'
import { useUserModel } from '../../hooks/useUserModel'
import { stateCounts, usableNow } from '../../usermodel/view'
import { bi, koOf, plain, serverText } from '../../i18n'
import { B, Tx } from '../Tx'
import { analysing, formatDate, enOf, askName, type Ops } from './profileShared'
import { Board } from './InterestBoard'
import { Detail } from './InterestDetail'
import { DataView } from './ProfileData'
import { Versions } from './ProfileVersions'

type View = 'board' | 'map' | 'data' | 'versions'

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
