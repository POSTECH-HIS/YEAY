// Typed client for the TopicFlow backend. Mirrors backend/app/chat/schemas.py.

import { authHeaders, reportUnauthorized } from './auth'
import type { GoogleRevocation } from './revocation'
import { bi, serverText } from '../i18n.ts'

export { accessToken, deviceToken, login, logout, needsTokenGate, onUnauthorized, stored } from './auth'

export type Speaker = 'A' | 'B'
export type TurnSource = 'text' | 'asr' // 'asr': voice turns from the phone (chat/voice_bridge.py)
export type SuggestionType = 'deepening' | 'bridging' | 'transition'
export type SuggestionBasis = 'conversation' | 'interest'

export type TurnSpeaker = Speaker | 'U' // U = automatic attribution could not say who spoke

export interface Turn {
  speaker: TurnSpeaker
  text: string
  timestamp: string
  source: TurnSource
  // automatic speaker attribution (voice turns of a shared session, backend chat/voice_bridge.py)
  utterance_id?: string | null // stable segment id "<voice session>:<utterance>"
  start_ms?: number | null
  end_ms?: number | null
  voice?: string | null // "1" | "2": first / second voice the diarizer registered in this voice session
  speaker_status?: 'confirmed' | 'provisional' | 'unknown' | null
  speaker_confidence?: number | null
  speaker_reason?: string | null
  revisions?: number
}

// personalization off / on (the operator's toggle); backend chat/schemas.py
export type Condition = 'context_only' | 'context_youtube'

export interface Suggestion {
  topic: string
  type: SuggestionType
  reason: string | null
  basis: SuggestionBasis
  interest: string | null // debug only
  id: string | null
  source: 'context' | 'youtube' | 'fallback' // fallback: a lull got no card (backend topics/fallback.py, no model call)
  explanation: string | null // deterministic, built from stored data (no video titles)
  connection_type: string | null // debug only
  related_interest_ids: string[]
  context_turns: number[] // debug only
  engagement: string | null // debug only
  score: number | null // debug only
  factors: Record<string, number> | null // debug only
  provenance?: Provenance | null // shared sessions: model claims vs verified facts (backend topics/provenance.py)
  // why it was suggested (backend topics/rationale.py): written after the card is shown, rendered for this screen
  rationale?: Rationale | null
  condition?: Condition | null // two-person study: the condition the card was made under
  feedback?: CardFeedback | null // the people's answer on the phone
}
export type CardFeedback = 'talked' | 'skip'
/** Which model answers suggestions and reasons (backend app/llm_router.py). */
export interface LlmChoice { id: string; label: string; model: string; external: boolean; price_in: number; price_out: number; available: boolean }
export interface LlmStatus {
  routed: boolean
  choice: string
  profile_choice?: string // the interest-profile analysis (separate from suggestions)
  choices: LlmChoice[]
  claude_configured: boolean
  budget_usd?: number
  spent_today_usd?: number
  calls_today?: number
  over_budget?: boolean
  last?: { model: string; usd: number; fallback: string | null } | null
}
export type PairState = 'shared' | 'none' | 'one_profile' | 'no_profiles'
/** Operator: counts for the with / without interests comparison (backend chat/study.py). */
export interface StudySummary {
  session_id: string
  status: string
  turns: number
  condition_now: Condition
  pair_state: PairState | null
  by_condition: Record<string, { cards: number; interest_cards: number; talked: number; skip: number; unanswered: number;
    talked_interest: number; talked_conversation: number; talked_rate: number | null }>
  feedback_events: number
}
export interface Rationale {
  status: 'pending' | 'ready' | 'failed'
  conversation?: string
  interests?: string
  why_now?: string
}

// ---- shared (multi-device) session, backend chat/pair_routes.py ----
export type DataSourceKind = 'live' | 'imported' | 'cached' | 'none'
// phone: the shared phone in front of both people (private real interests are not named); operator: the dashboard
export type Viewer = 'phone' | 'operator'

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
  partner_link: { kind: 'same' | 'bridge' | 'related'; bridge: string | null; partner_interest: string | null } | null // null on the phone when the partner's interest is private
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
  validation: Validation | null
}

