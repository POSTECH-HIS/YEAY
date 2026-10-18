// Conversation Evolution Explorer: snapshot types (backend/app/explore/evolution.py) and pure derivations used by
// the six views. Every view is a function of the SAME snapshots (state after turn 1..N), so switching or comparing
// views never asks the model again. Layouts are keyed by stable ids and first-appearance order (no re-layout per turn).

import type { Candidate, Provenance, Speaker, TraceSummary } from './types.ts'

export type TopicStatus = 'active' | 'context' | 'recent' | 'dormant'
export type Support = 'observed' | 'inferred'

export interface Topic {
  id: string
  label: string
  parent: string | null
  support: Support
  status: TopicStatus
  first_turn: number
  last_turn: number
  mentions: number[]
  returns: number[]
  evidence: string[]
}

export interface Transition {
  id: string
  from: string
  to: string
  turn: number
  kind: 'shift' | 'deepen' | 'return'
}

export interface Connection {
  id: string
  source: string
  target: string
  label: string
  status: 'observed' | 'inferred' | 'uncertain' | 'removed'
  basis_claimed: string
  evidence: string[]
  created_turn: number
  last_support_turn: number
  removed_turn?: number
}

export interface Interest {
  id: string
  speaker: Speaker
  label: string
  kind: 'stated' | 'inferred'
  topic: string | null
  evidence: string[]
  first_turn: number
  last_turn: number
}

export interface Thread {
  id: string
  speaker: Speaker
  label: string
  status: 'open' | 'resolved' | 'stale'
  opened_turn: number
  topic: string | null
  evidence: string[]
  resolved_turn?: number
  resolved_by?: string
}

export interface Direction {
  id: string
  label: string
  kind: 'deepen' | 'connect' | 'return' | 'new'
  topics: string[]
  status: 'suggested' | 'removed'
  strength: 'new' | 'steady' | 'weak' | 'gone'
  first_turn: number
  last_turn: number
  streak: number
  misses: number
  history: { label: string; until_turn: number }[]
  removed_turn?: number
}

export interface SharedInterest {
  basis: 'same_topic' | 'same_label'
  topic: string | null
  a: string[]
  b: string[]
  kind: 'stated' | 'inferred'
}

export interface StateEvent {
  type: string
  ids: string[]
  [detail: string]: unknown
}

export interface Snapshot {
  status: 'ok' | 'error'
  turn: number
  script_id: string
  topics: Topic[]
  active_topic: string | null
  transitions: Transition[]
  connections: Connection[]
  interests: Interest[]
  threads: Thread[]
  directions: Direction[]
  shared_interests: SharedInterest[]
  events: StateEvent[]
  update: {
    source: 'start' | 'model' | 'carry_forward' | 'invalid_output' | 'error'
    dropped?: { item: string; reason: string; value?: string }[]
    model_output?: unknown
    note?: string
    latency_ms?: number
    prompt_tokens?: number
    output_tokens?: number
    question_heuristic?: boolean
    error?: string
    // provenance of the step that produced this snapshot (backend trace store)
    trace_id?: string
    trace?: TraceSummary
    generated_at?: string
    run?: string | null
  }
  cached: boolean
  cache_status?: 'hit' | 'miss'
  run?: string | null
  computed_steps: number
  config?: Record<string, unknown>
}

/** The step that produced a snapshot, as a Provenance record for the Generation Inspector. */
export function snapshotProvenance(s: Snapshot | null | undefined): (Provenance & { status: string; latency_ms?: number }) | null {
  if (!s) return null
  return { trace_id: s.update.trace_id, trace: s.update.trace, generated_at: s.update.generated_at, run: s.run ?? s.update.run ?? null,
           cache_status: s.cache_status ?? (s.cached ? 'hit' : 'miss'), status: s.status, latency_ms: s.update.latency_ms,
           ...(s.update.error ? { error: s.update.error } : {}) } as Provenance & { status: string; latency_ms?: number }
}

export type ViewKey = 'trail' | 'branches' | 'interests' | 'river' | 'actions' | 'cue'

