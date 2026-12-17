// Pure view logic for the term-project screens (phone + operator). Everything here is derived from the shared session
// state the server sent; nothing is invented or animated without data.

import { bi, koOf, parts as biParts } from '../i18n.ts'
import type { CardFeedback, Rationale, DataSourceKind, LiveStatus, ProfilePair, RoundProgress, SharedOptions, SharedSession, Speaker, Suggestion, Turn, Validation, VoiceLinkState } from '../api/client'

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
  live: bi('계정 연결', 'Linked account'),
  imported: bi('프로필', 'Profile'),
  cached: bi('저장된 계정 기록', 'Saved account data'),
  none: bi('데이터 없음', 'No data'),
}

/** Label of a participant's data source. Stored sessions can carry kinds this screen doesn't know (the retired
 * 'demo' personas): those show as a retired source instead of crashing the page. */
export function sourceLabel(kind: string | null | undefined): string {
  if (!kind) return SOURCE_LABEL.none
  if (kind in SOURCE_LABEL) return SOURCE_LABEL[kind as DataSourceKind]
  return kind === 'demo' ? bi('예전 데모', 'Retired demo') : bi('알 수 없음', 'Unknown')
}

export const LIVE_STATUS_LABEL: Record<LiveStatus, string> = {
  created: bi('준비 전', 'Not ready'),
  ready: bi('대화 준비 완료', 'Ready to talk'),
  recording: bi('듣는 중', 'Listening'),
  paused: bi('일시정지', 'Paused'),
  ended: bi('종료됨', 'Ended'),
  archived: bi('보관됨', 'Archived'),
}

export const VALIDATION_LABEL: Record<Validation, string> = {
  confirmed: bi('맞아요', "That's me"), rejected: bi('아니에요', 'Not me'), unsure: bi('잘 모르겠어요', 'Not sure'),
}

// ---- routes ----
// phone:    #phone (대화) · #phone/history (this phone's session only) · #join=<token> (QR link, replaced at once)
// operator: #operator (진행) · #operator/history[/<session>] · #operator/profile[/<interest>] · #operator/devices
// No route carries "the current session": that is the server's active session, so a reload can never lose it.

export const PHONE_TABS = ['live', 'history'] as const // no profile / operator screens on a phone (QR join)
export const OPERATOR_TABS = ['profile', 'live', 'history', 'devices'] as const // display order; #operator opens 'live'

export interface TermRoute {
  view: 'phone' | 'operator'
  tab: string
  id: string | null // a history session, or an interest to show on the profile's map
}

const ID = /^[A-Za-z0-9_-]{8,64}$/

