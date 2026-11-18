// Pure view logic for the term-project screens (phone + operator). Everything here is derived from the shared session
// state the server sent; nothing is invented or animated without data.

import type { DataSourceKind, LiveStatus, SharedSession, Speaker, Suggestion, Turn, Validation, VoiceLinkState } from '../api/client'

// ---- event stream (text/event-stream read with fetch) ----

export interface SseEvent {
  event: string
  data: string
}

/** Splits a buffer into complete events; returns them and the unfinished rest. Comments (": keepalive") are skipped. */
export function parseSse(buffer: string): { events: SseEvent[]; rest: string } {
  const events: SseEvent[] = []
  const parts = buffer.replace(/\r\n/g, '\n').split('\n\n')
  const rest = parts.pop() ?? ''
  for (const block of parts) {
    let event = 'message'
    const data: string[] = []
    for (const line of block.split('\n')) {
      if (line.startsWith(':')) continue
      if (line.startsWith('event:')) event = line.slice(6).trim()
      else if (line.startsWith('data:')) data.push(line.slice(5).replace(/^ /, ''))
    }
    if (data.length) events.push({ event, data: data.join('\n') })
    else if (event !== 'message') events.push({ event, data: '' })
  }
  return { events, rest }
}

export function reconnectDelay(attempt: number): number {
  return Math.min(10_000, 1000 * 2 ** Math.max(0, attempt))
}

/** Newer state wins: a POST response and a stream event can arrive in either order. */
export function newer(current: SharedSession | null, next: SharedSession): boolean {
  return current === null || current.session_id !== next.session_id || next.version >= current.version
}

// ---- labels ----

export const SOURCE_LABEL: Record<DataSourceKind, string> = {
  live: 'LIVE',
  imported: 'IMPORTED',
  cached: 'CACHED',
  demo: 'DEMO',
  none: '데이터 없음',
}

/** Data source in words for screens people read (SOURCE_LABEL stays for the operator's compact chips). */
export const SOURCE_TEXT: Record<DataSourceKind, string> = {
  live: 'YouTube 기록 (계정 연결)',
  imported: 'YouTube 기록 (Takeout)',
  cached: 'YouTube 기록 (예전 계정 연결)',
  demo: 'DEMO 합성 데이터',
  none: '관심사 데이터 없음',
}

/** Evidence strength of an interest as dots (rank values 0.8 / 0.6 / 0.3 of the profiler; never shown as a %). */
export function confidenceDots(confidence: number): string {
  return confidence >= 0.65 ? '●●●' : confidence >= 0.35 ? '●●○' : '●○○'
}

export const CATEGORY_LABEL: Record<string, string> = {
  hobbies_activities: '취미·활동',
  entertainment_media: '엔터·미디어',
  learning: '학습',
  cultural: '문화',
  lifestyle: '라이프스타일',
}

export const LIVE_STATUS_LABEL: Record<LiveStatus, string> = {
  created: '준비 전',
  ready: '대화 준비 완료',
  recording: '듣는 중',
  paused: '일시정지',
  ended: '종료됨',
  archived: '보관됨',
}

export const VALIDATION_LABEL: Record<Validation, string> = { confirmed: '맞아요', rejected: '아니에요', unsure: '잘 모르겠어요' }

// ---- routes ----
// phone:    #phone (대화) · #phone/history (this phone's session only) · #join=<token> (QR link, replaced at once)
// operator: #operator (진행) · #operator/explain/<suggestion> · #operator/history[/<session>] · #operator/profile · #operator/devices
// No route carries "the current session": that is the server's active session, so a reload can never lose it.

export const PHONE_TABS = ['live', 'history'] as const // no profile / operator screens on a phone (QR join)
export const OPERATOR_TABS = ['live', 'explain', 'history', 'profile', 'devices'] as const
export type PhoneTab = (typeof PHONE_TABS)[number]
export type OperatorTab = (typeof OPERATOR_TABS)[number]

