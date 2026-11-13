// Typed client for the TopicFlow backend. Mirrors backend/app/chat/schemas.py.

import { authHeaders, reportUnauthorized } from './auth'

export { accessToken, needsTokenGate, onUnauthorized, phonePass } from './auth'

export type Speaker = 'A' | 'B'
export type TurnSource = 'text' | 'asr'
export type SuggestionType = 'deepening' | 'bridging' | 'transition'
export type RecommendationMode = 'conversation' | 'personalized'
export type SuggestionBasis = 'conversation' | 'interest' | 'search'

export type TurnSpeaker = Speaker | 'U' // U = automatic attribution could not say who spoke

export interface Turn {
  speaker: TurnSpeaker
  text: string
  timestamp: string
  source: TurnSource
  // automatic speaker attribution (voice turns of a shared session, backend chat/voice_bridge.py)
  utterance_id?: string | null
  voice?: string | null // "1" | "2": first / second voice the diarizer registered in this voice session
  speaker_status?: 'confirmed' | 'provisional' | 'unknown' | null
  speaker_confidence?: number | null
  speaker_reason?: string | null
  revisions?: number
}

export type Condition = 'context_only' | 'youtube_only' | 'context_youtube'

export interface Suggestion {
  topic: string
  type: SuggestionType
  reason: string | null
  basis: SuggestionBasis
  interest: string | null // debug only
  video_id: string | null // debug only
  id: string | null
  source: 'context' | 'youtube'
  explanation: string | null // deterministic, built from stored data (no video titles)
  connection_type: string | null // debug only
  related_interest_ids: string[]
  context_turns: number[] // debug only
  engagement: string | null // debug only
  score: number | null // debug only
  factors: Record<string, number> | null // debug only
  provenance?: Provenance | null // shared sessions: model claims vs verified facts (backend topics/provenance.py)
}

// ---- shared (multi-device) session, backend chat/pair_routes.py ----
export type DataSourceKind = 'live' | 'imported' | 'cached' | 'demo' | 'none'
export type Viewer = 'A' | 'B' | 'operator'

export interface ProvenanceInterest {
  participant: Speaker | null
  interest_id: string | null
  name: string | null // null when redacted for this viewer
  data_source: DataSourceKind | null
  confidence: number
  evidence_count: number
  evidence_sources: Record<string, number>
  engagement: string | null
  connection: { type: string; matched_terms: string[]; matched_turns: number[]; mentioned_by: string[]; bridge: string | null }
  partner_link: { kind: 'same' | 'bridge'; bridge: string | null; partner_interest: string } | null
  redacted?: boolean
}

export interface Provenance {
  generated_at: string
  model_generated: { topic: string; type: string; cited_turns: number[]; cited_interest: string | null }
  verified: { conversation: { n: number; speaker: Speaker; text: string }[]; interest: ProvenanceInterest | null }
  unverified_claims: string[]
  basis: 'conversation' | 'interest' | 'conversation+interest'
}

export interface ParticipantInfo {
  speaker: Speaker
  kind: DataSourceKind
  ref: string | null
  label: string | null
  interest_count: number
  has_model: boolean
  note: string
  interests: ParticipantInterest[] // partner's private imported interests are left out of a participant's view
}

export interface ParticipantInterest {
  id: string // "A:<interest_id>"
  name: string
  categories: string[]
  confidence: number
  evidence_count: number
  engagement: string
  related_topics: string[]
  confirmed: boolean
  visibility: 'private' | 'shareable'
}

export interface PairConnection {
  a: string | null
  b: string | null
  a_name: string | null
  b_name: string | null
  kind: 'same' | 'bridge' | 'category'
  bridge: string | null
  strength: number
}

export interface VoiceLinkState {
  attached: boolean
  voice_session?: string
  diarization?: boolean
  enrollment: { mapping: Record<string, Speaker>; enrolling: Speaker | null; status: 'idle' | 'listening' | 'done' | 'failed'; message: string | null; heard: Record<string, number> }
}

