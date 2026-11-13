// Pure view logic for the term-project screens (phone + operator). Everything here is derived from the shared session
// state the server sent; nothing is invented or animated without data.

import type { DataSourceKind, PairConnection, SharedSession, Speaker, Suggestion } from '../api/client'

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

export const CATEGORY_LABEL: Record<string, string> = {
  hobbies_activities: '취미·활동',
  entertainment_media: '엔터·미디어',
  learning: '학습',
  cultural: '문화',
  lifestyle: '라이프스타일',
}

export const CONNECTION_LABEL: Record<string, string> = {
  exact: '대화에 직접 등장',
  shared_entity: '같은 대상',
  semantic: '관련 주제',
  thematic_bridge: '주제 연결',
  none: '맥락 없음',
}

export const PAIR_LABEL: Record<PairConnection['kind'], string> = { same: '같은 관심사', bridge: '연결되는 관심사', category: '같은 분야' }

// ---- routes: #phone/<id>/<A|B>, #operator/<id> ----

export interface TermRoute {
  view: 'phone' | 'operator'
  sessionId: string | null
  speaker: Speaker | null
}

export function parseTermHash(hash: string): TermRoute | null {
  const [view, id, who] = hash.replace(/^#/, '').split('/')
  if (view !== 'phone' && view !== 'operator') return null
  const sessionId = id && /^[A-Za-z0-9_-]{8,64}$/.test(id) ? id : null
  const speaker = who === 'A' || who === 'B' ? who : null
  return { view, sessionId, speaker }
}

export function termHash(r: TermRoute): string {
  return `#${r.view}${r.sessionId ? `/${r.sessionId}` : ''}${r.view === 'phone' && r.sessionId && r.speaker ? `/${r.speaker}` : ''}`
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

export function cardView(s: Suggestion, viewer: Speaker | 'operator'): CardView {
  const p = s.provenance
  const it = p?.verified.interest ?? null
  const owner = (it?.participant ?? null) as Speaker | null
  const ownerLabel = !it ? '대화' : owner === viewer ? '내 관심사' : it.redacted ? `${owner}의 관심사(비공개)` : `${owner}의 관심사`
  const partner = it?.partner_link
    ? it.partner_link.kind === 'same'
      ? `두 사람 모두 '${it.partner_link.partner_interest}'`
      : `상대의 '${it.partner_link.partner_interest}'와 연결 (${it.partner_link.bridge ?? ''})`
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

// ---- demo progress (Phase 6 steps, from real state) ----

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

// ---- Interest Universe layout ----

export interface Bubble {
  id: string
  owner: Speaker
  name: string
  x: number
  y: number
  r: number
  category: string
  active: boolean // linked to a suggestion shown now
  confidence: number
  evidence: number
}

/** Two clusters (A left, B right); radius from confidence; deterministic positions (no random layout). */
export function universe(s: SharedSession | null, width: number, height: number): Bubble[] {
  const active = new Set<string>()
  for (const x of s?.suggestions ?? []) {
    const it = x.provenance?.verified.interest
    if (it?.participant && it.interest_id) active.add(`${it.participant}:${it.interest_id}`)
  }
  const out: Bubble[] = []
  for (const owner of ['A', 'B'] as Speaker[]) {
    const list = s?.participants?.[owner]?.interests ?? []
    const cx = owner === 'A' ? width * 0.25 : width * 0.75
    const cy = height / 2
    list.slice(0, 8).forEach((i, k) => {
      const ring = k === 0 ? 0 : Math.min(height, width / 2) * 0.28
      const angle = (k - 1) * ((2 * Math.PI) / Math.max(1, Math.min(7, list.length - 1))) - Math.PI / 2
      out.push({
        id: i.id, owner, name: i.name, category: i.categories[0] ?? 'lifestyle', confidence: i.confidence, evidence: i.evidence_count,
        x: k === 0 ? cx : cx + ring * Math.cos(angle), y: k === 0 ? cy : cy + ring * Math.sin(angle),
        r: 14 + 22 * Math.max(0, Math.min(1, i.confidence)), active: active.has(i.id),
      })
    })
  }
  return out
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