export function parseTermHash(hash: string): TermRoute {
  const [path] = hash.replace(/^#/, '').split('?')
  const [view, tab, id] = path.split('/')
  if (view === 'profile') return { view: 'operator', tab: 'profile', id: null } // older link
  if (view === 'phone') {
    return { view, tab: (PHONE_TABS as readonly string[]).includes(tab) ? tab : 'live', id: id && ID.test(id) ? id : null }
  }
  return {
    view: 'operator', tab: (OPERATOR_TABS as readonly string[]).includes(tab) ? tab : 'live', id: id && ID.test(id) ? id : null,
  }
}

export function termHash(r: TermRoute): string {
  return `#${r.view}${r.tab !== 'live' ? `/${r.tab}` : ''}${r.tab !== 'live' && r.id ? `/${r.id}` : ''}`
}

// ---- cards ----

export interface CardView {
  id: string | null
  topic: string
  owner: Speaker | null // whose interest (null = conversation only)
  ownerLabel: string
  sourceKind: DataSourceKind | null
  explanation: string
  brief: string // one short line under the topic: why this card is here (midterm feedback 2026-12-17)
  turns: { n: number; speaker: Speaker; text: string }[]
  partner: string | null // "B에게도 '여행'" when both people connect
  common: boolean // built on an interest both people share (shown as "공통 관심사"; the phone's notice mode alerts on it)
  fallback: boolean // a lull got no card: a broad topic picked without a model call
  redacted: boolean
  unverified: string[]
  why: Rationale | null // the detailed reason (pending until the second model call returns)
  feedback: CardFeedback | null // two-person study: "talked" / "skip", answered on the phone
}

export function cardView(s: Suggestion, tags?: Partial<Record<Speaker, string>>): CardView {
  const p = s.provenance
  const it = p?.verified.interest ?? null
  const owner = (it?.participant ?? null) as Speaker | null
  const who = owner ? tags?.[owner] ?? owner : owner // "A·YE": the reasons name people by letter
  const other = owner === 'A' ? 'B' : 'A'
  const pl = it?.partner_link ?? null
  const fallback = s.source === 'fallback'
  // the source of every card says what it was built on: the talk, one person's interest, or one both share
  const ownerLabel = !it
    ? fallback ? bi('대화가 멈췄을 때 가벼운 주제', 'Light topic for a lull') : bi('대화에서', 'From the conversation')
    : it.redacted ? bi(`${who}의 관심사 (비공개)`, `${who}'s interest (private)`)
      : fallback ? (pl ? bi('대화가 멈췄을 때 · 두 사람 공통 관심사', 'For a lull · an interest you both share') : bi(`대화가 멈췄을 때 · ${who}의 관심사`, `For a lull · ${who}'s interest`))
        : pl ? (pl.kind === 'same' ? bi('두 사람 공통 관심사', 'Interest you both share') : bi('두 사람이 이어지는 관심사', 'Interests of both that connect'))
          : bi(`${who}의 관심사`, `${who}'s interest`)
  // a link to the partner's private interest is not sent to the phone at all (partner_link null)
  const partner = !pl || pl.partner_interest === null
    ? null
    : pl.kind === 'same'
      ? bi(`${other}도 '${pl.partner_interest}'에 관심이 있어요`, `${other} is also into '${pl.partner_interest}'`)
      : pl.kind === 'related'
        ? bi(`${other}의 '${pl.partner_interest}'와 비슷한 관심사예요`, `Close to ${other}'s '${pl.partner_interest}'`)
        : bi(`${other}의 '${pl.partner_interest}'와 연결돼요 (${pl.bridge ?? ''})`,
          `Links to ${other}'s '${pl.partner_interest}' (${pl.bridge ?? ''})`)
  return {
    id: s.id,
    topic: s.topic,
    owner,
    ownerLabel,
    brief: briefReason(s, owner, other), // letters only: a long profile name would fill the line
    sourceKind: it?.data_source ?? null,
    explanation: s.explanation ?? bi('지금 대화에서 이어지는 주제예요.', 'Follows from the current conversation.'),
    turns: p?.verified.conversation ?? [],
    partner,
    common: !!pl,
    fallback,
    redacted: !!it?.redacted,
    unverified: p?.unverified_claims ?? [],
    why: s.rationale ?? null,
    feedback: s.feedback ?? null,
  }
}

const quote = (text: string, max = 16) => {
  const t = text.replace(/[\s.,!?~…。]+$/u, '').trim()
  return t.length > max ? `${t.slice(0, max).trimEnd()}…` : t
}

/** One short line saying why a card is on the screen, built from what code verified (provenance), so it shows at once:
 *  the detailed reason ("왜?") comes from a second model call later. A private interest is never named. */
export function briefReason(s: Suggestion, who: Speaker | null, other: Speaker): string {
  const it = s.provenance?.verified.interest ?? null
  const pl = it?.partner_link ?? null
  const name = it?.name ?? null
  if (s.source === 'fallback') {
    if (!it || !name) return bi('대화가 잠시 멈춰서, 누구나 이야기하기 편한 주제', 'The talk paused: an easy topic for anyone')
    return pl?.kind === 'same'
      ? bi(`대화가 잠시 멈춰서, 두 사람 모두 관심 있는 '${name}'`, `The talk paused: '${name}', which you both like`)
      : bi(`대화가 잠시 멈춰서, ${who}의 관심사 '${name}'`, `The talk paused: ${who}'s interest '${name}'`)
  }
  if (it) {
    if (it.redacted || !name) return bi(`${who}의 비공개 관심사가 지금 대화와 이어져요`, `${who}'s private interest links to the talk`)
    if (pl?.kind === 'same') return bi(`두 사람 모두 '${name}'에 관심이 있어요`, `You both like '${name}'`)
    if (pl?.partner_interest) {
      return bi(`${who}의 '${name}', ${other}의 '${pl.partner_interest}' 관심사가 이어져요`, `${who}'s '${name}' meets ${other}'s '${pl.partner_interest}'`)
    }
    if (pl) return bi(`두 사람의 관심사가 이어지는 '${name}'`, `'${name}' links both people's interests`)
    const term = it.connection.matched_terms[0]
    if (term) return bi(`방금 나온 '${term}' · ${who}의 관심사 '${name}'`, `'${term}' just came up · ${who}'s interest '${name}'`)
    if (it.connection.type === 'none') return bi(`${who}의 관심사 '${name}'에서 골랐어요`, `Picked from ${who}'s interest '${name}'`)
    return bi(`지금 대화와 이어지는 ${who}의 관심사 '${name}'`, `${who}'s interest '${name}', close to the talk`)
  }
  const turns = s.provenance?.verified.conversation ?? []
  const last = turns.length ? turns.reduce((a, b) => (b.n > a.n ? b : a)) : null
  if (!last) return bi('지금 대화에서 이어지는 주제', 'Follows from the current talk')
  const q = quote(last.text)
  return s.type === 'deepening' ? bi(`방금 나온 "${q}" 이야기를 더 깊게`, `Going deeper into "${q}"`)
    : s.type === 'transition' ? bi(`"${q}" 이야기에서 자연스럽게 넘어가기`, `A natural next step from "${q}"`)
      : bi(`방금 나온 "${q}" 이야기에서 이어져요`, `Follows from "${q}"`)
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

// ---- session progress (from real state) ----

export interface ProgressStep {
  key: string
  label: string
  done: boolean
  detail: string
}

export function progressSteps(s: SharedSession | null): ProgressStep[] {
  const parts = s?.participants
  const bound = parts ? (['A', 'B'] as Speaker[]).filter((k) => parts[k].kind !== 'none') : []
  const kinds = parts
    ? bi(
      (['A', 'B'] as Speaker[]).map((k) => `${k}: ${koOf(sourceLabel(parts[k].kind))}`).join(' · '),
      (['A', 'B'] as Speaker[]).map((k) => `${k}: ${biParts(sourceLabel(parts[k].kind)).en}`).join(' · '),
    )
    : '—'
  const links = (s?.pair ?? []).filter((c) => c.kind !== 'category')
  const personal = (s?.suggestions ?? []).filter((x) => x.provenance?.verified.interest)
  const topic = s?.context?.current_topic ?? s?.current_topic ?? null
  return [
    { key: 'profiles', label: bi('관심사 프로필 준비', 'Interest profiles'), done: bound.length > 0,
      detail: bound.length ? bi(`${bound.join(', ')} 연결됨`, `${bound.join(', ')} linked`) : bi('연결된 프로필 없음', 'No profile linked') },
    { key: 'sources', label: bi('데이터 출처 표시', 'Data sources shown'), done: !!parts, detail: kinds },
    { key: 'transcript', label: bi('대화 전사', 'Transcript'), done: (s?.turns.length ?? 0) > 0,
      detail: bi(`${s?.turns.length ?? 0}개 발화`, `${s?.turns.length ?? 0} turns`) },
    { key: 'topic', label: bi('현재 주제', 'Current topic'), done: !!topic, detail: topic ?? bi('아직 없음', 'None yet') },
    { key: 'connections', label: bi('공통·연결 관심사', 'Shared & linked interests'), done: links.length > 0,
      detail: links.length ? links.slice(0, 2).map((c) => `${c.a_name ?? '?'}↔${c.b_name ?? '?'}`).join(', ')
        : s?.recommendation?.pair_state === 'none'
          ? bi('공통 관심사 없음 · 대화에서 공통점을 찾고, 한 사람 관심사는 상대도 낄 수 있게 추천', 'None in common · common ground comes from the talk; one person’s interest is suggested so the other can join in')
          : bi('없음', 'None') },
    { key: 'suggestions', label: bi('개인화 추천', 'Personal suggestions'), done: personal.length > 0,
      detail: bi(`${s?.suggestions.length ?? 0}개 중 관심사 기반 ${personal.length}개`, `${personal.length} of ${s?.suggestions.length ?? 0} from interests`) },
    { key: 'evidence', label: bi('추천 근거', 'Evidence'), done: (s?.suggestions ?? []).some((x) => (x.provenance?.verified.conversation.length ?? 0) > 0),
      detail: bi('휴대폰 카드의 “왜?”', '“Why?” on the phone cards') },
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

export interface FlowRow {
  topic: string
  from: number
  to: number
  current: boolean
  links: { owner: Speaker; name: string; turn: number }[] // interest links matched on turns of this stretch
}

/** The conversation flow as a list a person can read: one row per stretch of one topic (a topic that comes right back
 * is one row), oldest first, the current one last, each with the interest links found on its turns. */
export function flowRows(s: SharedSession | null): FlowRow[] {
  const rows: FlowRow[] = []
  for (const b of topicBands(s)) {
    const last = rows[rows.length - 1]
    if (last && last.topic === b.topic && b.from <= last.to + 1) last.to = Math.max(last.to, b.to)
    else rows.push({ topic: b.topic, from: b.from, to: b.to, current: false, links: [] })
  }
  if (rows.length) rows[rows.length - 1].current = true
  const seen = new Set<string>()
  for (const m of linkMarks(s)) {
    const row = rows.find((r) => m.turn >= r.from && m.turn <= r.to)
    const key = `${m.owner}|${m.name}|${m.turn}`
    if (row && !seen.has(key)) { seen.add(key); row.links.push({ owner: m.owner, name: m.name, turn: m.turn }) }
  }
  return rows
}

/** The model's topic_transition in words (it was shown as the raw code, e.g. "shift"). */
export const TRANSITION_LABEL: Record<string, [string, string]> = {
  start: ['대화 시작', 'Conversation started'],
  continue: ['같은 주제 계속', 'Same topic continues'],
  shift: ['새 주제로 넘어감', 'Moved to a new topic'],
  return: ['이전 주제로 돌아옴', 'Back to an earlier topic'],
}

/** Turns where an interest link matched (from the verified provenance of the shown cards), by owner. */
export function linkMarks(s: SharedSession | null): { turn: number; owner: Speaker; name: string }[] {
  const out: { turn: number; owner: Speaker; name: string }[] = []
  for (const x of s?.suggestions ?? []) {
    const it = x.provenance?.verified.interest
    if (!it?.participant) continue
    for (const t of it.connection.matched_turns) out.push({ turn: t, owner: it.participant, name: it.name ?? bi('비공개', 'Private') })
  }
  return out
}

// ---- automatic speaker attribution ----


const U_REASON: Record<string, [string, string]> = {
  not_enrolled: ['목소리 미등록', 'Voice not enrolled'],
  multiple_speakers: ['동시 발화', 'Overlapping speech'],
  unconfirmed_speaker: ['화자 확인 중', 'Checking speaker'],
  extra_speaker: ['세 번째 목소리', 'Third voice'],
  no_diarization: ['화자 구분 꺼짐', 'Diarization off'],
  no_speaker_activity: ['목소리 감지 안 됨', 'No voice detected'],
  pending: ['화자 확인 중', 'Checking speaker'],
  unknown: ['확인 불가', 'Unknown speaker'],
}

/** How a turn's speaker is shown: a participant, or an honest "unknown" with the voice number and reason. */
/** How a participant is called on the screens: the name of their profile (the label the person chose), else the letter. */
export function personName(participants: SharedSession['participants'] | null | undefined, sp: Speaker): string {
  const p = participants?.[sp]
  return p && p.kind !== 'none' && p.label ? p.label : sp
}

/** Names for both letters, e.g. { A: 'AY', B: 'YE' } (the letter where nobody is bound). */
export function personNames(participants: SharedSession['participants'] | null | undefined): Record<Speaker, string> {
  return { A: personName(participants, 'A'), B: personName(participants, 'B') }
}

/** Letter and name, e.g. { A: 'A·AY', B: 'B' }: where text written by the model says "A" / "B" (reasons, cards), the
 *  screens show both so the link stays visible. */
export function personTags(participants: SharedSession['participants'] | null | undefined): Record<Speaker, string> {
  const n = personNames(participants)
  return { A: n.A === 'A' ? 'A' : `A·${n.A}`, B: n.B === 'B' ? 'B' : `B·${n.B}` }
}

/** The "새 세션" step's starting pair: the pair used last (the server remembers it); without one, the first two
 *  analysed profiles (shown in the step before anything starts, never bound silently). */
export function initialPair(options: SharedOptions | null | undefined): ProfilePair {
  const last = options?.last_pair
  if (last && (last.A || last.B)) return { A: last.A, B: last.B }
  const ready = (options?.profiles ?? []).filter((p) => p.has_model).map((p) => p.id)
  return { A: ready[0] ?? null, B: ready[1] ?? null }
}

/** Voices the microphone heard that nobody has been assigned to yet (the dashboard offers "목소리 1은 AY예요"). */
export function unassignedVoices(v: VoiceLinkState | null | undefined): string[] {
  const mapped = new Set(Object.keys(v?.enrollment.mapping ?? {}))
  return (v?.voices ?? []).filter((x) => !mapped.has(x))
}

export function speakerLabel(t: Turn, names?: Partial<Record<Speaker, string>>): { text: string; tone: 'A' | 'B' | 'U'; detail: string } {
  const conf = t.speaker_confidence != null ? ` · ${Math.round(t.speaker_confidence * 100)}%` : ''
  const provisional = t.speaker_status === 'provisional'
  if (t.speaker === 'A' || t.speaker === 'B') {
    return {
      text: names?.[t.speaker] ?? t.speaker, tone: t.speaker,
      detail: t.source === 'asr'
        ? bi(`자동${provisional ? ' · 잠정' : ''}${conf}${t.revisions ? ' · 수정됨' : ''}`,
          `Auto${provisional ? ' · provisional' : ''}${conf}${t.revisions ? ' · revised' : ''}`)
        : bi('입력', 'Typed'),
    }
  }
  const voice = t.voice ? bi(`화자 ${t.voice}`, `Voice ${t.voice}`) : '?'
  const reason = U_REASON[t.speaker_reason ?? 'unknown']
  return { text: voice, tone: 'U', detail: reason ? bi(`${reason[0]}${conf}`, `${reason[1]}${conf}`) : `${t.speaker_reason}${conf}` }
}

export function enrollmentDone(v: VoiceLinkState | null | undefined): Speaker[] {
  return Object.values(v?.enrollment.mapping ?? {}) as Speaker[]
}

// ---- what the phone should tell the person now (one line, from real state) ----

export function phoneGuide(o: {
  live: LiveStatus | null; mic: 'off' | 'starting' | 'on'; connection: string; voiceAvailable: boolean; enrolled: number
  diarization: boolean | null; generating: boolean; bound: number
}): string {
  if (o.connection === 'reconnecting' || o.connection === 'connecting') return bi('서버에 다시 연결하는 중이에요. 대화 기록은 그대로 있어요.', 'Reconnecting. The conversation is kept.')
  if (o.live === 'ended' || o.live === 'archived') return bi('끝난 세션이에요. 기록으로만 볼 수 있어요.', 'This session has ended. View it in History.')
  if (!o.voiceAvailable) return bi('서버에서 음성 인식을 쓸 수 없어요. 대시보드를 확인해 주세요.', 'Speech recognition is unavailable. Check the dashboard.')
  if (o.mic === 'starting') return bi('마이크를 켜는 중이에요…', 'Turning on the mic…')
  if (o.mic === 'off') {
    if (o.live === 'paused') return bi('대화가 일시정지되었어요. "대화 이어가기"를 누르면 다시 들어요.', 'Paused. Tap "Resume talking" to listen again.')
    return o.bound === 0 ? bi('참가자 관심사가 아직 연결되지 않았어요. 대화만으로도 추천해요.', 'No interests linked yet. Suggestions use the talk alone.') : bi('준비됐어요. "대화 시작"을 누르세요.', 'Ready. Tap "Start talking".')
  }
  if (o.diarization === false) return bi('자동 화자 구분을 쓸 수 없어 발화가 "확인 불가"로 표시돼요.', 'Speaker detection is off, so turns show as "Unknown speaker".')
  if (o.generating) return bi('대화를 바탕으로 주제를 고르는 중이에요…', 'Picking topics from your talk…')
  // enrollment is optional: the talk and the suggestions do not wait for it
  if (o.enrolled < 2) return bi('듣는 중이에요. 편하게 대화하세요. 목소리를 등록하면 발화에 이름이 붙어요 (선택).', 'Listening. Just talk. Enrol your voices to see names on turns (optional).')
  return bi('듣는 중이에요. 편하게 대화하세요.', 'Listening. Just talk naturally.')
}

// ---- OAuth redirect result (#…?oauth=connected) ----

export function oauthResultMessage(hash: string): string | null {
  const m = /[?&]oauth=([a-z_]+)/.exec(hash)
  if (!m) return null
  return { connected: bi('YouTube 계정을 연결했어요. 데이터를 읽고 관심사를 분석하는 중이에요(몇 분).', 'YouTube connected. Reading data and analysing interests (a few minutes).'), denied: bi('연결을 취소했어요.', 'Connection cancelled.'),
    invalid_state: bi('연결 요청이 만료되었어요. 다시 시도해 주세요.', 'The request expired. Please try again.'), scope_not_granted: bi('YouTube 읽기 권한에 동의해야 연결돼요.', 'Allow YouTube read access to connect.'),
    token_exchange_failed: bi('Google에서 인증 코드를 확인하지 못했어요. 다시 시도해 주세요.', 'Google could not verify the code. Please try again.') }[m[1]] ?? bi(`연결 실패 (${m[1]})`, `Connection failed (${m[1]})`)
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

// ---- the latest round, step by step (demo screen; midterm feedback 2026-12-14: "hard to see what happens") ----

export type StepState = 'done' | 'active' | 'waiting' | 'skipped'
export interface PipelineStep { key: 'heard' | 'pick' | 'show' | 'why'; label: string; state: StepState; detail: string }

/** Why a turn started no round (backend topics/trigger.py), in words. */
export const HELD_REASON: Record<string, string> = {
  too_short: bi('대화가 조금 더 필요해요', 'Needs a little more talk'),
  no_new_turns: bi('새 발화 없음', 'No new turn'),
  no_new_content: bi('새 내용이 없어 지금 추천을 유지해요', 'Nothing new: the current suggestions stay'),
}

export const num = (ms: number) => (ms / 1000).toFixed(ms < 10000 ? 1 : 0)
const sec = (ms: number) => bi(`${num(ms)}초`, `${num(ms)} s`)

/** heard → pick topics (the model) → cards on the phone → reasons (second model call). `now` = Date.now() for running
 *  timers. Every time is measured on the server, so what is shown is what the people waited. */
export function roundPipeline(p: RoundProgress | null | undefined, now: number): { steps: PipelineStep[]; totalMs: number | null } {
  const at = (x?: string | null) => (x ? Date.parse(x) : NaN)
  const heard: PipelineStep = { key: 'heard', label: bi('말 듣고 받아쓰기', 'Hear & transcribe'), state: p ? 'done' : 'waiting',
    detail: p ? bi(`발화 ${p.turn_count}개`, `${p.turn_count} turns`) : bi('발화를 기다리는 중', 'Waiting for speech') }
  const pick: PipelineStep = { key: 'pick', label: bi('대화 분석·주제 고르기', 'Read the talk & pick topics'), state: 'waiting', detail: '' }
  const show: PipelineStep = { key: 'show', label: bi('휴대폰에 카드 표시', 'Cards on the phone'), state: 'waiting', detail: '' }
  const why: PipelineStep = { key: 'why', label: bi('추천 이유 쓰기', 'Write the reasons'), state: 'waiting', detail: '' }
  let totalMs: number | null = null // end of the turn -> cards on screen
  if (p?.stage === 'held') {
    pick.state = 'skipped'
    pick.detail = HELD_REASON[p.reason ?? ''] ?? bi('이번 발화는 건너뜀', 'Skipped this turn')
    show.state = p.fallback ? 'done' : 'skipped'
    show.detail = p.fallback ? bi('대화가 멈춰서 가벼운 주제 1개 (모델 호출 없음)', 'Lull: one light topic (no model call)') : bi('지금 카드 유지', 'Current cards stay')
    why.state = 'skipped'
  } else if (p) {
    const started = at(p.started_at)
    if (p.stage === 'generating') {
      pick.state = 'active'
      pick.detail = Number.isFinite(started) ? bi(`${num(Math.max(0, now - started))}초 경과`, `${num(Math.max(0, now - started))} s so far`) : ''
    } else {
      pick.state = 'done'
      pick.detail = p.generation_ms != null ? sec(p.generation_ms) : ''
      const n = p.cards ?? 0
      show.state = p.status === 'error' || p.status === 'dropped' ? 'skipped' : 'done'
      show.detail = p.status === 'error' ? bi('실패: 이전 카드 유지', 'Failed: previous cards stay')
        : p.status === 'dropped' ? bi('그사이 대화가 바뀌어 이번 결과는 쓰지 않음', 'The talk moved on meanwhile: result not used')
        : p.fallback ? bi('대화가 멈춰서 가벼운 주제 1개 (모델 호출 없음)', 'Lull: one light topic (no model call)')
          : n ? bi(`카드 ${n}장`, `${n} cards`) : bi('추천할 주제 없음', 'Nothing to suggest')
      const turnAt = at(p.turn_at)
      const shownAt = at(p.shown_at)
      if (Number.isFinite(turnAt) && Number.isFinite(shownAt)) totalMs = Math.max(0, shownAt - turnAt)
      if (p.stage === 'explaining') {
        why.state = 'active'
        why.detail = Number.isFinite(shownAt) ? bi(`${num(Math.max(0, now - shownAt))}초 경과 (카드는 이미 보임)`, `${num(Math.max(0, now - shownAt))} s so far (cards already shown)`) : ''
      } else if (p.explain_ms != null) {
        why.state = 'done'
        why.detail = sec(p.explain_ms)
      } else {
        why.state = 'skipped'
        why.detail = bi('새 카드 없음', 'No new card')
      }
    }
  }
  return { steps: [heard, pick, show, why], totalMs }
}