export const VIEWS: { key: ViewKey; label: string; hint: string }[] = [
  { key: 'trail', label: 'A. 대화 궤적', hint: '주제가 언제·어떻게 바뀌었는지 (전환·심화·복귀)' },
  { key: 'branches', label: 'B. 주제 가지', hint: '현재 주제, 지나온 주제, 가능한 방향' },
  { key: 'interests', label: 'C. 관심 지도', hint: '나와 상대의 관심, 겹치는 부분' },
  { key: 'river', label: 'D. 주제 흐름', hint: '주제가 활성화·유지·잠잠·재등장하는 시간축' },
  { key: 'actions', label: 'E. 사회적 행동 경로', hint: '지금 가능한 대화 행동들 (대안)' },
  { key: 'cue', label: 'F. 적응형 단일 단서', hint: '한 번에 하나의 단서가 나타나고 바뀌고 사라짐' },
]

export type CueVariant = 'topic' | 'action' // topic-based cue text vs action-based cue text (same suggestion)

export type Condition = 'current_turn' | 'window' | 'evolution'

export interface StateCandidate extends Candidate {
  condition?: Condition
  state_refs?: string[]
  state_refs_dropped?: string[]
  state_support?: 'cited' | 'none'
}

export interface ConditionResult {
  condition: Condition
  status: 'ok' | 'none' | 'error' | 'insufficient_context'
  error?: string
  turn: number
  assisted_speaker: Speaker
  candidates: StateCandidate[]
  dropped?: { action: string; reason: string }[]
  input: { turn_ids: string[]; state: { turn: number; ids: string[] } | null; description: string }
  latency_ms?: number
  cached: boolean
  model?: string
  prompt_version?: string
  context_ids?: string[]
}

export type ConditionWithProvenance = ConditionResult & Provenance

export const CONDITIONS: { key: Condition; label: string; detail: string }[] = [
  { key: 'current_turn', label: '마지막 발화만', detail: '현재 턴 하나만 모델에 전달' },
  { key: 'window', label: '최근 턴', detail: '기존 Exploration Mode 요청 그대로 (최근 16턴)' },
  { key: 'evolution', label: '최근 턴 + 진화 상태', detail: '최근 16턴 + 대화 진화 상태(주제·관심·질문·방향 id)' },
]

export const KIND_KO: Record<Transition['kind'], string> = { shift: '전환', deepen: '심화', return: '복귀' }
export const DIRECTION_KO: Record<Direction['kind'], string> = { deepen: '더 깊이', connect: '잇기', return: '되돌아가기', new: '새 주제' }
export const STATUS_KO: Record<TopicStatus, string> = { active: '현재', context: '상위 맥락', recent: '최근', dormant: '잠잠함' }

export function topicMap(s: Snapshot): Map<string, Topic> {
  return new Map(s.topics.map((t) => [t.id, t]))
}

export function topicLabel(s: Snapshot, id: string | null | undefined): string {
  return (id && s.topics.find((t) => t.id === id)?.label) || id || '—'
}

// ---------------------------------------------------------------- View A: trail

export interface Episode {
  topic: string
  turn: number // when this topic became active
  kind: Transition['kind'] | 'start'
}

/** Chronological topic trajectory: the first topic, then every transition (shift / deepen / return). */
export function trail(s: Snapshot): Episode[] {
  const out: Episode[] = []
  const start = s.transitions[0]?.from ?? s.topics[0]?.id // the topic active before the first transition
  if (start) out.push({ topic: start, turn: s.topics.find((t) => t.id === start)?.first_turn ?? 0, kind: 'start' })
  for (const t of s.transitions) out.push({ topic: t.to, turn: t.turn, kind: t.kind })
  return out
}

// ---------------------------------------------------------------- View D: river

export interface RiverRun {
  topic: string
  lane: number
  from: number // first turn of the run (inclusive)
  to: number // last turn (inclusive)
  status: TopicStatus
}

/**
 * Lanes = order of first appearance (append-only, so a lane never moves). Runs merge consecutive turns with the same
 * status, so a long script draws few rectangles. `history[i]` is the snapshot after turn i+1.
 */
