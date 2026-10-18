// Explorer examples for qualitative analysis: one record per (script, turn, assisted speaker, suggestion), with
// the context the model saw, all representations, generation status/limitations, reproducibility fields and
// researcher annotations. Batch analyses export as JSON or CSV. Local downloads only (nothing is stored on the
// server; exports contain conversation text — keep them out of git). Suggestions are model output for
// exploration, not ground-truth labels.

import type { BatchExploreEntry, BatchMode, BatchNaturalEntry, RepsOption } from './batch.ts'
import type { EligibleRule } from './replay.ts'
import type { AnnotationTag, AnyFormatKey, Candidate, FormatAnnotation, FormatKey, GenerationConfig, LoadedScript, RepresentResult, Speaker, StrategyResult, SuggestResult } from './types.ts'

const NOT_GROUND_TRUTH = 'LLM-generated candidates for exploration; not ground-truth labels or recommendations.'

export interface ScriptRef {
  conversation_id: string // checksum of the parsed turns
  conversation_name: string
  scenario_id: string | null // built-in scenario id; null for uploaded / pasted / server-folder scripts
  source: string
  format: string
  total_turns: number
}

export interface ExampleRecord extends ScriptRef {
  schema: 'topicflow.explore.example/2'
  note_on_labels: string
  saved_at: string
  turn_index: number
  assisted_speaker: Speaker
  generation_mode: 'exploration'
  context_hash: string | null // identifies exactly the turns the model saw
  context: { id: string; speaker: Speaker; text: string }[] // only turns up to turn_index (what the model saw)
  suggestion: Candidate
  candidates_at_turn: Candidate[]
  representations: RepresentResult['representations'] | null
  strategies?: StrategyResult['strategies'] | null // information-type strategies of the same suggestion (strategy-v1)
  generation: {
    status: string
    error?: string
    suggest_latency_ms?: number
    represent_latency_ms?: number
    model: string
    prompt_version: string
    config: GenerationConfig | null
    strategy_latency_ms?: number
    strategy_prompt_version?: string
    // provenance: cache status, run namespace, generation time and trace id of each step
    provenance?: Record<'suggest' | 'represent' | 'strategies', { cache_status: string | null; run: string | null; generated_at: string | null; trace_id: string | null } | null>
  }
  limitations: Partial<Record<AnyFormatKey, string>>
  annotations: Partial<Record<AnyFormatKey, FormatAnnotation>>
  annotation_note: string
}

export function scriptRef(script: LoadedScript): ScriptRef {
  return {
    conversation_id: script.id,
    conversation_name: script.title || script.name,
    scenario_id: script.scenario_id ?? null,
    source: script.source ?? 'paste',
    format: script.format ?? 'txt',
    total_turns: script.turns.length,
  }
}

export function limitationsOf(reps: RepresentResult['representations'] | StrategyResult['strategies'] | null | undefined): Partial<Record<AnyFormatKey, string>> {
  const out: Partial<Record<AnyFormatKey, string>> = {}
  if (!reps) return out
  for (const [k, v] of Object.entries(reps) as [FormatKey, { status: string; error?: string | null; model_limitation?: string; warnings?: string[] }][]) {
    const parts = [v.status !== 'ok' ? v.status : '', v.error ?? '', v.model_limitation ?? '', ...(v.warnings ?? [])].filter(Boolean)
    if (parts.length) out[k] = parts.join(' · ')
  }
  return out
}

