// Typed client for the TopicFlow backend. Mirrors backend/app/schemas.py.

export type Speaker = 'A' | 'B'
export type TurnSource = 'text' | 'asr'
export type SuggestionType = 'deepening' | 'bridging' | 'transition'
export type RecommendationMode = 'conversation' | 'personalized'
export type SuggestionBasis = 'conversation' | 'interest' | 'search'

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
  basis: SuggestionBasis
  interest: string | null // debug only
  video_id: string | null // debug only
}

export interface Video {
  video_id: string
  title: string
  channel: string
  url: string
  thumbnail_url: string | null
  published_at: string | null
}

export interface SearchState {
  status: 'planned' | 'ok' | 'empty' | 'error' // 'planned' = not executed yet
  query: string
  videos: Video[]
  error_type: string | null
  message: string | null
  cached: boolean
  based_on_turn_count: number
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
  mode: RecommendationMode
  personalization: 'used' | 'no_profile' | 'no_relevant_interest' | null
  used_interests: string[] | null
}

export interface Session {
  session_id: string
  created_at: string
  updated_at: string
  turns: Turn[]
  current_topic: string | null
  suggestions: Suggestion[]
  recommendation: RecommendationInfo | null
  mode: RecommendationMode
  profile_speaker: Speaker
  search: SearchState | null
}

export interface CompareItem {
  current_topic: string | null
  suggestions: Suggestion[]
  recommendation: RecommendationInfo
}

export interface CompareResult {
  conversation: CompareItem | null
  personalized: CompareItem | null
}

export interface Interest {
  id: string
  name: string
  category: string
  keywords: string[]
  signals: { watch: number; search: number; subscription: number }
  recent_ratio: number
  last_seen: string | null
  confidence: number
  confidence_label: '높음' | '보통' | '낮음'
  evidence: string[]
  top_channels: string[]
  user_edited: boolean
}

export interface Profile {
  created_at: string
  updated_at: string
  model: string
  summary: {
    watch_count: number
    search_count: number
    subscription_count: number
    first_time: string | null
    last_time: string | null
    analyzed_items: number
    llm_chunks: number
    failed_chunks: number
  }
  top_channels: { name: string; watch_count: number; subscribed: boolean }[]
  interests: Interest[]
  note: string
}

export interface ProfileSlot {
  id: string
  name: string
  created_at: string
  has_profile: boolean
  interest_count: number
  building: boolean
}

export interface ProfileState {
  enabled: boolean
  has_extract: boolean
  job: { status: 'idle' | 'running' | 'done' | 'error'; stage: string | null; progress: number; error: string | null }
  profile: Profile | null // the active profile (used for personalized recommendations)
  active_id: string | null
  profiles: ProfileSlot[]
}

export interface InterestUpdate {
  name?: string
  category?: string
  keywords?: string[]
}

export interface Health {
  status: 'ok'
  llm: 'ok' | 'unreachable' | 'model_missing' | 'not_configured'
  model: string
  debug: boolean
  auth_required: boolean
  profile_enabled: boolean
  search_enabled: boolean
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
const TOKEN_KEY = 'topicflow.access_token'

// Access token for servers with TOPICFLOW_ACCESS_TOKEN set. Kept only in this browser.
export const accessToken = {
  get(): string | null {
    try {
      return localStorage.getItem(TOKEN_KEY)
    } catch {
      return null
    }
  },
  set(token: string | null) {
    try {
      if (token) localStorage.setItem(TOKEN_KEY, token)
      else localStorage.removeItem(TOKEN_KEY)
    } catch {
      /* storage unavailable */
    }
  },
}

async function request<T>(method: string, path: string, body?: unknown, rawBody?: string): Promise<T> {
  let res: Response
  const headers: Record<string, string> = {}
  if (body !== undefined || rawBody !== undefined) headers['Content-Type'] = 'application/json'
  const token = accessToken.get()
  if (token) headers.Authorization = `Bearer ${token}`
  try {
    res = await fetch(BASE + path, {
      method,
      headers,
      body: rawBody ?? (body === undefined ? undefined : JSON.stringify(body)),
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
  setMode: (id: string, mode: RecommendationMode, profile_speaker: Speaker) =>
    request<Session>('POST', `/sessions/${encodeURIComponent(id)}/mode`, { mode, profile_speaker }),
  compare: (id: string) => request<CompareResult>('POST', `/sessions/${encodeURIComponent(id)}/compare`),
  runSearch: (id: string) => request<Session>('POST', `/sessions/${encodeURIComponent(id)}/search`),

  getProfile: () => request<ProfileState>('GET', '/profile'),
  importProfile: (extractJson: string) => request<ProfileState>('POST', '/profile/import', undefined, extractJson),
  refreshProfile: () => request<ProfileState>('POST', '/profile/refresh'),
  updateInterest: (id: string, update: InterestUpdate) =>
    request<ProfileState>('PATCH', `/profile/interests/${encodeURIComponent(id)}`, update),
  deleteInterest: (id: string) => request<ProfileState>('DELETE', `/profile/interests/${encodeURIComponent(id)}`),
  deleteProfile: () => request<ProfileState>('DELETE', '/profile'),
  createProfileSlot: (name: string) => request<ProfileState>('POST', '/profiles', { name }),
  activateProfileSlot: (id: string) => request<ProfileState>('POST', `/profiles/${encodeURIComponent(id)}/activate`),
  renameProfileSlot: (id: string, name: string) => request<ProfileState>('PATCH', `/profiles/${encodeURIComponent(id)}`, { name }),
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
  unauthorized: '접근 토큰이 필요하거나 올바르지 않아요.',
  profile_disabled: '서버에서 프로필 기능이 꺼져 있어요. (TOPICFLOW_ACCESS_TOKEN 설정 필요)',
  profile_job_running: '프로필을 분석하는 중이에요. 잠시 후 다시 시도해 주세요.',
  no_extract: '먼저 YouTube 데이터를 가져와 주세요.',
  no_profile: '프로필이 없어요.',
  profile_not_found: '프로필을 찾을 수 없어요. 새로고침해 주세요.',
  too_many_profiles: '프로필은 최대 10개까지 만들 수 있어요.',
  interest_not_found: '관심사를 찾을 수 없어요. 새로고침해 주세요.',
  invalid_extract: 'TopicFlow 추출 파일 형식이 아니에요. takeout_extract.py로 만든 JSON을 선택해 주세요.',
  no_planned_search: '실행할 검색이 없어요.',
}

export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return ERROR_MESSAGES[err.detail] ?? `요청을 처리하지 못했어요. (${err.status})`
  return '알 수 없는 오류가 발생했어요.'
}