export interface PairConnection {
  a: string | null
  b: string | null
  a_name: string | null
  b_name: string | null
  kind: 'same' | 'bridge' | 'related' | 'category' // related: close in meaning (local embedding model)
  bridge: string | null
  strength: number
  similarity?: number // related only: cosine similarity of the two interests
}

export interface VoiceLinkState {
  attached: boolean
  voice_session?: string
  diarization?: boolean
  enrollment: { mapping: Record<string, Speaker>; enrolling: Speaker | null; status: 'idle' | 'listening' | 'done' | 'failed'; message: string | null; heard: Record<string, number> }
  voices?: string[] // voices heard in the conversation ("1", "2"): the dashboard can name them later
}

export type Validation = 'confirmed' | 'rejected' | 'unsure'
export type LiveStatus = 'created' | 'ready' | 'recording' | 'paused' | 'ended' | 'archived'

export interface SharedSession extends Session {
  voice: VoiceLinkState | null
  participants: Record<Speaker, ParticipantInfo> | null
  pair: PairConnection[] | null
  status: 'active' | 'ended' | 'archived'
  live_status: LiveStatus
  ended_at: string | null
  active: boolean // the session every device shows
  generating: boolean // a recommendation round is running
  display: CardDisplay // how the phone shows suggestions, chosen with the session
  progress: RoundProgress | null // the latest round's stages and timings (demo screen)
  mobile?: DeviceInfo[] | null // operator view: phones connected to this session (QR join)
  version: number
}

export type ProfilePair = { A: string | null; B: string | null }
/** What the "새 세션" step sends: the two profiles and the suggestion model for this session (left out: the one used last). */
export type NewSessionSetup = ProfilePair & { llm?: string; display?: CardDisplay }
/** How the phone shows suggestions (midterm feedback 2026-12-14): full cards, topic words only, or only a notice when a
 *  common interest turns up or the talk stalls. */
export type CardDisplay = 'cards' | 'keywords' | 'notify'
/** The latest round (backend ConversationService): held by the trigger policy, generating, writing reasons, done. */
export interface RoundProgress {
  stage: 'held' | 'generating' | 'explaining' | 'done'
  turn_count: number
  reason?: string // held: why (trigger policy)
  trigger?: string // why the round ran
  started_at?: string
  turn_at?: string | null // when the turn that started it was committed
  turn_source?: string | null
  shown_at?: string // cards on screen
  generation_ms?: number | null
  explain_ms?: number
  status?: 'ok' | 'skipped' | 'error' | 'dropped' // dropped: the talk moved on while the model ran; not shown
  error_type?: string | null
  cards?: number
  fallback?: boolean
  at?: string
}