export function buildRecord(args: {
  script: LoadedScript
  turn: number
  assisted: Speaker
  suggest: SuggestResult
  suggestion: Candidate
  represent: RepresentResult | null
  strategies?: StrategyResult | null
  annotations: Partial<Record<AnyFormatKey, FormatAnnotation>>
  note?: string
  now?: Date
}): ExampleRecord {
  const { script, turn, assisted, suggest, suggestion, represent } = args
  const reps = represent?.representations ?? null
  const strat = args.strategies?.status === 'ok' ? args.strategies : null
  const tagged: Partial<Record<AnyFormatKey, FormatAnnotation>> = {}
  const prov = (r: { cache_status?: string; run?: string | null; generated_at?: string; trace_id?: string } | null | undefined) =>
    r ? { cache_status: r.cache_status ?? null, run: r.run ?? null, generated_at: r.generated_at ?? null, trace_id: r.trace_id ?? null } : null
  for (const [k, a] of Object.entries(args.annotations) as [AnyFormatKey, FormatAnnotation][]) {
    if (a && (a.tags.length || a.note.trim())) tagged[k] = { tags: [...a.tags] as AnnotationTag[], note: a.note.trim() }
  }
  return {
    schema: 'topicflow.explore.example/2',
    note_on_labels: NOT_GROUND_TRUTH,
    saved_at: (args.now ?? new Date()).toISOString(),
    ...scriptRef(script),
    turn_index: turn,
    assisted_speaker: assisted,
    generation_mode: 'exploration',
    context_hash: represent?.context_hash ?? suggest.context_hash ?? null,
    context: script.turns.slice(0, turn).map((t) => ({ id: t.id, speaker: t.speaker, text: t.text })),
    suggestion,
    candidates_at_turn: suggest.candidates,
    representations: reps,
    strategies: strat?.strategies ?? null,
    generation: {
      status: represent ? represent.status : suggest.status,
      error: represent?.error ?? suggest.error,
      suggest_latency_ms: suggest.latency_ms,
      represent_latency_ms: represent?.latency_ms,
      model: (represent ?? suggest).model,
      prompt_version: (represent ?? suggest).prompt_version,
      config: represent?.config ?? suggest.config ?? null,
      strategy_latency_ms: strat?.latency_ms,
      strategy_prompt_version: strat?.prompt_version,
      provenance: { suggest: prov(suggest), represent: prov(represent), strategies: prov(args.strategies) },
    },
    limitations: { ...limitationsOf(reps), ...limitationsOf(strat?.strategies) },
    annotations: tagged,
    annotation_note: (args.note ?? '').trim(),
  }
}

// ---------------------------------------------------------------- batch analysis

export interface BatchAnalysis extends ScriptRef {
  schema: 'topicflow.explore.batch/1'
  note_on_labels: string
  created_at: string
  assisted_speaker: Speaker
  generation_mode: 'exploration' | 'natural'
  settings: { eligible: EligibleRule; representations: RepsOption; turn_gap_s?: number }
  completed: boolean // false when cancelled part-way
  turns_analyzed: number
  config: GenerationConfig | null
  explore?: BatchExploreEntry[]
  natural?: BatchNaturalEntry[]
}

export function buildBatch(args: {
  script: LoadedScript
  assisted: Speaker
  mode: BatchMode
  eligible: EligibleRule
  reps: RepsOption
  gapS?: number
  completed: boolean
  explore?: BatchExploreEntry[]
  natural?: BatchNaturalEntry[]
  now?: Date
}): BatchAnalysis {
  const firstConfig = args.explore?.find((e) => e.suggest?.config)?.suggest?.config ?? null
  return {
    schema: 'topicflow.explore.batch/1',
    note_on_labels: NOT_GROUND_TRUTH,
    created_at: (args.now ?? new Date()).toISOString(),
    ...scriptRef(args.script),
    assisted_speaker: args.assisted,
    generation_mode: args.mode === 'natural' ? 'natural' : 'exploration',
    settings: { eligible: args.eligible, representations: args.reps, ...(args.mode === 'natural' ? { turn_gap_s: args.gapS } : {}) },
    completed: args.completed,
    turns_analyzed: (args.explore ?? args.natural ?? []).length,
    config: firstConfig,
    ...(args.mode === 'natural' ? { natural: args.natural ?? [] } : { explore: args.explore ?? [] }),
  }
}

/** One CSV cell: quoted, with leading = + - @ neutralized so spreadsheets never evaluate model or script text. */
export function csvCell(v: unknown): string {
  let s = v === null || v === undefined ? '' : Array.isArray(v) ? v.join(' | ') : String(v)
  if (/^[=+\-@\t\r]/.test(s)) s = `'${s}`
  return `"${s.replace(/"/g, '""')}"`
}

const EXPLORE_COLUMNS = [
  'scenario_id', 'conversation_id', 'conversation_name', 'source', 'turn', 'assisted_speaker', 'generation_mode', 'context_hash',
  'model', 'prompt_version', 'suggest_status', 'suggest_error', 'suggest_latency_ms', 'candidate_id', 'category', 'action', 'key_terms',
  'evidence_ids', 'rationale', 'represent_status', 'represent_latency_ms', 'keyword', 'short_text', 'full_sentence', 'icons', 'icon_label',
  'diagram_status', 'diagram_nodes', 'pictorial_status', 'pictorial_bubble', 'pictorial_icons', 'limitations',
] as const