export interface SharedSession extends Session {
  voice: VoiceLinkState | null
  participants: Record<Speaker, ParticipantInfo> | null
  pair: PairConnection[] | null
  join_code: string | null
  version: number
}

export interface SharedOptions {
  kinds: Record<DataSourceKind, { available: boolean; note: string }>
  imported_disabled_reason: string | null
  profiles: { id: string; name: string; kind: 'imported'; has_model: boolean; interest_count: number }[]
  demo: { key: string; label: string; description: string; interest_count: number }[]
}

export interface EvidenceRecord {
  source_type: string
  title: string
  channel: string | null
  timestamp: string | null
  signals: { tags: string[]; topic_categories: string[] }
}

export interface SuggestionEvidence {
  suggestion_id: string
  participant?: Speaker
  data_source?: DataSourceKind
  interest: string | null
  confidence?: number | null
  evidence_total?: number
  records: EvidenceRecord[]
  note: string
  redacted?: boolean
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
  personalization: Personalization | null
  used_interests: string[] | null
  generated_at?: string | null // when the round finished (shared sessions)
  condition: Condition
  trigger: string | null
  held: boolean
}

export type Personalization = 'used' | 'no_profile' | 'no_relevant_interest' | 'insufficient_data' | 'not_applicable'

export interface ConversationContext {
  current_topic: string | null
  recent_topics: string[]
  topic_history: { topic: string; from_turn: number; to_turn: number }[]
  topic_transition: 'start' | 'continue' | 'shift' | 'return' | 'unknown'
  mentioned_entities: { text: string; kind: string }[]
  expressed_interests: { name: string; speaker: 'A' | 'B' | 'unknown' }[]
  recent_questions: { turn: number; speaker: string }[]
  conversation_direction: string | null
  opportunities: string[]
  based_on_turn_count: number
}

/** One recommendation round as recorded by the server (debug mode only). */
export interface RoundTrace {
  turn_count: number
  condition: Condition
  trigger: string
  held?: boolean
  status?: string
  latency_ms?: number | null
  model?: string | null
  prompt_version?: string
  personalization?: string
  error_type?: string | null
  attempts?: number
  stages_ms?: Record<string, number>
  links?: {
    interest_id: string
    name: string
    connection_type: string
    strength: number
    confidence: number
    score: number
    matched_terms: string[]
    matched_turns: number[]
    mentioned_by: string[]
    bridge: string | null
    eligible: boolean
    excluded_reason: string | null
  }[]
  offered_interest_ids?: string[]
  raw_candidates?: { topic: string; type: string; interest_id: string; context_turns: number[] }[]
  ranking?: { topic: string; type: string; interest_id: string | null; context_turns: number[]; factors: Record<string, number>; score: number; rejected: string | null }[]
  context?: ConversationContext | null
  final?: Suggestion[]
  kept_shown?: boolean
}

export type FeedbackAction = 'used' | 'helpful' | 'not_helpful' | 'dismissed'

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
  condition: Condition
  profile_name: string | null
  context: ConversationContext | null
  traces: RoundTrace[] | null // debug only
  flow?: Flow | null // presentation policy (backend topics/flow.py)
  feedback: { suggestion_id: string; topic: string; source: string; action: FeedbackAction; condition: Condition; turn_count: number; at: string }[] | null
}

export type FlowState = 'warming_up' | 'needs_help' | 'flowing' | 'steady'
export interface Flow {
  state: FlowState
  reason: string
}