export interface SharedOptions {
  last_pair?: ProfilePair // the profiles bound most recently: the next "새 세션" starts with them
  last_display?: CardDisplay // the card display style chosen last
  kinds: Record<DataSourceKind, { available: boolean; note: string }>
  imported_disabled_reason: string | null
  profiles: { id: string; name: string; kind: 'live' | 'cached' | 'imported'; has_model: boolean; interest_count: number; validated_count: number; revision: number | null; engine?: string | null; legacy?: boolean; building?: boolean }[]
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
  personalization: Personalization | null
  pair_state?: PairState | null // what A's and B's profiles have in common
  used_interests: string[] | null
  generated_at?: string | null // when the round finished (shared sessions)
  condition: Condition
  trigger: string | null
  held: boolean
  model_versions?: Record<string, { kind: DataSourceKind; ref: string | null; label: string | null; revision: number | null }> | null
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

export interface Session {
  session_id: string
  created_at: string
  updated_at: string
  turns: Turn[]
  current_topic: string | null
  suggestions: Suggestion[]
  recommendation: RecommendationInfo | null
  condition: Condition
  context: ConversationContext | null
  traces: RoundTrace[] | null // debug only
  flow?: Flow | null // presentation policy (backend topics/flow.py)
}

export type FlowState = 'warming_up' | 'needs_help' | 'flowing' | 'steady'
export interface Flow {
  state: FlowState
  reason: string
}

export type Category = 'hobbies_activities' | 'entertainment_media' | 'learning' | 'cultural' | 'lifestyle'
export type Engagement = 'content_consumption' | 'learning_exploration' | 'activity_interest' | 'confirmed_participation' | 'unknown'
export type SourceType = 'subscription' | 'liked_video' | 'playlist_item' | 'watch_history' | 'music_history' | 'search_history' | 'user_provided'
export type ConfidenceLabel = 'low' | 'medium' | 'high'
export type EvidenceKind = 'channel' | 'video' | 'artist' | 'liked' | 'saved' | 'subscription'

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
  validation: Validation | null
  validated_at: string | null
  status: 'active' | 'disabled'
  visibility: 'private' | 'shareable'
  origin: 'inferred' | 'manual'
  user_edited_fields: string[]
  inferred_at: string
  updated_at: string
  // interest profiler (engine "profiler-v1"); null / empty on older models and manual interests
  confidence_label?: ConfidenceLabel | null
  support_days?: number | null
  sub_category?: string | null
  culture?: string | null
  includes?: string[]
  aliases?: string[]
  source?: string | null
  description?: string | null
  rationale?: string | null
  quality?: Record<string, unknown>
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
  kind?: EvidenceKind | null
  url?: string | null
  detail?: string | null
  active_days?: number | null
  plays?: number | null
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
  revision: number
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
    engine?: string | null
    period?: string[]
    input_items?: Record<string, number>
    watch_events?: number
    account_records?: number
    llm_calls?: number
    llm_calls_by_stage?: Record<string, number>
    llm_seconds_by_stage?: Record<string, number>
    llm_retries?: number
    split_calls?: number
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
  job: BuildJob
  model: UserModel | null
  legacy_model: boolean
  inputs: { takeout: TakeoutSummary | null; account_records: number }
  engine: { name: string; model: string | null; external?: boolean; period: string[] | null }
  live_conversation?: boolean
  min_confidence: number
  takeout?: TakeoutSummary
}

export type JobStatus = 'idle' | 'running' | 'cancelling' | 'cancelled' | 'done' | 'error' | 'interrupted'
export interface JobStage {
  key: 'prepare' | 'candidates' | 'describe' | 'music' | 'identity' | 'culture' | 'save' | 'explain'
  label: string
  state: 'pending' | 'active' | 'done' | 'skipped' | 'stopped'
  done: number | null
  total: number | null
}
/** A profile analysis as the server records it (usermodel/jobs.py): real stages and activity, no invented percentage. */
export interface BuildJob {
  status: JobStatus
  job_id?: string | null
  slot: string | null
  stage: string | null
  progress: number
  stages?: JobStage[]
  waiting?: 'live_conversation' | 'model_busy' | null
  started_at?: string | null
  updated_at?: string | null
  finished_at?: string | null
  model_calls?: number
  model_tokens?: number
  error: string | null
  error_code?: string | null
}
export interface JobState {
  active_id: string | null
  job: BuildJob
  building_slot: string | null
  live_conversation: boolean
  placement: { model: string; gpu_share: number | null; size_mb: number; vram_mb: number } | null
}

/** Counts only: what the server read from an uploaded Takeout file (the file itself is not kept). */
export interface TakeoutSummary {
  parsed: number
  skipped: number
  failed: number
  earliest: string | null
  latest: string | null
  period: string[]
  kept: number
  kept_by_product: Record<string, number>
  excluded: Record<string, number>
  coverage_warnings: string[]
  uploaded_at: string
  stored_events?: number
}

export interface ModelVersion {
  revision: number
  at: string
  action: string
  engine: string | null
  model: string | null
  interest_count: number
  validated_count: number
}

export interface InterestPatch {
  canonical_name?: string
  categories?: Category[]
  related_topics?: string[]
  user_confirmed?: boolean
  participation_confirmed?: boolean
  status?: 'active' | 'disabled'
  visibility?: 'private' | 'shareable'
  validation?: Validation | 'clear'
}

export interface InterestCreate {
  canonical_name: string
  categories: Category[]
  related_topics?: string[]
  participation_confirmed?: boolean
}

export interface SessionSummary {
  id: string
  status: 'active' | 'ended' | 'archived'
  created_at: string
  updated_at: string
  ended_at: string | null
  condition: Condition
  participants: Record<Speaker, { kind: DataSourceKind; ref: string | null; label: string | null }>
  turn_count: number
  recommendation_count: number
  current_topic: string | null
  active: boolean
}

