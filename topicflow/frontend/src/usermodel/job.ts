// Words for a profile-analysis job (pure; unit-tested). Every sentence is derived from what the server reported.

import type { BuildJob } from '../api/client.ts'
import { bi } from '../i18n.ts'

export type Tone = 'run' | 'wait' | 'ok' | 'bad' | 'idle'

/** Activity older than this reads as "no answer for a while" (a call that reads its input on the CPU takes ~1 min). */
export const QUIET_WARN_MS = 150_000

/** A duration in Korean and English units, separately (for composing into longer sentences). */
export function durationParts(ms: number): { ko: string; en: string } {
  const s = Math.max(0, Math.round(ms / 1000))
  if (s < 60) return { ko: `${s}초`, en: `${s}s` }
  const m = Math.floor(s / 60)
  const ss = String(s % 60).padStart(2, '0')
  if (m < 60) return { ko: `${m}분 ${ss}초`, en: `${m}m ${ss}s` }
  const mm = String(m % 60).padStart(2, '0')
  return { ko: `${Math.floor(m / 60)}시간 ${mm}분`, en: `${Math.floor(m / 60)}h ${mm}m` }
}

export function formatDuration(ms: number): string {
  const d = durationParts(ms)
  return bi(d.ko, d.en)
}

/** The profile is already saved and in use; only the descriptions of its interests are still being written. */
export function jobExplaining(job: BuildJob | null | undefined): boolean {
  return !!job && (job.status === 'running' || job.status === 'cancelling')
    && !!job.stages?.some((s) => s.key === 'explain' && s.state === 'active')
}

export function jobHeadline(job: BuildJob): { title: string; tone: Tone } {
  switch (job.status) {
    case 'running':
      if (job.waiting === 'live_conversation') return { title: bi('잠시 멈춤 — 대화 녹음 중', 'Paused — recording a conversation'), tone: 'wait' }
      if (job.waiting === 'model_busy') return { title: bi('대기 중 — 분석 모델 사용 중', 'Waiting — analysis model in use'), tone: 'wait' }
      if (jobExplaining(job)) return { title: bi('프로필 준비됨 — 관심사 설명 쓰는 중', 'Profile ready — writing interest descriptions'), tone: 'run' }
      return { title: bi('분석 중', 'Analysing'), tone: 'run' }
    case 'cancelling': return { title: bi('취소하는 중', 'Cancelling'), tone: 'wait' }
    case 'done': return { title: bi('분석 완료', 'Analysis done'), tone: 'ok' }
    case 'error': return { title: bi('분석 실패', 'Analysis failed'), tone: 'bad' }
    case 'interrupted': return { title: bi('분석 중단됨', 'Analysis interrupted'), tone: 'bad' }
    case 'cancelled': return { title: bi('분석 취소됨', 'Analysis cancelled'), tone: 'idle' }
    default: return { title: bi('분석 기록 없음', 'No analysis yet'), tone: 'idle' }
  }
}

/** What the model is doing now, from the job's heartbeat (tokens of the call in flight, time of the last activity). */
export function jobActivity(job: BuildJob, now: number): { text: string; warn: boolean } | null {
  if (job.status === 'cancelling') return { text: bi('진행 중인 모델 호출을 끊는 중이에요. 저장된 프로필은 바뀌지 않아요.', 'Stopping the model call in progress. The saved profile stays as it is.'), warn: false }
  if (job.status !== 'running') return null
  if (job.waiting === 'live_conversation') {
    return { text: bi('대화를 녹음하는 동안에는 모델 호출을 멈춰요 (실시간 추천이 먼저). 녹음이 끝나면 이어서 해요.', 'Model calls pause while a conversation is recorded (live suggestions come first). It resumes when recording ends.'), warn: false }
  }
  if (job.waiting === 'model_busy') {
    return { text: bi('같은 분석 모델 서버에서 다른 분석(다른 화면이나 테스트 서버)이 돌고 있어요. 동시에 돌리면 둘 다 느려져서, 끝나면 바로 시작해요.', 'Another analysis (another screen or a test server) is using the same model server. Running both would slow both down, so this one starts as soon as it ends.'), warn: false }
  }
  const quiet = job.updated_at ? now - Date.parse(job.updated_at) : 0
  const calls = job.model_calls ?? 0
  const call = calls ? `모델 호출 ${calls}번째` : '기록 정리'
  const callEn = calls ? `Model call #${calls}` : 'Preparing records'
  if (quiet > QUIET_WARN_MS) {
    const d = durationParts(quiet)
    return {
      text: bi(`${call} · ${d.ko} 동안 응답이 없어요. 모델 서버(Ollama)가 바쁘거나 멈췄을 수 있어요.`,
        `${callEn} · no response for ${d.en}. The model server (Ollama) may be busy or stuck.`),
      warn: true,
    }
  }
  if (!calls) return { text: bi('저장된 기록을 불러와 정리하는 중이에요.', 'Loading and preparing the saved records.'), warn: false }
  if ((job.model_tokens ?? 0) > 0) {
    return { text: bi(`${call} · 모델이 답을 쓰는 중 (${job.model_tokens}토큰)`, `${callEn} · the model is writing (${job.model_tokens} tokens)`), warn: false }
  }
  return { text: bi(`${call} · 모델이 입력을 읽는 중`, `${callEn} · the model is reading its input`), warn: false }
}