// ---- Scenario Replay (backend app/replay) ----
export interface ReplayScenarioMeta {
  id: string
  letter: string
  title: string
  situation: string
  turns: number
  two_users: boolean
}
export interface SampleInterest {
  name: string
  categories: string[]
  engagement: string
  confidence: number
  evidence_count: number
  related_topics: string[]
  confirmed: boolean
  status: string
}
export interface ModelSummary {
  key: string
  label: string
  synthetic: boolean
  description: string
  interests: SampleInterest[]
}
export interface ReplayLaneSpec {
  id: string
  label: string
  condition: Condition
  speaker: Speaker
  model: string | null
}
export interface ReplayScenario extends Omit<ReplayScenarioMeta, 'turns'> {
  goal: string
  roles: Record<string, string>
  turns: { speaker: Speaker; text: string }[]
  expected: string[]
  checks: string[]
  lanes: ReplayLaneSpec[]
  owner_model: ModelSummary
  partner_model: ModelSummary | null
  profile_available: boolean
}
export interface ReplayLink {
  name: string
  connection_type: string
  matched_terms: string[]
  matched_turns: number[]
  eligible: boolean
  excluded_reason: string | null
  confidence: number
  bridge: string | null
}
export interface ReplaySuggestion {
  id: string | null
  topic: string
  type: SuggestionType
  source: 'context' | 'youtube'
  explanation: string | null
  interest: string | null
  connection_type: string | null
  engagement: string | null
}
export interface ReplayLaneStep {
  lane_id: string
  ran: boolean
  held: boolean
  trigger: string | null
  status: string | null
  error_type: string | null
  latency_ms: number | null
  wall_ms: number
  stages_ms: Record<string, number> | null
  kept_shown: boolean
  current_topic: string | null
  transition: string | null
  personalization: string | null
  flow: Flow
  suggestions: ReplaySuggestion[]
  links: ReplayLink[]
  candidates?: { topic: string; type: string | null; rejected: string | null; score: number | null }[] // debug only
}
export interface ReplayStep {
  index: number
  speaker: Speaker
  text: string
  lanes: ReplayLaneStep[]
}
export interface ReplayRun {
  run_id: string
  scenario_id: string
  model: 'sample' | 'profile'
  next_index: number
  total: number
  finished: boolean
  lanes: { id: string; label: string; condition: Condition; speaker: Speaker; model_label: string | null }[]
  steps: ReplayStep[]
  checks: { check: string; passed: boolean }[] | null
}

export interface CompareItem {
  current_topic: string | null
  suggestions: Suggestion[]
  recommendation: RecommendationInfo
}

export interface CompareResult {
  conversation: CompareItem | null
  personalized: CompareItem | null
  conditions: Partial<Record<Condition, CompareItem>>
}

export type Category = 'hobbies_activities' | 'entertainment_media' | 'learning' | 'cultural' | 'lifestyle'
export type Engagement = 'content_consumption' | 'learning_exploration' | 'activity_interest' | 'confirmed_participation' | 'unknown'
export type SourceType = 'subscription' | 'liked_video' | 'playlist_item' | 'watch_history' | 'search_history' | 'user_provided'

export interface ConfidenceBreakdown {
  distinct_items: number
  distinct_channels: number
  source_types: SourceType[]
  reliability: number
  volume: number
  diversity: number
  concentration: number
  specificity: number
  recency: number
  user_confirmed: boolean
  formula: string
  weights_version: string
}

export interface UserInterest {
  interest_id: string
  canonical_name: string
  categories: Category[]
  related_topics: string[]
  evidence_ids: string[]
  evidence_count: number
  evidence_sources: Partial<Record<SourceType, number>>
  confidence: number
  confidence_breakdown: ConfidenceBreakdown | null
  engagement_type: Engagement
  first_seen: string | null
  last_seen: string | null
  recency_days: number | null
  user_confirmed: boolean
  status: 'active' | 'disabled'
  visibility: 'private' | 'shareable'
  origin: 'inferred' | 'manual'
  user_edited_fields: string[]
  inferred_at: string
  updated_at: string
}

export interface Evidence {
  evidence_id: string
  source_type: SourceType
  source_id: string | null
  title: string
  channel_id: string | null
  channel_title: string | null
  timestamp: string | null
  description: string | null
  tags: string[]
  topic_categories: string[]
  weight: number
  extracted_topics: string[]
  collected_via?: 'oauth' | 'takeout' | 'api_file' | 'user_list' | null
  collected_at?: string | null
}

export interface YouTubeConfig {
  configured: boolean
  client_present: boolean
  profiles_enabled: boolean
  client_type: string | null
  project_id: string | null
  redirect_uri: string
  redirect_ok: boolean
  scope: string
  available: string[]
  not_available: Record<string, string>
}