export interface SessionRecord {
  session_id: string
  status: 'active' | 'ended' | 'archived'
  turns: Turn[]
  recommendations: { id: string; created_at: string; based_on_turn_count: number; status: 'shown' | 'replaced'; model_versions: RecommendationInfo['model_versions']; suggestion: Suggestion }[]
  events: { at: string; kind: string; detail: string | null }[]
}

export interface DeviceInfo {
  id: string
  label: string
  role: 'mobile' | 'operator'
  session_id: string | null // the one session this phone joined
  created_at: string
  last_seen: string | null
  revoked_at: string | null
  expires_at: number | null // epoch seconds
  state: 'active' | 'revoked' | 'expired' | 'no_session'
  online: boolean // an event stream from this phone is open now
}

/** A QR join token for one session (operator). The phone opens `${base_url ?? dashboard origin}${join_path}`. */
export interface JoinTokenOut {
  session_id: string
  join_token: string
  code: string // 6-digit fallback for typing
  expires_at: number // epoch seconds
  expires_in_s: number
  join_path: string
  base_url: string | null
}

export interface JoinOut {
  device_id: string
  device_token: string
  label: string
  session_id: string
  role: 'mobile'
  expires_at: number
}

export interface MobileMe {
  role: 'operator' | 'mobile'
  device_id: string | null
  label: string | null
  session_id: string | null
  session_status: 'active' | 'ended' | 'archived' | 'gone' | null
  expires_at: number | null
}

export interface Health {
  status: 'ok'
  llm: 'ok' | 'unreachable' | 'model_missing' | 'not_configured'
  model: string
  debug: boolean
  voice: boolean // Live Voice (local STT) available
  auth_required: boolean
  login_enabled?: boolean // the operator logs in with an ID + password instead of typing the access token
  profile_enabled: boolean
  limits: { max_turn_chars: number; max_turns_per_session: number }
}

export class ApiError extends Error {
  readonly status: number
  readonly detail: string
  readonly serverMessage: string | null  // a message the server wrote for the person (e.g. Takeout upload errors)

  constructor(status: number, detail: string, serverMessage: string | null = null) {
    super(detail)
    this.status = status
    this.detail = detail
    this.serverMessage = serverMessage
  }
}

const BASE = '/api'
const TIMEOUT_MS = 120_000
const UPLOAD_TIMEOUT_MS = 600_000 // a large Takeout file over the SSH tunnel
async function request<T>(method: string, path: string, body?: unknown, file?: Blob): Promise<T> {
  let res: Response
  const headers = authHeaders(body !== undefined)
  if (file) headers['Content-Type'] = 'application/octet-stream'
  try {
    res = await fetch(BASE + path, {
      method,
      headers,
      body: file ?? (body === undefined ? undefined : JSON.stringify(body)),
      signal: AbortSignal.timeout(file ? UPLOAD_TIMEOUT_MS : TIMEOUT_MS),
    })
  } catch {
    throw new ApiError(0, 'network_error')
  }
  if (!res.ok) {
    let detail = 'http_error'
    let message: string | null = null
    try {
      const err = await res.json()
      detail = err.detail ?? detail
      message = typeof err.message === 'string' ? err.message : null
    } catch {
      /* non-JSON error body */
    }
    if (res.status === 401 || (res.status === 403 && detail === 'forbidden')) reportUnauthorized()
    throw new ApiError(res.status, String(detail), message)
  }
  return (res.status === 204 ? undefined : await res.json()) as T
}

