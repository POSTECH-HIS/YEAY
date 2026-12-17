// The profile analysis as the server records it (GET /api/usermodel/job): which stage runs, which are done, what the
// model is doing right now, where it runs, and what happens next. Nothing here is estimated: there is no overall
// percentage (stages differ in cost by orders of magnitude) and no timer-driven animation; counts come from the
// server ("4/20"), the clock from its timestamps.

import { useEffect, useState } from 'react'
import type { BuildJob, JobState, UserModelState } from '../../api/client'
import { jobActivity, jobHeadline, durationParts } from '../../usermodel/job'
import { bi, serverText } from '../../i18n'
import { B, Tx } from '../Tx'

function useNow(on: boolean, ms = 1000): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!on) return
    const t = window.setInterval(() => setNow(Date.now()), ms)
    return () => window.clearInterval(t)
  }, [on, ms])
  return now
}

const clock = (at: number | string) => new Date(at).toLocaleTimeString('ko-KR', { hour12: false })

/** Start time, then elapsed (running) / last activity (interrupted) / duration (finished). */
function timeLine(job: BuildJob, live: boolean, now: number): string {
  const started = job.started_at!
  const at = new Date(started).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false })
  let ko = `${at} 시작`
  let en = `started ${at}`
  if (live) {
    const d = durationParts(now - Date.parse(started))
    ko += ` · ${d.ko} 경과`
    en += ` · ${d.en} elapsed`
  } else if (job.status === 'interrupted' && job.finished_at) {
    const t = new Date(job.finished_at).toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
    ko += ` · 마지막 활동 ${t}`
    en += ` · last activity ${t}`
  } else if (job.finished_at) {
    const d = durationParts(Date.parse(job.finished_at) - Date.parse(started))
    ko += ` · ${d.ko} 걸림`
    en += ` · took ${d.en}`
  }
  return bi(ko, en)
}