export interface YouTubeSlotStatus {
  slot_id: string
  name?: string
  connected: boolean
  connected_at?: string
  channel_title?: string | null
  last_sync?: { at: string; status: 'ok' | 'empty' | 'error'; counts?: Record<string, number>; records?: number; error?: string } | null
  refreshable?: boolean
  syncing: boolean
}

export interface UserModel {
  version: 2
  created_at: string
  updated_at: string
  sources: { source_type: SourceType; available: boolean; records: number; note: string }[]
  build: {
    model: string | null
    prompt_versions: Record<string, string>
    weights_version: string
    analyzed_items: number
    llm_chunks: number
    failed_chunks: number
    excluded_sensitive: number
    dropped_unsupported: number
    data_first: string | null
    data_last: string | null
    duration_ms: number | null
  }
  interests: UserInterest[]
  rejected: string[]
  note: string
}

export interface ProfileSlot {
  id: string
  name: string
  created_at: string
  has_model: boolean
  interest_count: number
  building: boolean
}

export interface UserModelState {
  enabled: boolean
  active_id: string | null
  profiles: ProfileSlot[]
  job: { status: 'idle' | 'running' | 'done' | 'error'; stage: string | null; progress: number; error: string | null; slot: string | null }
  model: UserModel | null
  legacy_extract: boolean
  min_confidence: number
  imported?: string
}

export interface InterestPatch {
  canonical_name?: string
  categories?: Category[]
  related_topics?: string[]
  user_confirmed?: boolean
  participation_confirmed?: boolean
  status?: 'active' | 'disabled'
  visibility?: 'private' | 'shareable'
}

export interface InterestCreate {
  canonical_name: string
  categories: Category[]
  related_topics?: string[]
  participation_confirmed?: boolean
}