export const api = {
  health: () => request<Health>('GET', '/health'),
  // Shared session (phone + operator screen)
  sharedOptions: () => request<SharedOptions>('GET', '/shared/options'),
  sharedActive: () => request<{ session_id: string | null }>('GET', '/shared/active'),
  sharedList: (includeArchived = false) => request<{ active_session_id: string | null; sessions: SessionSummary[] }>('GET', `/shared?include_archived=${includeArchived}`),
  sharedCreate: (setup?: NewSessionSetup) => request<SharedSession>('POST', '/shared', setup),
  sharedResume: (id: string) => request<SharedSession>('POST', `/shared/${encodeURIComponent(id)}/resume`),
  sharedEnd: (id: string) => request<SharedSession>('POST', `/shared/${encodeURIComponent(id)}/end`),
  sharedArchive: (id: string) => request<SharedSession>('POST', `/shared/${encodeURIComponent(id)}/archive`),
  sharedErase: (id: string) => request<void>('DELETE', `/shared/${encodeURIComponent(id)}?confirm=erase`),
  sharedRecord: (id: string, viewer: Viewer) => request<SessionRecord>('GET', `/shared/${encodeURIComponent(id)}/history?viewer=${viewer}`),
  joinToken: (id: string) => request<JoinTokenOut>('POST', `/shared/${encodeURIComponent(id)}/join-token`),
  cancelJoinToken: (id: string) => request<void>('DELETE', `/shared/${encodeURIComponent(id)}/join-token`),
  mobileJoin: (by: { token: string } | { code: string }, label: string) => request<JoinOut>('POST', '/mobile/join', { ...by, label }),
  mobileMe: () => request<MobileMe>('GET', '/mobile/me'),
  mobileLeave: () => request<void>('POST', '/mobile/leave'),
  devices: () => request<{ devices: DeviceInfo[] }>('GET', '/devices'),
  deviceRevoke: (id: string) => request<void>('DELETE', `/devices/${encodeURIComponent(id)}`),
  sharedBind: (id: string, speaker: Speaker, kind: 'none' | 'imported', ref: string | null, viewer: Viewer = 'operator') =>
    request<SharedSession>('PUT', `/shared/${encodeURIComponent(id)}/participants/${speaker}?viewer=${viewer}`, { kind, ref }),
  sharedAttachVoice: (id: string, voiceSessionId: string, viewer: Viewer) =>
    request<SharedSession>('POST', `/shared/${encodeURIComponent(id)}/voice?viewer=${viewer}`, { voice_session_id: voiceSessionId }),
  sharedEnroll: (id: string, participant: Speaker, viewer: Viewer) =>
    request<SharedSession>('POST', `/shared/${encodeURIComponent(id)}/enroll?viewer=${viewer}`, { participant }),
  sharedAssignVoice: (id: string, voice: string, participant: Speaker, viewer: Viewer) =>
    request<SharedSession>('POST', `/shared/${encodeURIComponent(id)}/voices/${encodeURIComponent(voice)}?viewer=${viewer}`, { participant }),
  sharedResetEnroll: (id: string, viewer: Viewer) => request<SharedSession>('DELETE', `/shared/${encodeURIComponent(id)}/enroll?viewer=${viewer}`),
  sharedPersonalization: (id: string, on: boolean, viewer: Viewer) => request<SharedSession>('POST', `/shared/${encodeURIComponent(id)}/personalization?viewer=${viewer}`, { on }),
  sharedTurn: (id: string, speaker: Speaker, text: string, source: TurnSource, viewer: Viewer) =>
    request<SharedSession>('POST', `/shared/${encodeURIComponent(id)}/turns?viewer=${viewer}`, { speaker, text, source }),
  sharedRefresh: (id: string, viewer: Viewer) => request<SharedSession>('POST', `/shared/${encodeURIComponent(id)}/refresh?viewer=${viewer}`),
  sharedFeedback: (id: string, suggestionId: string, value: CardFeedback | null, viewer: Viewer) =>
    request<SharedSession>('POST', `/shared/${encodeURIComponent(id)}/suggestions/${encodeURIComponent(suggestionId)}/feedback?viewer=${viewer}`, { value }),
  sharedStudy: (id: string) => request<StudySummary>('GET', `/shared/${encodeURIComponent(id)}/study`),
  llmStatus: () => request<LlmStatus>('GET', '/llm'),
  setProfileLlm: (profile_choice: string) => request<LlmStatus>('PUT', '/llm', { profile_choice }),

  // YouTube account connection (OAuth, youtube.readonly); secrets and tokens stay on the server
  youtubeConfig: () => request<YouTubeConfig>('GET', '/oauth/youtube/config'),
  youtubeStatus: () => request<{ slots: YouTubeSlotStatus[] }>('GET', '/oauth/youtube/status'),
  youtubeStart: (body: { slot_id?: string; name?: string; return_to: string }) =>
    request<{ auth_url: string; slot_id: string }>('POST', '/oauth/youtube/start', body),
  youtubeSync: (slotId: string) => request<YouTubeSlotStatus>('POST', `/oauth/youtube/${encodeURIComponent(slotId)}/sync`),
  /** erase: also delete what was read through the connection (interests are rebuilt from the Takeout history, if any) */
  youtubeDisconnect: (slotId: string, erase = false) =>
    request<YouTubeSlotStatus & { erased: string | null; local_token_deleted: boolean; google_revocation: GoogleRevocation }>(
      'DELETE', `/oauth/youtube/${encodeURIComponent(slotId)}${erase ? '?erase=true' : ''}`),


  // User Model of the active profile slot
  getUserModel: () => request<UserModelState>('GET', '/usermodel'),
  userModelJob: () => request<JobState>('GET', '/usermodel/job'),
  /** The Takeout .zip or watch-history .html itself, streamed; the server keeps only the parsed events of the period */
  uploadTakeout: (file: Blob) => request<UserModelState>('POST', '/usermodel/takeout', undefined, file),
  deleteTakeout: () => request<UserModelState>('DELETE', '/usermodel/takeout'),
  universe: () => request<Universe>('GET', '/usermodel/universe'),
  modelVersions: () => request<{ versions: ModelVersion[] }>('GET', '/usermodel/versions'),
  rebuildUserModel: () => request<UserModelState>('POST', '/usermodel/rebuild'),
  cancelUserModelBuild: () => request<UserModelState>('POST', '/usermodel/rebuild/cancel'),
  patchInterest: (id: string, patch: InterestPatch) => request<UserModelState>('PATCH', `/usermodel/interests/${encodeURIComponent(id)}`, patch),
  addInterest: (body: InterestCreate) => request<UserModelState>('POST', '/usermodel/interests', body),
  removeInterest: (id: string) => request<UserModelState>('DELETE', `/usermodel/interests/${encodeURIComponent(id)}`),
  interestEvidence: (id: string) => request<{ interest_id: string; evidence: Evidence[] }>('GET', `/usermodel/interests/${encodeURIComponent(id)}/evidence`),
  deleteUserData: () => request<UserModelState>('DELETE', '/usermodel'),
  // profile slots (one per person)
  createProfileSlot: (name: string) => request<unknown>('POST', '/profiles', { name }),
  activateProfileSlot: (id: string) => request<unknown>('POST', `/profiles/${encodeURIComponent(id)}/activate`),
  renameProfileSlot: (id: string, name: string) => request<unknown>('PATCH', `/profiles/${encodeURIComponent(id)}`, { name }),
  deleteProfileSlot: (id: string) => request<{ google_revocation: GoogleRevocation | null }>('DELETE', `/profiles/${encodeURIComponent(id)}`),
}

