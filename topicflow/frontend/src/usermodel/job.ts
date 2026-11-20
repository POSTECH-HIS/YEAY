// Words for a profile-analysis job (pure; unit-tested). Every sentence is derived from what the server reported.

import type { BuildJob } from '../api/client.ts'

export type Tone = 'run' | 'wait' | 'ok' | 'bad' | 'idle'

/** Activity older than this reads as "no answer for a while" (a call that reads its input on the CPU takes ~1 min). */
export const QUIET_WARN_MS = 150_000

export function formatDuration(ms: number): string {
  const s = Math.max(0, Math.round(ms / 1000))
  if (s < 60) return `${s}초`
  const m = Math.floor(s / 60)
  if (m < 60) return `${m}분 ${String(s % 60).padStart(2, '0')}초`
  return `${Math.floor(m / 60)}시간 ${String(m % 60).padStart(2, '0')}분`
}

/** The profile is already saved and in use; only the descriptions of its interests are still being written. */
export function jobExplaining(job: BuildJob | null | undefined): boolean {
  return !!job && (job.status === 'running' || job.status === 'cancelling')
    && !!job.stages?.some((s) => s.key === 'explain' && s.state === 'active')
}

export function jobHeadline(job: BuildJob): { title: string; tone: Tone } {
  switch (job.status) {
    case 'running':
      if (job.waiting === 'live_conversation') return { title: '잠시 멈춤 — 대화 녹음 중', tone: 'wait' }
      if (job.waiting === 'model_busy') return { title: '대기 중 — 분석 모델 사용 중', tone: 'wait' }
      if (jobExplaining(job)) return { title: '프로필 준비됨 — 관심사 설명 쓰는 중', tone: 'run' }
      return { title: '분석 중', tone: 'run' }
    case 'cancelling': return { title: '취소하는 중', tone: 'wait' }
    case 'done': return { title: '분석 완료', tone: 'ok' }
    case 'error': return { title: '분석 실패', tone: 'bad' }
    case 'interrupted': return { title: '분석 중단됨', tone: 'bad' }
    case 'cancelled': return { title: '분석 취소됨', tone: 'idle' }
    default: return { title: '분석 기록 없음', tone: 'idle' }
  }
}

/** What the model is doing now, from the job's heartbeat (tokens of the call in flight, time of the last activity). */
export function jobActivity(job: BuildJob, now: number): { text: string; warn: boolean } | null {
  if (job.status === 'cancelling') return { text: '진행 중인 모델 호출을 끊는 중이에요. 저장된 프로필은 바뀌지 않아요.', warn: false }
  if (job.status !== 'running') return null
  if (job.waiting === 'live_conversation') {
    return { text: '대화를 녹음하는 동안에는 모델 호출을 멈춰요 (실시간 추천이 먼저). 녹음이 끝나면 이어서 해요.', warn: false }
  }
  if (job.waiting === 'model_busy') {
    return { text: '같은 분석 모델 서버에서 다른 분석(다른 화면이나 테스트 서버)이 돌고 있어요. 동시에 돌리면 둘 다 느려져서, 끝나면 바로 시작해요.', warn: false }
  }
  const quiet = job.updated_at ? now - Date.parse(job.updated_at) : 0
  const calls = job.model_calls ?? 0
  const call = calls ? `모델 호출 ${calls}번째` : '기록 정리'
  if (quiet > QUIET_WARN_MS) {
    return { text: `${call} · ${formatDuration(quiet)} 동안 응답이 없어요. 모델 서버(Ollama)가 바쁘거나 멈췄을 수 있어요.`, warn: true }
  }
  if (!calls) return { text: '저장된 기록을 불러와 정리하는 중이에요.', warn: false }
  if ((job.model_tokens ?? 0) > 0) return { text: `${call} · 모델이 답을 쓰는 중 (${job.model_tokens}토큰)`, warn: false }
  return { text: `${call} · 모델이 입력을 읽는 중`, warn: false }
}
