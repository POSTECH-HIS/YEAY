// Cue Engine client model (see backend/app/cue). One reducer for both inputs: the Live Voice WebSocket (cue.*
// events) and the text simulator (REST snapshots). Pure functions only, so it is unit-tested in Node.

export type Representation = 'keyword' | 'brief' | 'visual'
export type CueDecisionKind = 'NO_SUPPORT_NEEDED' | 'HOLD_FOR_NEXT_TURN' | 'SUPPORT_NOW' | 'SUPPRESS_AS_REDUNDANT'
export type CueLifecycle = 'candidate' | 'displayed' | 'expired' | 'suppressed' | 'replaced' | 'dismissed'

export interface CueConfig {
  enabled: boolean
  assisted_speaker: 'A' | 'B'
  mode: 'auto' | 'manual'
  representation: Representation
}

export interface VisualNode {
  id: string
  label: string
  role: 'source' | 'cue'
  speaker?: 'A' | 'B' | 'both' | null
}

export interface VisualEdge {
  source: string
  target: string
  label: string
}

export interface Visual {
  nodes: VisualNode[]
  edges: VisualEdge[]
}

export interface CueRecord {
  id: string
  state: CueLifecycle
  category: string
  keyword: string
  brief_text: string
  visual: Visual
  evidence_utterance_ids: string[]
  decision_id: string
  context_version: number
  forced: boolean
  created_at: string
  displayed_at: string | null
  ended_at: string | null
  display_s: number | null
  end_reason: string | null
  representation: Representation | null
  assisted_speaker: 'A' | 'B'
}

export interface DecisionRecord {
  id: string
  trigger: 'utterance' | 'manual' | 'force'
  trigger_utterance_id: string | null
  context_version: number
  stage: 'gate' | 'llm' | 'error'
  decision: CueDecisionKind
  reason: string
  category: string | null
  evidence_utterance_ids: string[]
  cue_id: string | null
  outcome: 'no_cue' | 'displayed' | 'suppressed' | 'stale' | 'error'
  suppression: string | null
  at: string
  event_to_decision_ms: number | null
  decision_ms: number | null
  generation_ms: number | null
  event_to_display_ms: number | null
  queue_ms: number | null
  context_utterances: number | null
  prompt_tokens: number | null
  output_tokens: number | null
  cue_prompt_tokens: number | null
  cue_output_tokens: number | null
  model: string | null
}

export interface CueUtterance {
  id: string // engine id ("u3")
  source_id: string // voice utterance_id or simulator id
  speaker: string
  speaker_status: string | null
  text: string
  source: string
  is_question: boolean
}

export interface Labelled {
  label: string
  evidence: string[]
  speaker?: string | null
}

export interface CueStateSummary {
  current_topic: Labelled | null
  previous_topics: Labelled[]
  interests: Labelled[]
  concepts: Labelled[]
  questions: { id: string; speaker: string }[]
  shown_cues: number
}

export interface CueSnapshot {
  session_id: string
  source: string
  config: CueConfig
  context_version: number
  utterances: CueUtterance[]
  state: CueStateSummary
  current_cue: CueRecord | null
  cues: CueRecord[]
  decisions: DecisionRecord[]
  metrics: Record<string, number | boolean>
  timing: { min_utterances: number; cooldown_s: number; display_s: number; duplicate_window_s: number; categories: string[]; allow_force: boolean }
  event_seq: number
  available?: boolean
  events?: CueEvent[]
}

export type CueEvent =
  | { type: 'cue.context'; cue_seq: number; context_version: number; utterance?: CueUtterance; revised?: { id: string; speaker: string } }
  | ({ type: 'cue.state'; cue_seq: number; context_version: number; state: CueStateSummary })
  | ({ type: 'cue.decision'; cue_seq: number } & DecisionRecord)
  | ({ type: 'cue.update'; cue_seq: number } & CueRecord)
  | { type: 'cue.suppressed'; cue_seq: number; reason: string; keyword: string | null; category: string | null }
  | ({ type: 'cue.config'; cue_seq: number } & CueConfig)
  | { type: 'cue.reset'; cue_seq: number; context_version: number }

