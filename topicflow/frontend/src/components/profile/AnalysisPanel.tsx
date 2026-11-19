// The profile analysis as the server records it (GET /api/usermodel/job): which stage runs, which are done, what the
// model is doing right now, where it runs, and what happens next. Nothing here is estimated: there is no overall
// percentage (stages differ in cost by orders of magnitude) and no timer-driven animation; counts come from the
// server ("4/20"), the clock from its timestamps.

import { useEffect, useState } from 'react'
import type { BuildJob, JobState, UserModelState } from '../../api/client'
import { jobActivity, jobHeadline, formatDuration } from '../../usermodel/job'

function useNow(on: boolean, ms = 1000): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!on) return
    const t = window.setInterval(() => setNow(Date.now()), ms)
    return () => window.clearInterval(t)
  }, [on, ms])
  return now
}

const STAGE_MARK: Record<string, string> = { done: '✓', active: '', pending: '', skipped: '–', stopped: '!' }

export function AnalysisPanel({ state, job, jobState, link, busy, onCancel, onRebuild }: {
  state: UserModelState; job: BuildJob; jobState: JobState | null; link: { ok: boolean; at: number }; busy: boolean
  onCancel: () => void; onRebuild: () => void
}) {
  const live = job.status === 'running' || job.status === 'cancelling'
  const now = useNow(live)
  const head = jobHeadline(job)
  const activity = live ? jobActivity(job, now) : null
  const model = state.model
  const placement = jobState?.placement
  const otherSlot = jobState?.building_slot && jobState.building_slot !== state.active_id
    ? state.profiles.find((p) => p.id === jobState.building_slot)?.name ?? '다른 프로필' : null
  const canStart = !live && !otherSlot && !state.live_conversation && (state.inputs.takeout?.stored_events || state.inputs.account_records)
  return (
    <section className="an" aria-labelledby="an-title" aria-live="polite">
      <header className="an__head">
        <h3 id="an-title"><span className={`an__dot an__dot--${head.tone}`} aria-hidden />{head.title}</h3>
        <span className="an__time">
          {job.started_at && `${new Date(job.started_at).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })} 시작`}
          {job.started_at && (live ? ` · ${formatDuration(now - Date.parse(job.started_at))} 경과`
            : job.status === 'interrupted' && job.finished_at ? ` · 마지막 활동 ${new Date(job.finished_at).toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`
            : job.finished_at ? ` · ${formatDuration(Date.parse(job.finished_at) - Date.parse(job.started_at))} 걸림` : '')}
        </span>
      </header>

      {job.stages && job.stages.length > 0 && job.status !== 'idle' && (
        <ol className="an__stages">
          {job.stages.map((st) => (
            <li key={st.key} className={`an__stage an__stage--${st.state}`}>
              <span className="an__mark" aria-hidden>{STAGE_MARK[st.state]}</span>
              <span className="an__label">{st.label}</span>
              <span className="an__count">
                {st.state === 'active' && st.total ? `${st.done}/${st.total}` : st.state === 'skipped' ? '해당 없음' : st.state === 'stopped' ? '여기서 멈춤' : ''}
              </span>
            </li>
          ))}
        </ol>
      )}

      {activity && <p className={`an__activity ${activity.warn ? 'is-warn' : ''}`}>{activity.text}</p>}
      {live && !link.ok && (
        <p className="an__note is-warn" role="status">
          서버 응답을 받지 못하고 있어요 (마지막 확인 {new Date(link.at).toLocaleTimeString('ko-KR')}). 분석은 서버에서 계속되고, 다시 연결되면 바로 갱신돼요.
        </p>
      )}
      {live && placement?.gpu_share != null && placement.gpu_share < 0.9 && (
        <p className="an__note">
          분석 모델({placement.model})의 {Math.round(placement.gpu_share * 100)}%만 GPU 메모리에 올라가 있어 나머지는 CPU로 계산해요.
          그래서 모델 호출 한 번에 1~2분씩 걸려요.
        </p>
      )}
      {otherSlot && <p className="an__note">‘{otherSlot}’ 프로필을 분석하는 중이에요. 한 번에 한 프로필씩 분석해요.</p>}
      {(job.status === 'error' || job.status === 'interrupted') && job.error && <p className="an__error" role="alert">{job.error}</p>}
      {job.status === 'cancelled' && <p className="an__note">취소했어요. 이미 받은 모델 답은 저장돼 있어 다시 분석하면 그 부분은 바로 지나가요.</p>}
      {live && model && <p className="an__note">지금 프로필(v{model.revision})은 분석이 끝날 때까지 그대로 대화 추천에 쓰여요. 분석이 실패하거나 취소돼도 바뀌지 않아요.</p>}
      {state.live_conversation && !live && <p className="an__note">대화를 녹음하는 중에는 분석을 시작하지 않아요. 녹음이 끝나면 시작할 수 있어요.</p>}

      <div className="an__actions">
        {live ? (
          <button type="button" className="btn" disabled={busy || job.status === 'cancelling'} onClick={onCancel}>
            {job.status === 'cancelling' ? '취소하는 중…' : '분석 취소'}
          </button>
        ) : (
          <button type="button" className={`btn ${job.status === 'error' || job.status === 'interrupted' ? 'btn--primary' : ''}`}
            disabled={busy || !canStart} onClick={onRebuild}>{model ? '다시 분석' : '분석 시작'}</button>
        )}
        {model && !live && (
          <span className="an__last">
            지금 프로필 v{model.revision} · 관심사 {model.interests.length}개
            {model.build.llm_calls != null && ` · 모델 호출 ${model.build.llm_calls}회`}
            {model.build.duration_ms ? ` · ${formatDuration(model.build.duration_ms)}` : ''}
            {model.build.engine && model.build.llm_calls === 0 ? ' (저장된 모델 답으로 다시 만듦)' : ''}
            {model.build.split_calls ? ` · 나눠서 다시 물은 호출 ${model.build.split_calls}` : ''}
          </span>
        )}
      </div>
    </section>
  )
}
