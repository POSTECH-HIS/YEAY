// Typed client for the TopicFlow backend. Mirrors backend/app/schemas.py.

export type Speaker = 'A' | 'B'
export type TurnSource = 'text' | 'asr'
export type SuggestionType = 'deepening' | 'bridging' | 'transition'

export interface Turn {
  speaker: Speaker
  text: string
  timestamp: string
  source: TurnSource
}

export interface Suggestion {
  topic: string
  type: SuggestionType
  reason: string | null
}

export interface RecommendationInfo {
  status: 'ok' | 'skipped' | 'error'
  based_on_turn_count: number
  error_type: string | null
  message: string | null
  request_id: string | null
  model: string | null
  latency_ms: number | null
  context_turn_count: number | null
}

export interface Session {
  session_id: string
  created_at: string
  updated_at: string
  turns: Turn[]
  current_topic: string | null
  suggestions: Suggestion[]
  recommendation: RecommendationInfo | null
}

export interface Health {
  status: 'ok'
  llm: 'ok' | 'unreachable' | 'model_missing' | 'not_configured'
  model: string
  debug: boolean
  voice: boolean // Live Voice (local STT) available
  limits: { max_turn_chars: number; max_turns_per_session: number }
}

export class ApiError extends Error {
  readonly status: number
  readonly detail: string

  constructor(status: number, detail: string) {
    super(detail)
    this.status = status
    this.detail = detail
  }
}

const BASE = '/api'
const TIMEOUT_MS = 120_000

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response
  try {
    res = await fetch(BASE + path, {
      method,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(TIMEOUT_MS),
    })
  } catch {
    throw new ApiError(0, 'network_error')
  }
  if (!res.ok) {
    let detail = 'http_error'
    try {
      detail = (await res.json()).detail ?? detail
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, String(detail))
  }
  return (res.status === 204 ? undefined : await res.json()) as T
}

export const api = {
  health: () => request<Health>('GET', '/health'),
  createSession: () => request<Session>('POST', '/sessions'),
  getSession: (id: string) => request<Session>('GET', `/sessions/${encodeURIComponent(id)}`),
  deleteSession: (id: string) => request<void>('DELETE', `/sessions/${encodeURIComponent(id)}`),
  addTurn: (id: string, speaker: Speaker, text: string, source: TurnSource = 'text') =>
    request<Session>('POST', `/sessions/${encodeURIComponent(id)}/turns`, { speaker, text, source }),
}

const ERROR_MESSAGES: Record<string, string> = {
  network_error: '서버에 연결할 수 없어요. 백엔드가 실행 중인지 확인해 주세요.',
  session_not_found: '세션이 만료되었어요. 새 대화를 시작해 주세요.',
  empty_text: '내용을 입력해 주세요.',
  text_too_long: '발화가 너무 길어요.',
  turn_limit_reached: '이 대화의 최대 발화 수에 도달했어요. 새 대화를 시작해 주세요.',
  session_limit_reached: '열린 세션이 너무 많아요. 잠시 후 다시 시도해 주세요.',
  request_too_large: '요청이 너무 커요.',
  invalid_request: '입력값이 올바르지 않아요.',
}

export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return ERROR_MESSAGES[err.detail] ?? `요청을 처리하지 못했어요. (${err.status})`
  return '알 수 없는 오류가 발생했어요.'
}