export function river(history: Snapshot[]): { lanes: string[]; runs: RiverRun[] } {
  const lanes: string[] = []
  const laneOf = new Map<string, number>()
  const runs: RiverRun[] = []
  const open = new Map<string, RiverRun>()
  for (const s of history) {
    for (const t of s.topics) {
      if (!laneOf.has(t.id)) {
        laneOf.set(t.id, lanes.length)
        lanes.push(t.id)
      }
      const run = open.get(t.id)
      if (run && run.status === t.status && run.to === s.turn - 1) {
        run.to = s.turn
      } else {
        const next = { topic: t.id, lane: laneOf.get(t.id)!, from: s.turn, to: s.turn, status: t.status }
        runs.push(next)
        open.set(t.id, next)
      }
    }
  }
  return { lanes, runs }
}

// ---------------------------------------------------------------- View B: branches

export interface BranchNode {
  id: string
  label: string
  role: 'active' | 'context' | 'explored' | 'direction' | 'leaving'
  x: number
  y: number
  topic?: Topic
  direction?: Direction
}

export const BRANCH_W = 720
export const BRANCH_ROW = 34

/**
 * Current topic in the centre with its parent chain above it, explored topics on the left (first-appearance order,
 * most recent 10), possible directions on the right (first-proposed order). Directions removed at this very turn are
 * kept for one step as "leaving" so their disappearance is visible.
 */
export function branches(s: Snapshot, maxExplored = 10): { nodes: BranchNode[]; height: number } {
  const nodes: BranchNode[] = []
  const tm = topicMap(s)
  const chain: Topic[] = []
  let cur = s.active_topic ? tm.get(s.active_topic) : undefined
  while (cur && chain.length < 6) {
    chain.unshift(cur)
    cur = cur.parent ? tm.get(cur.parent) : undefined
  }
  const inChain = new Set(chain.map((t) => t.id))
  chain.forEach((t, i) => nodes.push({ id: t.id, label: t.label, role: t.id === s.active_topic ? 'active' : 'context', x: BRANCH_W / 2, y: 30 + i * BRANCH_ROW * 1.4, topic: t }))
  const explored = s.topics.filter((t) => !inChain.has(t.id)).slice(-maxExplored)
  explored.forEach((t, i) => nodes.push({ id: t.id, label: t.label, role: 'explored', x: 110, y: 24 + i * BRANCH_ROW, topic: t }))
  const dirs = s.directions.filter((d) => d.status === 'suggested' || d.removed_turn === s.turn)
  dirs.forEach((d, i) => nodes.push({ id: d.id, label: d.label, role: d.status === 'removed' ? 'leaving' : 'direction', x: BRANCH_W - 120, y: 24 + i * BRANCH_ROW * 1.2, direction: d }))
  const height = Math.max(120, ...nodes.map((n) => n.y + 30))
  return { nodes, height }
}

// ---------------------------------------------------------------- View C: interest map

export interface InterestMap {
  mine: Interest[]
  theirs: Interest[]
  shared: { entry: SharedInterest; mine: Interest[]; theirs: Interest[]; label: string }[]
  possible: Direction[] // connect directions that link a topic of mine with a topic of theirs (suggested only)
}

export function interestMap(s: Snapshot, assisted: Speaker): InterestMap {
  const byId = new Map(s.interests.map((i) => [i.id, i]))
  const partner: Speaker = assisted === 'A' ? 'B' : 'A'
  const inShared = new Set<string>()
  const shared = s.shared_interests.map((e) => {
    const a = e.a.map((id) => byId.get(id)!).filter(Boolean)
    const b = e.b.map((id) => byId.get(id)!).filter(Boolean)
    for (const x of [...a, ...b]) inShared.add(x.id)
    const mine = assisted === 'A' ? a : b
    const theirs = assisted === 'A' ? b : a
    return { entry: e, mine, theirs, label: e.topic ? topicLabel(s, e.topic) : mine[0]?.label ?? theirs[0]?.label ?? '' }
  })
  const mineTopics = new Set(s.interests.filter((i) => i.speaker === assisted && i.topic).map((i) => i.topic))
  const theirTopics = new Set(s.interests.filter((i) => i.speaker === partner && i.topic).map((i) => i.topic))
  const possible = s.directions.filter(
    (d) => d.status === 'suggested' && d.kind === 'connect' && d.topics.some((t) => mineTopics.has(t)) && d.topics.some((t) => theirTopics.has(t)),
  )
  return {
    mine: s.interests.filter((i) => i.speaker === assisted && !inShared.has(i.id)),
    theirs: s.interests.filter((i) => i.speaker === partner && !inShared.has(i.id)),
    shared,
    possible,
  }
}