export interface TermRoute {
  view: 'phone' | 'operator'
  tab: string
  id: string | null // a history session or the suggestion to explain
  session?: string | null // explain: the session the suggestion belongs to (?s=…; default: the active session)
}

const ID = /^[A-Za-z0-9_-]{8,64}$/

export function parseTermHash(hash: string): TermRoute {
  const [path, query = ''] = hash.replace(/^#/, '').split('?')
  const [view, tab, id] = path.split('/')
  const session = new URLSearchParams(query).get('s')
  if (view === 'profile') return { view: 'operator', tab: 'profile', id: null } // older link
  if (view === 'phone') {
    return { view, tab: (PHONE_TABS as readonly string[]).includes(tab) ? tab : 'live', id: id && ID.test(id) ? id : null }
  }
  return {
    view: 'operator', tab: (OPERATOR_TABS as readonly string[]).includes(tab) ? tab : 'live', id: id && ID.test(id) ? id : null,
    session: session && ID.test(session) ? session : null,
  }
}

export function termHash(r: TermRoute): string {
  const base = `#${r.view}${r.tab !== 'live' ? `/${r.tab}` : ''}${r.tab !== 'live' && r.id ? `/${r.id}` : ''}`
  return r.session ? `${base}?s=${r.session}` : base
}

// ---- cards ----

export interface CardView {
  id: string | null
  topic: string
  owner: Speaker | null // whose interest (null = conversation only)
  ownerLabel: string
  sourceKind: DataSourceKind | null
  explanation: string
  turns: { n: number; speaker: Speaker; text: string }[]
  partner: string | null // "B에게도 '여행'" when both people connect
  redacted: boolean
  unverified: string[]
}

export function cardView(s: Suggestion): CardView {
  const p = s.provenance
  const it = p?.verified.interest ?? null
  const owner = (it?.participant ?? null) as Speaker | null
  const ownerLabel = !it ? '대화에서' : it.redacted ? `${owner}의 관심사 (비공개)` : `${owner}의 관심사`
  const other = owner === 'A' ? 'B' : 'A'
  const partner = it?.partner_link
    ? it.partner_link.kind === 'same'
      ? `${other}도 '${it.partner_link.partner_interest}'에 관심이 있어요`
      : `${other}의 '${it.partner_link.partner_interest}'와 연결돼요 (${it.partner_link.bridge ?? ''})`
    : null
  return {
    id: s.id,
    topic: s.topic,
    owner,
    ownerLabel,
    sourceKind: it?.data_source ?? null,
    explanation: s.explanation ?? '지금 대화에서 이어지는 주제예요.',
    turns: p?.verified.conversation ?? [],
    partner,
    redacted: !!it?.redacted,
    unverified: p?.unverified_claims ?? [],
  }
}

/** Cards in a stable order: cards still recommended keep their place, new ones go to the end (max 3), so a new round
 *  never moves the card someone is reading. Returns the ids to show and which of them are new. */
export function stableCards(previous: string[], next: Suggestion[], max = 3): { ids: string[]; fresh: Set<string> } {
  const nextIds = next.map((s) => s.id ?? s.topic)
  const kept = previous.filter((id) => nextIds.includes(id))
  const added = nextIds.filter((id) => !kept.includes(id))
  const ids = [...kept, ...added].slice(0, max)
  return { ids, fresh: new Set(added.filter((id) => ids.includes(id))) }
}

// ---- demo progress (from real state) ----

export interface DemoStep {
  key: string
  label: string
  done: boolean
  detail: string
}

export function demoSteps(s: SharedSession | null): DemoStep[] {
  const parts = s?.participants
  const bound = parts ? (['A', 'B'] as Speaker[]).filter((k) => parts[k].kind !== 'none') : []
  const kinds = parts ? (['A', 'B'] as Speaker[]).map((k) => `${k}: ${SOURCE_LABEL[parts[k].kind]}`).join(' · ') : '—'
  const links = (s?.pair ?? []).filter((c) => c.kind !== 'category')
  const personal = (s?.suggestions ?? []).filter((x) => x.provenance?.verified.interest)
  const topic = s?.context?.current_topic ?? s?.current_topic ?? null
  return [
    { key: 'profiles', label: '관심사 프로필 준비', done: bound.length > 0, detail: bound.length ? `${bound.join(', ')} 연결됨` : '연결된 프로필 없음' },
    { key: 'sources', label: '데이터 출처 표시', done: !!parts, detail: kinds },
    { key: 'transcript', label: '대화 전사', done: (s?.turns.length ?? 0) > 0, detail: `${s?.turns.length ?? 0}개 발화` },
    { key: 'topic', label: '현재 주제', done: !!topic, detail: topic ?? '아직 없음' },
    { key: 'connections', label: '공통·연결 관심사', done: links.length > 0, detail: links.length ? links.slice(0, 2).map((c) => `${c.a_name ?? '?'}↔${c.b_name ?? '?'}`).join(', ') : '없음' },
    { key: 'suggestions', label: '개인화 추천', done: personal.length > 0, detail: `${s?.suggestions.length ?? 0}개 중 관심사 기반 ${personal.length}개` },
    { key: 'evidence', label: '추천 근거', done: (s?.suggestions ?? []).some((x) => (x.provenance?.verified.conversation.length ?? 0) > 0), detail: '카드를 눌러 확인' },
  ]
}

// ---- Live Topic Radar (timeline of topic spans over turns) ----

export interface TopicBand {
  topic: string
  from: number
  to: number
  current: boolean
}

export function topicBands(s: SharedSession | null): TopicBand[] {
  const hist = s?.context?.topic_history ?? []
  return hist.map((h, i) => ({ topic: h.topic, from: h.from_turn, to: h.to_turn, current: i === hist.length - 1 }))
}

/** Turns where an interest link matched (from the verified provenance of the shown cards), by owner. */
export function linkMarks(s: SharedSession | null): { turn: number; owner: Speaker; name: string }[] {
  const out: { turn: number; owner: Speaker; name: string }[] = []
  for (const x of s?.suggestions ?? []) {
    const it = x.provenance?.verified.interest
    if (!it?.participant) continue
    for (const t of it.connection.matched_turns) out.push({ turn: t, owner: it.participant, name: it.name ?? '비공개' })
  }
  return out
}

// ---- automatic speaker attribution ----


const U_REASON: Record<string, string> = {
  not_enrolled: '목소리 미등록',
  multiple_speakers: '동시 발화',
  unconfirmed_speaker: '화자 확인 중',
  extra_speaker: '세 번째 목소리',
  no_diarization: '화자 구분 꺼짐',
  unknown: '확인 불가',
}

/** How a turn's speaker is shown: a participant, or an honest "unknown" with the voice number and reason. */
export function speakerLabel(t: Turn): { text: string; tone: 'A' | 'B' | 'U'; detail: string } {
  const conf = t.speaker_confidence != null ? ` · ${Math.round(t.speaker_confidence * 100)}%` : ''
  const status = t.speaker_status === 'provisional' ? ' · 잠정' : ''
  if (t.speaker === 'A' || t.speaker === 'B') {
    return { text: t.speaker, tone: t.speaker, detail: t.source === 'asr' ? `자동${status}${conf}${t.revisions ? ' · 수정됨' : ''}` : '입력' }
  }
  const voice = t.voice ? `화자 ${t.voice}` : '?'
  return { text: voice, tone: 'U', detail: `${U_REASON[t.speaker_reason ?? 'unknown'] ?? t.speaker_reason}${conf}` }
}

export function enrollmentDone(v: VoiceLinkState | null | undefined): Speaker[] {
  return Object.values(v?.enrollment.mapping ?? {}) as Speaker[]
}

// ---- what the phone should tell the person now (one line, from real state) ----

export function phoneGuide(o: {
  live: LiveStatus | null; mic: 'off' | 'starting' | 'on'; connection: string; voiceAvailable: boolean; enrolled: number
  diarization: boolean | null; generating: boolean; bound: number
}): string {
  if (o.connection === 'reconnecting' || o.connection === 'connecting') return '서버에 다시 연결하는 중이에요. 대화 기록은 그대로 있어요.'
  if (o.live === 'ended' || o.live === 'archived') return '끝난 세션이에요. 기록으로만 볼 수 있어요.'
  if (!o.voiceAvailable) return '서버에서 음성 인식을 쓸 수 없어요. 대시보드를 확인해 주세요.'
  if (o.mic === 'starting') return '마이크를 켜는 중이에요…'
  if (o.mic === 'off') {
    if (o.live === 'paused') return '대화가 일시정지되었어요. "대화 이어가기"를 누르면 다시 들어요.'
    return o.bound === 0 ? '참가자 관심사가 아직 연결되지 않았어요. 대화만으로도 추천해요.' : '준비됐어요. "대화 시작"을 누르세요.'
  }
  if (o.diarization === false) return '자동 화자 구분을 쓸 수 없어 발화가 "확인 불가"로 표시돼요.'
  if (o.enrolled < 2) return '처음 한 번, A와 B가 각자 목소리를 등록해 주세요.'
  if (o.generating) return '대화를 바탕으로 주제를 고르는 중이에요…'
  return '듣는 중이에요. 편하게 대화하세요.'
}

// ---- OAuth redirect result (#…?oauth=connected) ----

export function oauthResultMessage(hash: string): string | null {
  const m = /[?&]oauth=([a-z_]+)/.exec(hash)
  if (!m) return null
  return { connected: 'YouTube 계정을 연결했어요. 데이터를 읽고 관심사를 분석하는 중이에요(몇 분).', denied: '연결을 취소했어요.',
    invalid_state: '연결 요청이 만료되었어요. 다시 시도해 주세요.', scope_not_granted: 'YouTube 읽기 권한에 동의해야 연결돼요.',
    token_exchange_failed: 'Google에서 인증 코드를 확인하지 못했어요. 다시 시도해 주세요.' }[m[1]] ?? `연결 실패 (${m[1]})`
}

// ---- QR join and roles ----

const JOIN_HASH = /^#join=([A-Za-z0-9_-]{20,128})$/

/** The join token of a QR link (`#join=<token>`; the fragment never reaches the server or a Referer), or null. */
export function parseJoinHash(hash: string): string | null {
  return JOIN_HASH.exec(hash)?.[1] ?? null
}

/** The address in the QR code: the configured MOBILE_BASE_URL, or this dashboard's own origin. */
export function joinUrl(j: { join_path: string; base_url: string | null }, origin: string): string {
  return `${(j.base_url ?? origin).replace(/\/$/, '')}${j.join_path}`
}

/** Browsers allow the microphone only in a secure context: https, or http on localhost / loopback. */
export function micAllowedAt(url: string): boolean {
  try {
    const u = new URL(url)
    return u.protocol === 'https:' || (u.protocol === 'http:' && ['localhost', '127.0.0.1', '[::1]'].includes(u.hostname))
  } catch {
    return false
  }
}

export type AppRole = 'operator' | 'mobile' | 'none'

/** The laptop has the access token (operator); a phone has only its QR device token (mobile, phone screens only). */
export function appRole(accessToken: string | null, deviceToken: string | null): AppRole {
  if (accessToken) return 'operator'
  if (deviceToken) return 'mobile'
  return 'none'
}

/** "4:05" for the QR countdown. */
export function countdown(msLeft: number): string {
  const s = Math.max(0, Math.ceil(msLeft / 1000))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

/** A device label from the browser (shown on the dashboard), never personal data. */
export function deviceLabel(userAgent: string): string {
  if (/iPhone/.test(userAgent)) return 'iPhone'
  if (/iPad/.test(userAgent)) return 'iPad'
  if (/Android/.test(userAgent)) return 'Android 휴대폰'
  return '휴대폰'
}