const NATURAL_COLUMNS = [
  'scenario_id', 'conversation_id', 'conversation_name', 'source', 'turn', 'speaker', 'assisted_speaker', 'generation_mode',
  'decision', 'stage', 'outcome', 'suppression', 'reason', 'cue_keyword', 'cue_brief_text', 'cue_category', 'decision_latency_ms', 'error',
] as const

/** Flat CSV: one row per (turn, candidate) in exploration; one row per turn in natural mode. */
export function batchToCsv(b: BatchAnalysis): string {
  const base = { scenario_id: b.scenario_id ?? '', conversation_id: b.conversation_id, conversation_name: b.conversation_name, source: b.source,
    assisted_speaker: b.assisted_speaker, generation_mode: b.generation_mode }
  const rows: Record<string, unknown>[] = []
  if (b.natural) {
    for (const e of b.natural) {
      const d = e.decision
      rows.push({ ...base, turn: e.turn, speaker: e.speaker, decision: d?.decision, stage: d?.stage, outcome: d?.outcome, suppression: d?.suppression,
        reason: d?.reason, cue_keyword: e.cue?.keyword, cue_brief_text: e.cue?.brief_text, cue_category: e.cue?.category,
        decision_latency_ms: d?.event_to_decision_ms, error: e.error })
    }
  }
  for (const e of b.explore ?? []) {
    const s = e.suggest
    const common = { ...base, turn: e.turn, context_hash: s?.context_hash, model: s?.model, prompt_version: s?.prompt_version, suggest_status: s?.status ?? 'error',
      suggest_error: s?.error ?? e.error, suggest_latency_ms: s?.latency_ms }
    if (!s || !s.candidates.length) {
      rows.push(common)
      continue
    }
    for (const c of s.candidates) {
      const rep = e.representations.find((r) => r.candidate_id === c.id)
      const R = rep?.result?.representations
      rows.push({ ...common, candidate_id: c.id, category: c.category, action: c.action, key_terms: c.key_terms, evidence_ids: c.evidence_utterance_ids,
        rationale: c.rationale, represent_status: rep ? (rep.result?.status ?? 'error') : '', represent_latency_ms: rep?.result?.latency_ms,
        keyword: R?.keyword?.text, short_text: R?.short_text?.text, full_sentence: R?.full_sentence?.text, icons: R?.icon_only?.icons,
        icon_label: R?.icon_label?.label, diagram_status: R?.diagram?.status, diagram_nodes: R?.diagram?.nodes?.map((n) => n.label),
        pictorial_status: R?.pictorial?.status, pictorial_bubble: R?.pictorial?.bubble, pictorial_icons: R?.pictorial?.icons,
        limitations: Object.entries(limitationsOf(R)).map(([k, v]) => `${k}: ${v}`) })
    }
  }
  const cols: readonly string[] = b.natural ? NATURAL_COLUMNS : EXPLORE_COLUMNS
  return '﻿' + [cols.map(csvCell).join(','), ...rows.map((r) => cols.map((c) => csvCell(r[c])).join(','))].join('\r\n') + '\r\n'
}

function stamp(now: Date): string {
  return now.toISOString().replace(/[:.]/g, '-').slice(0, 19)
}

function safeName(name: string | undefined): string {
  return (name ?? '').replace(/[^A-Za-z0-9_-]+/g, '_').slice(0, 40) || 'examples'
}

export function exportFileName(records: ExampleRecord[], now = new Date()): string {
  return `cue-explorer_${safeName(records[0]?.scenario_id ?? records[0]?.conversation_name)}_${stamp(now)}.json`
}

export function batchFileName(b: BatchAnalysis, ext: 'json' | 'csv', now = new Date()): string {
  return `cue-batch_${safeName(b.scenario_id ?? b.conversation_name)}_${b.generation_mode}_${b.assisted_speaker}_${stamp(now)}.${ext}`
}

/** Browser download (no server round trip). */
export function download(content: string, fileName: string, type: string): void {
  const url = URL.createObjectURL(new Blob([content], { type }))
  const a = document.createElement('a')
  a.href = url
  a.download = fileName
  a.click()
  URL.revokeObjectURL(url)
}