// ---------------------------------------------------------------- View E: social action paths

export type ActionKind = 'answer' | 'follow_up' | 'connect' | 'return' | 'transition' | 'share' | 'common_ground' | 'model'

export interface ActionOption {
  key: string
  kind: ActionKind
  title: string
  detail: string
  refs: string[] // state ids that support it
  source: 'state_rule' | 'model'
  candidate?: StateCandidate
}

export const ACTION_KO: Record<ActionKind, string> = {
  answer: '질문에 답하기·확인하기',
  follow_up: '후속 질문으로 더 듣기',
  connect: '관심사 잇기',
  return: '예전 주제로 돌아가기',
  transition: '자연스럽게 화제 바꾸기',
  share: '관련 경험 나누기',
  common_ground: '공통점 짚기',
  model: '모델 제안',
}

/**
 * Alternative conversational actions at this turn — options, not a sequence and not a recommendation. State rules
 * are deterministic and transparent (one rule per state item); model candidates are added as they are, labelled.
 */
export function actionOptions(s: Snapshot, assisted: Speaker, candidates: StateCandidate[] = []): ActionOption[] {
  const out: ActionOption[] = []
  for (const q of s.threads) {
    if (q.speaker !== assisted && (q.status === 'open' || q.status === 'stale')) {
      out.push({ key: q.id, kind: 'answer', title: ACTION_KO.answer, detail: q.label || `${q.evidence[0]}의 질문`, refs: [q.id, ...q.evidence], source: 'state_rule' })
    }
  }
  const kindOf: Record<Direction['kind'], ActionKind> = { deepen: 'follow_up', connect: 'connect', return: 'return', new: 'transition' }
  for (const d of s.directions) {
    if (d.status === 'suggested') out.push({ key: d.id, kind: kindOf[d.kind], title: ACTION_KO[kindOf[d.kind]], detail: d.label, refs: [d.id, ...d.topics], source: 'state_rule' })
  }
  const partner = assisted === 'A' ? 'B' : 'A'
  const recentPartner = s.interests.filter((i) => i.speaker === partner && s.turn - i.last_turn <= 2 && i.kind === 'stated')
  for (const i of recentPartner.slice(-1)) out.push({ key: `share-${i.id}`, kind: 'share', title: ACTION_KO.share, detail: i.label, refs: [i.id, ...i.evidence], source: 'state_rule' })
  for (const e of s.shared_interests.filter((x) => x.topic && x.topic === s.active_topic)) {
    out.push({ key: `common-${e.topic}`, kind: 'common_ground', title: ACTION_KO.common_ground, detail: topicLabel(s, e.topic), refs: [...e.a, ...e.b], source: 'state_rule' })
  }
  for (const c of candidates) {
    out.push({ key: `${c.condition ?? 'model'}-${c.id}`, kind: 'model', title: c.category_ko, detail: c.action, refs: [...(c.state_refs ?? []), ...c.evidence_utterance_ids], source: 'model', candidate: c })
  }
  return out
}

// ---------------------------------------------------------------- View F: adaptive single cue

export type CuePhase = 'none' | 'appear' | 'remain' | 'specific' | 'redirect' | 'replaced' | 'expired' | 'dismissed'

export interface CueItem {
  key: string
  source: 'pin' | 'direction'
  short: string // glance text (keyword / topic)
  specific: string // more specific text (short phrase), shown after escalation
  topicText: string // topic-based variant
  actionText: string // action-based variant
  refs: string[] // topic ids it depends on
  born: number
  kind?: Direction['kind'] // action direction (direction cues)
}

export interface CueStep {
  turn: number
  phase: CuePhase
  cue: CueItem | null
  level: 'short' | 'specific'
  reason: string
  evidence: string[] // state ids and utterance ids behind this transition (what caused it), [] when nothing changed
}

export interface Pin {
  turn: number
  key: string
  short: string
  specific: string
  topicText: string
  actionText: string
  refs: string[]
}