/** The saved profile in one line: version, interests, model calls, build time. */
function lastBuild(model: NonNullable<UserModelState['model']>): string {
  const b = model.build
  const d = b.duration_ms ? durationParts(b.duration_ms) : null
  const ko = [`지금 프로필 v${model.revision} · 관심사 ${model.interests.length}개`,
    b.llm_calls != null ? ` · 모델 호출 ${b.llm_calls}회` : '',
    d ? ` · ${d.ko}` : '',
    b.engine && b.llm_calls === 0 ? ' (저장된 모델 답으로 다시 만듦)' : '',
    b.split_calls ? ` · 나눠서 다시 물은 호출 ${b.split_calls}` : ''].join('')
  const en = [`Current profile v${model.revision} · ${model.interests.length} interests`,
    b.llm_calls != null ? ` · ${b.llm_calls} model calls` : '',
    d ? ` · ${d.en}` : '',
    b.engine && b.llm_calls === 0 ? ' (rebuilt from saved model answers)' : '',
    b.split_calls ? ` · ${b.split_calls} calls re-asked in parts` : ''].join('')
  return bi(ko, en)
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
    ? state.profiles.find((p) => p.id === jobState.building_slot)?.name ?? null : undefined
  const canStart = !live && otherSlot === undefined && !state.live_conversation && (state.inputs.takeout?.stored_events || state.inputs.account_records)
  return (
    <section className="an" aria-labelledby="an-title" aria-live="polite">
      <header className="an__head">
        <h3 id="an-title"><span className={`an__dot an__dot--${head.tone}`} aria-hidden /><Tx>{head.title}</Tx></h3>
        {job.started_at && <Tx className="an__time">{timeLine(job, live, now)}</Tx>}
      </header>

      {job.stages && job.stages.length > 0 && job.status !== 'idle' && (
        <ol className="an__stages">
          {job.stages.map((st) => (
            <li key={st.key} className={`an__stage an__stage--${st.state}`}>
              <span className="an__mark" aria-hidden>{STAGE_MARK[st.state]}</span>
              <span className="an__label"><Tx>{serverText(st.label)}</Tx></span>
              <span className="an__count">
                {st.state === 'active' && st.total ? `${st.done}/${st.total}` : st.state === 'skipped' ? <B ko="해당 없음" en="Not needed" inline />
                  : st.state === 'stopped' ? <B ko="여기서 멈춤" en="Stopped here" inline /> : ''}
              </span>
            </li>
          ))}
        </ol>
      )}

      {activity && <p className={`an__activity ${activity.warn ? 'is-warn' : ''}`}><Tx>{activity.text}</Tx></p>}
      {live && !link.ok && (
        <p className="an__note is-warn" role="status">
          <Tx>{bi(`서버 응답을 받지 못하고 있어요 (마지막 확인 ${clock(link.at)}). 분석은 서버에서 계속되고, 다시 연결되면 바로 갱신돼요.`,
            `No answer from the server (last check ${clock(link.at)}). The analysis keeps running on the server; this updates as soon as it reconnects.`)}</Tx>
        </p>
      )}
      {live && placement?.gpu_share != null && placement.gpu_share < 0.9 && (
        <p className="an__note">
          <Tx>{bi(`분석 모델(${placement.model})의 ${Math.round(placement.gpu_share * 100)}%만 GPU 메모리에 올라가 있어 나머지는 CPU로 계산해요. 그래서 모델 호출 한 번에 1~2분씩 걸려요.`,
            `Only ${Math.round(placement.gpu_share * 100)}% of the analysis model (${placement.model}) fits in GPU memory; the rest runs on the CPU, so each model call takes 1–2 minutes.`)}</Tx>
        </p>
      )}
      {otherSlot !== undefined && <p className="an__note"><Tx>{otherSlot
        ? bi(`‘${otherSlot}’ 프로필을 분석하는 중이에요. 한 번에 한 프로필씩 분석해요.`, `Analysing the profile ‘${otherSlot}’. Profiles are analysed one at a time.`)
        : bi('다른 프로필을 분석하는 중이에요. 한 번에 한 프로필씩 분석해요.', 'Analysing another profile. Profiles are analysed one at a time.')}</Tx></p>}
      {(job.status === 'error' || job.status === 'interrupted') && job.error && <p className="an__error" role="alert"><Tx>{serverText(job.error)}</Tx></p>}
      {job.status === 'cancelled' && <p className="an__note"><B ko="취소했어요. 이미 받은 모델 답은 저장돼 있어 다시 분석하면 그 부분은 바로 지나가요." en="Cancelled. Model answers already received are kept, so analysing again skips that part." /></p>}
      {live && model && <p className="an__note"><Tx>{bi(`지금 프로필(v${model.revision})은 분석이 끝날 때까지 그대로 대화 추천에 쓰여요. 분석이 실패하거나 취소돼도 바뀌지 않아요.`, `The current profile (v${model.revision}) keeps being used for suggestions until the analysis ends. It stays as it is if the analysis fails or is cancelled.`)}</Tx></p>}
      {state.live_conversation && !live && <p className="an__note"><B ko="대화를 녹음하는 중에는 분석을 시작하지 않아요. 녹음이 끝나면 시작할 수 있어요." en="Analysis doesn't start while a conversation is being recorded. You can start it when recording ends." /></p>}

      <div className="an__actions">
        {live ? (
          <button type="button" className="btn" disabled={busy || job.status === 'cancelling'} onClick={onCancel}>
            {job.status === 'cancelling' ? <B ko="취소하는 중…" en="Cancelling…" /> : <B ko="분석 취소" en="Cancel analysis" />}
          </button>
        ) : (
          <button type="button" className={`btn ${job.status === 'error' || job.status === 'interrupted' ? 'btn--primary' : ''}`}
            disabled={busy || !canStart} onClick={onRebuild}>{model ? <B ko="다시 분석" en="Analyse again" /> : <B ko="분석 시작" en="Start analysis" />}</button>
        )}
        {model && !live && (
          <Tx className="an__last">{lastBuild(model)}</Tx>
        )}
      </div>
    </section>
  )
}