const ERROR_MESSAGES: Record<string, string> = {
  network_error: bi('서버에 연결할 수 없어요. 백엔드가 실행 중인지 확인해 주세요.', "Can't reach the server. Check that the backend is running."),
  session_not_found: bi('세션을 찾을 수 없어요 (삭제되었을 수 있어요).', 'Session not found (it may have been deleted).'),
  claude_not_configured: bi('Claude API 키가 서버에 없어요 (backend/.env의 TOPICFLOW_CLAUDE_API_KEY).', 'No Claude API key on the server (TOPICFLOW_CLAUDE_API_KEY in backend/.env).'),
  suggestion_not_shown: bi('이미 바뀐 카드예요. 지금 보이는 카드에 답해 주세요.', 'That card was replaced. Answer one that is shown now.'),
  session_ended: bi('이미 끝난 세션이라 바꿀 수 없어요. 기록으로만 볼 수 있어요.', "This session has ended and can't be changed. It can only be viewed in History."),
  invalid_code: bi('연결 코드가 맞지 않거나 만료되었어요. 대시보드에서 새 코드를 받아 주세요.', 'The connection code is wrong or expired. Get a new code from the dashboard.'),
  device_not_found: bi('기기를 찾을 수 없어요.', 'Device not found.'),
  empty_text: bi('내용을 입력해 주세요.', 'Please enter some text.'),
  text_too_long: bi('발화가 너무 길어요.', 'The utterance is too long.'),
  turn_limit_reached: bi('이 대화의 최대 발화 수에 도달했어요. 새 대화를 시작해 주세요.', 'This conversation reached its maximum number of utterances. Please start a new one.'),
  session_limit_reached: bi('열린 세션이 너무 많아요. 잠시 후 다시 시도해 주세요.', 'Too many sessions are open. Please try again shortly.'),
  request_too_large: bi('요청이 너무 커요.', 'The request is too large.'),
  invalid_request: bi('입력값이 올바르지 않아요.', 'The input is not valid.'),
  unauthorized: bi('접근 토큰이 필요하거나 올바르지 않아요.', 'An access token is required, or it is not valid.'),
  forbidden: bi('이 화면에서는 할 수 없는 작업이에요.', "This can't be done from this screen."),
  too_many_attempts: bi('잘못된 QR·코드 시도가 너무 많아요. 1분 뒤 다시 시도해 주세요.', 'Too many wrong QR / code attempts. Try again in a minute.'),
  profile_disabled: bi('서버에서 프로필 기능이 꺼져 있어요. (TOPICFLOW_ACCESS_TOKEN 설정 필요)', 'Profiles are turned off on the server (TOPICFLOW_ACCESS_TOKEN needed).'),
  usermodel_conflict: bi('사용자 모델을 만드는 중이거나 이미 같은 관심사가 있어요.', 'The user model is being built, or the same interest already exists.'),
  no_evidence: bi('다시 분석할 기록이 없어요. Takeout 시청 기록을 다시 올리거나 YouTube 계정을 연결해 주세요.', 'No records to analyse again. Upload the Takeout watch history again or connect a YouTube account.'),
  no_user_model: bi('사용자 모델이 없어요. 먼저 데이터를 가져와 주세요.', 'No user model yet. Import data first.'),
  interest_not_allowed: bi('민감한 주제는 관심사로 추가할 수 없어요.', "Sensitive topics can't be added as interests."),
  suggestion_not_found: bi('이미 지난 추천이에요.', 'That suggestion has already passed.'),
  unsupported_file: bi('Takeout zip 파일이나 시청 기록 .html 파일을 올려 주세요.', 'Please upload a Takeout zip or a watch history .html file.'),
  empty_upload: bi('빈 파일이에요.', 'The file is empty.'),
  no_records: bi('파일에 읽을 수 있는 기록이 없어요.', 'The file has no readable records.'),
  too_many_records: bi('기록이 너무 많아요(최대 30,000개).', 'Too many records (30,000 at most).'),
  live_conversation: bi('지금 대화를 녹음 중이라 분석을 시작하지 않았어요. 분석은 대화 추천과 서버를 나눠 쓰므로 대화가 끝난 뒤에 해 주세요.', 'A conversation is being recorded, so the analysis did not start. Analysis shares the server with live suggestions; please run it after the conversation.'),
  profile_not_found: bi('프로필을 찾을 수 없어요. 새로고침해 주세요.', 'Profile not found. Please refresh.'),
  too_many_profiles: bi('프로필은 최대 10개까지 만들 수 있어요.', 'You can create up to 10 profiles.'),
  interest_not_found: bi('관심사를 찾을 수 없어요. 새로고침해 주세요.', 'Interest not found. Please refresh.'),
  unknown_profile: bi('프로필을 찾을 수 없어요. 새로고침해 주세요.', 'Profile not found. Please refresh.'),
  unknown_choice: bi('그 모델은 고를 수 없어요. 새로고침해 주세요.', 'That model is not available. Please refresh.'),
  llm_not_routed: bi('이 서버에서는 추천 모델을 고를 수 없어요.', 'This server has no model choice.'),
  profiles_disabled: bi('서버에서 프로필 기능이 꺼져 있어요. (TOPICFLOW_ACCESS_TOKEN 설정 필요)', 'Profiles are turned off on the server (TOPICFLOW_ACCESS_TOKEN needed).'),
  too_many_streams: bi('연결된 화면이 너무 많아요.', 'Too many screens are connected.'),
  oauth_not_configured: bi('Google OAuth 클라이언트가 설정되어 있지 않아요 (topicflow/data/client_secret_*.json).', 'The Google OAuth client is not set up (topicflow/data/client_secret_*.json).'),
  redirect_uri_not_allowed: bi('OAuth Redirect URI가 클라이언트 설정과 맞지 않아요.', 'The OAuth redirect URI does not match the client settings.'),
  sync_in_progress: bi('이미 YouTube 데이터를 읽는 중이에요.', 'YouTube data is already being read.'),
  voice_session_not_found: bi('음성 연결을 찾지 못했어요. 듣기를 다시 시작해 주세요.', 'Voice connection not found. Please start listening again.'),
  voice_not_attached: bi('먼저 휴대폰에서 듣기를 시작해 주세요.', 'Start listening on the phone first.'),
  diarization_off: bi('서버에서 자동 화자 구분이 꺼져 있어 목소리를 등록할 수 없어요.', "Automatic speaker detection is off on the server, so voices can't be registered."),
  join_invalid: bi('QR 코드(또는 연결 코드)가 올바르지 않거나 더 이상 쓸 수 없어요. 노트북에서 새 QR을 띄워 주세요.', 'The QR code (or connection code) is invalid or can no longer be used. Show a new QR on the laptop.'),
  join_expired: bi('QR 코드가 만료되었어요. 노트북에서 "새 QR"을 누르고 다시 스캔해 주세요.', 'The QR code has expired. Press "New QR" on the laptop and scan again.'),
  join_used: bi('이미 사용한 QR 코드예요. 노트북에서 새 QR을 띄워 주세요.', 'This QR code was already used. Show a new QR on the laptop.'),
  join_session_ended: bi('이 QR의 대화 세션은 이미 끝났어요.', 'The conversation session of this QR has already ended.'),
  auth_not_configured: bi('서버에 접근 토큰(TOPICFLOW_ACCESS_TOKEN)이 없어 휴대폰 권한을 나눌 수 없어요.', "The server has no access token (TOPICFLOW_ACCESS_TOKEN), so it can't grant phone access."),
  other_session: bi('이 휴대폰은 다른 세션에 연결되어 있어요.', 'This phone is connected to another session.'),
  rejoin_required: bi('이 휴대폰은 다시 연결해야 해요. 노트북의 QR 코드를 스캔해 주세요.', 'This phone needs to reconnect. Scan the QR code on the laptop.'),
}