export interface CuePolicy {
  dynamic: boolean // false = static: no escalation, no topic-based expiry (only replaced / dismissed / max age)
  maxAge: number // turns a cue may stay without its topics being active
  autoDirections: boolean // without pins, show the steadiest suggested direction (no extra model call)
}

export const DEFAULT_POLICY: CuePolicy = { dynamic: true, maxAge: 6, autoDirections: true }

function directionCue(s: Snapshot, d: Direction): CueItem {
  const topics = d.topics.map((t) => topicLabel(s, t))
  return {
    key: d.id, source: 'direction', short: d.label, specific: d.label, topicText: topics.join(' · ') || d.label,
    actionText: `${DIRECTION_KO[d.kind]}: ${d.label}`, refs: d.topics.length ? d.topics : s.active_topic ? [s.active_topic] : [], born: s.turn,
    kind: d.kind,
  }
}

function bestDirection(s: Snapshot): Direction | null {
  const live = s.directions.filter((d) => d.status === 'suggested' && d.strength === 'steady')
  if (!live.length) return null
  const near = new Set([s.active_topic, ...s.topics.filter((t) => t.status === 'context').map((t) => t.id)])
  return [...live].sort((a, b) => Number(b.topics.some((t) => near.has(t))) - Number(a.topics.some((t) => near.has(t))) || b.streak - a.streak || a.first_turn - b.first_turn)[0]
}

/**
 * One cue at a time, replayed over snapshots 1..N. Pinned suggestions (researcher previews) take precedence; without
 * pins the steadiest direction (proposed on 2+ consecutive model turns) may appear — a stability gate against flicker.
 * This is a design simulation, not the production intervention gate (Natural Mode shows that one unchanged).
 */
export function cueTimeline(history: Snapshot[], pins: Pin[], dismissed: Set<number>, policy: CuePolicy = DEFAULT_POLICY): CueStep[] {
  const steps: CueStep[] = []
  let cue: CueItem | null = null
  let level: 'short' | 'specific' = 'short'
  let lastSupported = 0
  for (const s of history) {
    const pin = pins.find((p) => p.turn === s.turn)
    const tm = topicMap(s)
    const live = (ids: string[]) => ids.some((id) => ['active', 'context'].includes(tm.get(id)?.status ?? ''))
    let phase: CuePhase = cue ? 'remain' : 'none'
    let reason = ''
    let evidence: string[] = []
    const here = `t${s.turn}`
    const mentioned = (ids: string[]) => ids.filter((id) => tm.get(id)?.mentions.includes(s.turn))
    if (dismissed.has(s.turn) && cue) {
      cue = null
      phase = 'dismissed'
      reason = '사용자가 닫음'
    } else if (pin) {
      phase = cue ? 'replaced' : 'appear'
      reason = cue ? `새로 고정한 제안이 ${cue.short}을(를) 대체` : '연구자가 고정한 제안'
      cue = { key: pin.key, source: 'pin', short: pin.short, specific: pin.specific, topicText: pin.topicText, actionText: pin.actionText, refs: pin.refs, born: s.turn }
      level = 'short'
      lastSupported = s.turn
      evidence = [...pin.refs, here]
    } else {
      const best = policy.autoDirections ? bestDirection(s) : null
      if (cue && live(cue.refs)) lastSupported = s.turn
      const age = s.turn - lastSupported
      if (cue && policy.dynamic && cue.refs.length && age >= 2 && !live(cue.refs)) {
        phase = 'expired'
        reason = '근거 주제가 더 이상 이야기되지 않음'
        evidence = [...cue.refs, ...(s.active_topic ? [s.active_topic] : []), here]
        cue = null
      } else if (cue && age >= policy.maxAge) {
        phase = 'expired'
        reason = `${policy.maxAge}턴 동안 다시 지지되지 않음`
        evidence = [...cue.refs]
        cue = null
      } else if (best && (!cue || (cue.source === 'direction' && cue.key !== best.id))) {
        const prev: CueItem | null = cue
        const next = directionCue(s, best)
        // same topics, different kind of action (e.g. deepen -> connect): the cue changes direction, not subject
        const redirect = !!prev && prev.kind !== undefined && prev.kind !== next.kind && next.refs.some((r) => prev.refs.includes(r))
        phase = !prev ? 'appear' : redirect ? 'redirect' : 'replaced'
        reason = redirect && prev ? `행동 방향이 바뀜: ${DIRECTION_KO[prev.kind!]} → ${DIRECTION_KO[next.kind!]} (방향 ${best.id})` : `방향 ${best.id}가 ${best.streak}번 연속 제안됨`
        evidence = [best.id, ...best.topics, here]
        cue = next
        level = 'short'
        lastSupported = s.turn
      } else if (cue && policy.dynamic && level === 'short') {
        const c: CueItem = cue
        const d: Direction | undefined = c.source === 'direction' ? s.directions.find((x) => x.id === c.key) : undefined
        const deeper = s.transitions.some((t) => t.turn === s.turn && t.kind === 'deepen' && c.refs.includes(t.from))
        const refined = !!d && d.label !== c.short && d.status === 'suggested'
        if (refined || deeper || (s.turn - c.born >= 2 && live(c.refs) && c.specific !== c.short)) {
          phase = 'specific'
          level = 'specific'
          if (refined && d) cue = { ...c, specific: d.label }
          reason = refined ? '방향이 더 구체적으로 다듬어짐' : deeper ? '대화가 이 주제로 더 깊어짐' : '주제가 이어져 구체적인 문구로 확장'
          const t = s.transitions.find((x) => x.turn === s.turn && x.kind === 'deepen' && c.refs.includes(x.from))
          evidence = refined && d ? [d.id, here] : deeper && t ? [t.id, t.to, here] : [...mentioned(c.refs), here]
        }
      }
      if (phase === 'remain' && cue) evidence = mentioned(cue.refs).length ? [...mentioned(cue.refs), here] : [] // persists because its topic was talked about now
    }
    steps.push({ turn: s.turn, phase, cue, level, reason, evidence })
  }
  return steps
}