export interface Health {
  status: 'ok'
  llm: 'ok' | 'unreachable' | 'model_missing' | 'not_configured'
  model: string
  debug: boolean
  voice: boolean // Live Voice (local STT) available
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
async function request<T>(method: string, path: string, body?: unknown, rawBody?: string): Promise<T> {
  let res: Response
  const headers = authHeaders(body !== undefined || rawBody !== undefined)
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
    if (res.status === 401 || (res.status === 403 && detail === 'forbidden')) reportUnauthorized()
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

  setCondition: (id: string, condition: Condition, profile_speaker: Speaker) =>
    request<Session>('POST', `/sessions/${encodeURIComponent(id)}/condition`, { condition, profile_speaker }),
  refresh: (id: string) => request<Session>('POST', `/sessions/${encodeURIComponent(id)}/refresh`),
  feedback: (id: string, suggestion_id: string, action: FeedbackAction) =>
    request<Session>('POST', `/sessions/${encodeURIComponent(id)}/feedback`, { suggestion_id, action }),

  // Shared session (phone + operator screen)
  sharedOptions: () => request<SharedOptions>('GET', '/shared/options'),
  sharedCreate: () => request<SharedSession>('POST', '/shared'),
  sharedJoin: (code: string, as: Speaker) =>
    request<{ session_id: string; phone_token?: string }>('GET', `/shared/join/${encodeURIComponent(code)}?as=${as}`),
  sharedGet: (id: string, viewer: Viewer) => request<SharedSession>('GET', `/shared/${encodeURIComponent(id)}?viewer=${viewer}`),
  sharedBind: (id: string, speaker: Speaker, kind: 'none' | 'imported' | 'demo', ref: string | null, viewer: Viewer = 'operator') =>
    request<SharedSession>('PUT', `/shared/${encodeURIComponent(id)}/participants/${speaker}?viewer=${viewer}`, { kind, ref }),
  sharedAttachVoice: (id: string, voiceSessionId: string, viewer: Viewer) =>
    request<SharedSession>('POST', `/shared/${encodeURIComponent(id)}/voice?viewer=${viewer}`, { voice_session_id: voiceSessionId }),
  sharedEnroll: (id: string, participant: Speaker, viewer: Viewer) =>
    request<SharedSession>('POST', `/shared/${encodeURIComponent(id)}/enroll?viewer=${viewer}`, { participant }),
  sharedResetEnroll: (id: string, viewer: Viewer) => request<SharedSession>('DELETE', `/shared/${encodeURIComponent(id)}/enroll?viewer=${viewer}`),
  sharedPersonalization: (id: string, on: boolean, viewer: Viewer) => request<SharedSession>('POST', `/shared/${encodeURIComponent(id)}/personalization?viewer=${viewer}`, { on }),
  sharedTurn: (id: string, speaker: Speaker, text: string, source: TurnSource, viewer: Viewer) =>
    request<SharedSession>('POST', `/shared/${encodeURIComponent(id)}/turns?viewer=${viewer}`, { speaker, text, source }),
  sharedRefresh: (id: string, viewer: Viewer) => request<SharedSession>('POST', `/shared/${encodeURIComponent(id)}/refresh?viewer=${viewer}`),
  sharedReset: (id: string, viewer: Viewer) => request<SharedSession>('POST', `/shared/${encodeURIComponent(id)}/reset?viewer=${viewer}`),
  sharedEvidence: (id: string, suggestionId: string, viewer: Viewer) =>
    request<SuggestionEvidence>('GET', `/shared/${encodeURIComponent(id)}/evidence/${encodeURIComponent(suggestionId)}?viewer=${viewer}`),

  // YouTube account connection (OAuth, youtube.readonly); secrets and tokens stay on the server
  youtubeConfig: () => request<YouTubeConfig>('GET', '/oauth/youtube/config'),
  youtubeStatus: () => request<{ slots: YouTubeSlotStatus[] }>('GET', '/oauth/youtube/status'),
  youtubeStart: (body: { slot_id?: string; name?: string; return_to: string }) =>
    request<{ auth_url: string; slot_id: string }>('POST', '/oauth/youtube/start', body),
  youtubeSync: (slotId: string) => request<YouTubeSlotStatus>('POST', `/oauth/youtube/${encodeURIComponent(slotId)}/sync`),
  youtubeDisconnect: (slotId: string) => request<YouTubeSlotStatus>('DELETE', `/oauth/youtube/${encodeURIComponent(slotId)}`),

  // Scenario Replay (real pipeline on prepared scripts)
  replayLibrary: () => request<{ scenarios: ReplayScenarioMeta[]; profile_available: boolean }>('GET', '/replay/scenarios'),
  replayScenario: (id: string) => request<ReplayScenario>('GET', `/replay/scenarios/${encodeURIComponent(id)}`),
  replayCreate: (scenario_id: string, model: 'sample' | 'profile') => request<ReplayRun>('POST', '/replay/runs', { scenario_id, model }),
  replayStep: (runId: string) => request<ReplayRun>('POST', `/replay/runs/${encodeURIComponent(runId)}/step`),
  replayDelete: (runId: string) => request<void>('DELETE', `/replay/runs/${encodeURIComponent(runId)}`),

  // User Model of the active profile slot
  getUserModel: () => request<UserModelState>('GET', '/usermodel'),
  importUserData: (json: string) => request<UserModelState>('POST', '/usermodel/import', undefined, json),
  rebuildUserModel: () => request<UserModelState>('POST', '/usermodel/rebuild'),
  patchInterest: (id: string, patch: InterestPatch) => request<UserModelState>('PATCH', `/usermodel/interests/${encodeURIComponent(id)}`, patch),
  addInterest: (body: InterestCreate) => request<UserModelState>('POST', '/usermodel/interests', body),
  removeInterest: (id: string) => request<UserModelState>('DELETE', `/usermodel/interests/${encodeURIComponent(id)}`),
  interestEvidence: (id: string) => request<{ interest_id: string; evidence: Evidence[] }>('GET', `/usermodel/interests/${encodeURIComponent(id)}/evidence`),
  deleteUserData: () => request<UserModelState>('DELETE', '/usermodel'),
  // profile slots (one per person)
  createProfileSlot: (name: string) => request<unknown>('POST', '/profiles', { name }),
  activateProfileSlot: (id: string) => request<unknown>('POST', `/profiles/${encodeURIComponent(id)}/activate`),
  renameProfileSlot: (id: string, name: string) => request<unknown>('PATCH', `/profiles/${encodeURIComponent(id)}`, { name }),
  deleteProfileSlot: (id: string) => request<unknown>('DELETE', `/profiles/${encodeURIComponent(id)}`),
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
  forbidden: '이 화면에서는 할 수 없는 작업이에요.',
  too_many_attempts: '잘못된 코드가 너무 많이 입력됐어요. 1분 뒤 다시 시도해 주세요.',
  profile_disabled: '서버에서 프로필 기능이 꺼져 있어요. (TOPICFLOW_ACCESS_TOKEN 설정 필요)',
  usermodel_conflict: '사용자 모델을 만드는 중이거나 이미 같은 관심사가 있어요.',
  no_evidence: '먼저 YouTube 데이터를 가져와 주세요.',
  no_user_model: '사용자 모델이 없어요. 먼저 데이터를 가져와 주세요.',
  interest_not_allowed: '민감한 주제는 관심사로 추가할 수 없어요.',
  suggestion_not_found: '이미 지난 추천이에요.',
  invalid_json: 'JSON 파일이 아니에요.',
  unsupported_format: '지원하지 않는 파일이에요. Takeout 추출 파일, YouTube API 응답(구독·좋아요·재생목록) 또는 직접 만든 목록을 선택해 주세요.',
  unsupported_kind: '지원하지 않는 YouTube API 응답이에요. 구독(subscriptions), 좋아요(videos myRating=like), 재생목록 항목(playlistItems)만 읽을 수 있어요.',
  no_records: '파일에 읽을 수 있는 기록이 없어요.',
  too_many_records: '기록이 너무 많아요(최대 30,000개).',
  invalid_user_list: '직접 만든 목록 형식이 올바르지 않아요.',
  profile_not_found: '프로필을 찾을 수 없어요. 새로고침해 주세요.',
  too_many_profiles: '프로필은 최대 10개까지 만들 수 있어요.',
  interest_not_found: '관심사를 찾을 수 없어요. 새로고침해 주세요.',
  invalid_extract: 'TopicFlow 추출 파일 형식이 아니에요. takeout_extract.py로 만든 JSON을 선택해 주세요.',
  no_planned_search: '실행할 검색이 없어요.',
  unknown_scenario: '시나리오를 찾을 수 없어요.',
  unknown_run: '재생 기록이 만료되었어요. 다시 시작해 주세요.',
  step_in_progress: '이전 발화를 처리하는 중이에요.',
  finished: '시나리오가 끝났어요.',
  profile_unavailable: '내 사용자 모델은 접근 토큰이 설정된 서버에서만 쓸 수 있어요.',
  unknown_demo: '시연용 페르소나를 찾을 수 없어요.',
  unknown_profile: '프로필을 찾을 수 없어요. 새로고침해 주세요.',
  profiles_disabled: '서버에서 프로필 기능이 꺼져 있어요. (TOPICFLOW_ACCESS_TOKEN 설정 필요)',
  too_many_streams: '연결된 화면이 너무 많아요.',
  oauth_not_configured: 'Google OAuth 클라이언트가 설정되어 있지 않아요 (topicflow/data/client_secret_*.json).',
  redirect_uri_not_allowed: 'OAuth Redirect URI가 클라이언트 설정과 맞지 않아요.',
  sync_in_progress: '이미 YouTube 데이터를 읽는 중이에요.',
  voice_session_not_found: '음성 연결을 찾지 못했어요. 듣기를 다시 시작해 주세요.',
  voice_not_attached: '먼저 휴대폰에서 듣기를 시작해 주세요.',
  diarization_off: '서버에서 자동 화자 구분이 꺼져 있어 목소리를 등록할 수 없어요.',
}

export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return ERROR_MESSAGES[err.detail] ?? `요청을 처리하지 못했어요. (${err.status})`
  return '알 수 없는 오류가 발생했어요.'
}