/** Shown for an upload over the size limit (413, or caught before sending). */
export const FILE_TOO_LARGE = bi('파일이 너무 커요. Takeout에서 YouTube의 "기록"만 골라 다시 내보내 주세요.', 'The file is too large. In Takeout, export only YouTube "history" and try again.')

export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 413) return FILE_TOO_LARGE
    if (err.serverMessage) return serverText(err.serverMessage)
    return ERROR_MESSAGES[err.detail] ?? bi(`요청을 처리하지 못했어요. (${err.status})`, `The request could not be completed. (${err.status})`)
  }
  return bi('알 수 없는 오류가 발생했어요.', 'An unknown error occurred.')
}


/** Interest Universe geometry (GET /api/usermodel/universe): world coordinates, cached per profile revision on the
 *  server. Ids and coordinates only: names, descriptions and states come from the User Model itself. */
export interface UniverseNode { interest_id: string; x: number; y: number; r: number; category: Category }
export interface UniverseRecord {
  evidence_id: string
  interest_id: string
  kind: string
  days: number // active days of the record
  plays?: number // recorded plays (one dot each, at most 160 drawn)
  x: number
  y: number
  spread?: number // radius of the record's dot cloud (world units)
  dots: [number, number][]
}
export interface Universe {
  revision: number
  algorithm: string
  from_cache: boolean
  compute_ms: number
  nodes: UniverseNode[]
  records: UniverseRecord[]
  regions: Partial<Record<Category, [number, number][][]>>
  cores?: Partial<Record<Category, [number, number][][]>> // inner density contours (texture)
  anchors: Partial<Record<Category, [number, number, number]>>
  neighbours: Record<string, string[]>
}