export interface CueModel {
  sessionId: string | null
  available: boolean
  config: CueConfig
  contextVersion: number
  utterances: CueUtterance[]
  state: CueStateSummary | null
  current: CueRecord | null
  shownAt: number | null // this browser's clock (performance.now) when the current cue arrived
  cues: CueRecord[]
  decisions: DecisionRecord[] // newest last
  metrics: Record<string, number | boolean>
  timing: CueSnapshot['timing'] | null
  lastSeq: number
}

const MAX_ITEMS = 100

export const DEFAULT_CONFIG: CueConfig = { enabled: true, assisted_speaker: 'A', mode: 'auto', representation: 'keyword' }

export function emptyCueModel(): CueModel {
  return { sessionId: null, available: false, config: DEFAULT_CONFIG, contextVersion: 0, utterances: [], state: null, current: null, shownAt: null, cues: [], decisions: [], metrics: {}, timing: null, lastSeq: 0 }
}

export function fromSnapshot(s: CueSnapshot, now: number, prev?: CueModel): CueModel {
  const sameCue = prev?.current && s.current_cue && prev.current.id === s.current_cue.id
  return {
    sessionId: s.session_id,
    available: s.available ?? true,
    config: s.config,
    contextVersion: s.context_version,
    utterances: s.utterances,
    state: s.state,
    current: s.current_cue,
    shownAt: s.current_cue ? (sameCue ? prev!.shownAt : now) : null,
    cues: s.cues.slice(-MAX_ITEMS),
    decisions: s.decisions.slice(-MAX_ITEMS),
    metrics: s.metrics,
    timing: s.timing,
    lastSeq: s.event_seq,
  }
}

function upsert<T extends { id: string }>(list: T[], item: T): T[] {
  const i = list.findIndex((x) => x.id === item.id)
  const next = i >= 0 ? list.map((x, j) => (j === i ? item : x)) : [...list, item]
  return next.slice(-MAX_ITEMS)
}

/** Applies one cue event. Events at or below lastSeq (already contained in a snapshot) are ignored. */
export function applyCueEvent(m: CueModel, e: CueEvent, now: number): CueModel {
  if (e.cue_seq <= m.lastSeq) return m
  const base = { ...m, lastSeq: e.cue_seq }
  switch (e.type) {
    case 'cue.context': {
      let utterances = m.utterances
      if (e.utterance) utterances = [...utterances, e.utterance].slice(-MAX_ITEMS)
      if (e.revised) utterances = utterances.map((u) => (u.id === e.revised!.id ? { ...u, speaker: e.revised!.speaker } : u))
      return { ...base, utterances, contextVersion: e.context_version }
    }
    case 'cue.state':
      return { ...base, state: e.state, contextVersion: e.context_version }
    case 'cue.decision': {
      const { type: _t, cue_seq: _s, ...rec } = e
      return { ...base, decisions: upsert(m.decisions, rec as DecisionRecord) }
    }
    case 'cue.update': {
      const { type: _t, cue_seq: _s, ...cue } = e
      const rec = cue as CueRecord
      const cues = upsert(m.cues, rec)
      if (rec.state === 'displayed') return { ...base, cues, current: rec, shownAt: now }
      if (m.current?.id === rec.id) return { ...base, cues, current: null, shownAt: null }
      return { ...base, cues }
    }
    case 'cue.config': {
      const { type: _t, cue_seq: _s, ...config } = e
      return { ...base, config: config as CueConfig }
    }
    case 'cue.reset':
      return { ...base, utterances: [], state: null, current: null, shownAt: null, cues: [], decisions: [], contextVersion: e.context_version }
    default:
      return base
  }
}

export function median(values: (number | null | undefined)[]): number | null {
  const v = values.filter((x): x is number => typeof x === 'number').sort((a, b) => a - b)
  if (!v.length) return null
  const mid = Math.floor(v.length / 2)
  return v.length % 2 ? v[mid] : Math.round((v[mid - 1] + v[mid]) / 2)
}