// ---------------------------------------------------------------- diagnostics

export interface StateDiff {
  added: string[]
  changed: { id: string; field: string; from: unknown; to: unknown }[]
}

/** What changed between two snapshots (ids added; status / label / kind changes), for "why did the view change". */
export function diffSnapshots(prev: Snapshot | undefined, cur: Snapshot): StateDiff {
  const index = (s: Snapshot | undefined) => {
    const m = new Map<string, Record<string, unknown>>()
    if (!s) return m
    for (const x of [...s.topics, ...s.connections, ...s.interests, ...s.threads, ...s.directions]) m.set(x.id, x as unknown as Record<string, unknown>)
    return m
  }
  const a = index(prev)
  const b = index(cur)
  const added: string[] = []
  const changed: StateDiff['changed'] = []
  for (const [id, x] of b) {
    const old = a.get(id)
    if (!old) {
      added.push(id)
      continue
    }
    for (const field of ['status', 'label', 'kind', 'strength', 'support']) {
      if (field in x && old[field] !== x[field]) changed.push({ id, field, from: old[field], to: x[field] })
    }
  }
  return { added, changed }
}

/** Topic ids a suggestion relies on: cited state refs (topics directly, others via their topics) or matching labels. */
export function suggestionTopics(s: Snapshot, c: StateCandidate): string[] {
  const out = new Set<string>()
  for (const r of c.state_refs ?? []) {
    if (s.topics.some((t) => t.id === r)) out.add(r)
    const conn = s.connections.find((x) => x.id === r)
    if (conn) [conn.source, conn.target].forEach((t) => out.add(t))
    const d = s.directions.find((x) => x.id === r)
    if (d) d.topics.forEach((t) => out.add(t))
    const i = s.interests.find((x) => x.id === r)
    if (i?.topic) out.add(i.topic)
  }
  if (!out.size) for (const t of s.topics) if (c.key_terms.some((k) => t.label.includes(k) || k.includes(t.label))) out.add(t.id)
  if (!out.size && s.active_topic) out.add(s.active_topic)
  return [...out]
}

/** Representation-only comparisons must keep the underlying suggestion constant. */
export function sameSuggestion(a: Pick<Candidate, 'action' | 'category' | 'key_terms'> | null | undefined, b: Pick<Candidate, 'action' | 'category' | 'key_terms'> | null | undefined): boolean {
  return !!a && !!b && a.action === b.action && a.category === b.category && a.key_terms.join('|') === b.key_terms.join('|')
}
