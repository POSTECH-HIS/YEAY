// Research export of one replay run (Fresh Inference or cached replay): reproducibility fields per turn — run id,
// scenario, script checksum, input range, model + prompt versions + parameters, timestamps, latencies, cache status,
// the underlying suggestion, its representations / strategies, evidence ids, validation outcomes and the executed
// stages. Built in the browser and downloaded only on request (never stored on the server, never uploaded). Contains
// conversation text up to the last revealed turn (keep exports out of git). Full prompts are added only when asked.

import type { LoadedScript, RepresentResult, Speaker, StrategyResult, SuggestResult, FullTrace, Provenance, GenerationConfig } from './types.ts'
import type { RunState, StepRecord } from './runner.ts'
import { TAXONOMY_VERSION } from './taxonomy.ts'

export interface TurnResults {
  suggest?: (Provenance & { status: string; candidates: SuggestResult['candidates']; context_ids?: string[]; latency_ms?: number; config?: unknown; prompt_version?: string; model?: string; context_hash?: string; dropped?: unknown; error?: string; condition?: string }) | null
  selected?: SuggestResult['candidates'][number] | null
  represent?: RepresentResult | null
  strategies?: StrategyResult | null
  state?: (Provenance & { turn: number; events: unknown[]; update: { source: string; latency_ms?: number; trace_id?: string; generated_at?: string; dropped?: unknown[] } }) | null
}

function validation(r: RepresentResult | StrategyResult | null | undefined) {
  if (!r || r.status !== 'ok') return null
  const formats = 'representations' in r ? r.representations : (r as StrategyResult).strategies
  return Object.fromEntries(Object.entries(formats).map(([k, v]) => {
    const f = v as { status: string; error?: string | null; warnings?: string[]; topic_kept?: boolean | null; action_kept?: boolean | null }
    return [k, { status: f.status, error: f.error ?? null, warnings: f.warnings ?? [], topic_kept: f.topic_kept ?? null, action_kept: f.action_kept ?? null }]
  }))
}

function prov(r: Provenance & { latency_ms?: number; prompt_version?: string; status?: string; error?: string } | null | undefined) {
  if (!r) return null
  return { status: r.status ?? null, error: r.error ?? null, cache_status: r.cache_status ?? null, run: r.run ?? null, generated_at: r.generated_at ?? null,
           latency_ms: r.latency_ms ?? null, prompt_version: r.prompt_version ?? null, trace_id: r.trace_id ?? null,
           stages: r.trace?.stages.map((s) => ({ stage: s.stage, status: s.status, ms: s.ms })) ?? [] }
}

export interface RunExport {
  schema: 'topicflow.explore.run/1'
  note: string
  exported_at: string
  taxonomy_version: string
  explorer: 'cue' | 'evolution'
  run_id: string | null
  mode: 'fresh' | 'cached'
  scenario_id: string | null
  script_name: string
  script_checksum: string // hash of the parsed turns (same dialogue = same id, whatever the source)
  scenario_file_checksum: string | null
  assisted_speaker: Speaker
  revealed_turns: number
  total_turns: number
  pacing: { mode: string; gap_s: number; delay_policy: string }
  model: string | null
  config: GenerationConfig | Record<string, unknown> | null
  conversation: { id: string; speaker: Speaker; text: string }[]
  turns: Record<string, unknown>[]
  traces?: Record<string, FullTrace>
}

export function buildRunExport(args: {
  explorer: 'cue' | 'evolution'
  script: LoadedScript
  scenarioChecksum?: string | null
  assisted: Speaker
  run: RunState
  mode: 'fresh' | 'cached'
  results: ReadonlyMap<number, TurnResults>
  traces?: Record<string, FullTrace>
  exportedAt?: string
}): RunExport {
  const { script, run, results } = args
  const revealed = run.turn
  const anyResult = [...results.values()].map((r) => r.suggest ?? r.represent ?? r.strategies).find(Boolean) as { model?: string; config?: GenerationConfig } | undefined
  const stepOf = new Map<number, StepRecord>(run.steps.map((s) => [s.turn, s]))
  const turns = [...results.entries()].filter(([t]) => t <= revealed || args.mode === 'cached').sort(([a], [b]) => a - b).map(([t, r]) => {
    const ctx = r.suggest?.context_ids ?? r.represent?.context_ids ?? []
    const step = stepOf.get(t)
    return {
      turn_index: t,
      speaker: script.turns[t - 1]?.speaker ?? null,
      input_range: ctx.length ? [ctx[0], ctx[ctx.length - 1]] : [`t1`, `t${t}`],
      context_hash: r.suggest?.context_hash ?? null,
      state_update: r.state ? { source: r.state.update.source, latency_ms: r.state.update.latency_ms ?? null, trace_id: r.state.update.trace_id ?? null,
                                generated_at: r.state.update.generated_at ?? null, events: r.state.events, dropped: r.state.update.dropped ?? [] } : null,
      suggestion_generation: prov(r.suggest) && { ...prov(r.suggest), condition: r.suggest?.condition ?? null, candidates: r.suggest?.candidates ?? [], dropped: r.suggest?.dropped ?? [] },
      selected_suggestion: r.selected ?? null,
      evidence_utterance_ids: r.selected?.evidence_utterance_ids ?? [],
      representation_generation: prov(r.represent),
      representations: r.represent?.status === 'ok' ? r.represent.representations : null,
      representation_validation: validation(r.represent),
      strategy_generation: prov(r.strategies),
      strategies: r.strategies?.status === 'ok' ? r.strategies.strategies : null,
      strategy_validation: validation(r.strategies),
      same_suggestion_across_formats: r.represent && r.strategies && r.represent.status === 'ok' && r.strategies.status === 'ok'
        ? JSON.stringify(r.represent.suggestion) === JSON.stringify(r.strategies.suggestion) : null,
      step: step ? { status: step.status, started_at: step.started_at, finished_at: step.finished_at ?? null, wall_ms: step.wall_ms ?? null, error: step.error ?? null, stages: step.stages } : null,
    }
  })
  return {
    schema: 'topicflow.explore.run/1',
    note: 'LLM-generated outputs for exploration; not ground-truth labels or recommendations. Contains conversation text: keep out of git.',
    exported_at: args.exportedAt ?? new Date().toISOString(),
    taxonomy_version: TAXONOMY_VERSION,
    explorer: args.explorer,
    run_id: run.runId,
    mode: args.mode,
    scenario_id: script.scenario_id ?? null,
    script_name: script.title || script.name,
    script_checksum: script.id,
    scenario_file_checksum: args.scenarioChecksum ?? null,
    assisted_speaker: args.assisted,
    revealed_turns: revealed,
    total_turns: script.turns.length,
    pacing: { mode: run.pacing, gap_s: run.gapS, delay_policy: 'next utterance only after the current step finishes; interval starts at step end' },
    model: anyResult?.model ?? null,
    config: anyResult?.config ?? null,
    conversation: script.turns.slice(0, revealed).map((t) => ({ id: t.id, speaker: t.speaker, text: t.text })),
    turns,
    ...(args.traces ? { traces: args.traces } : {}),
  }
}

/** Trace ids of everything generated in these results (to attach full prompts on request). */
export function traceIds(results: ReadonlyMap<number, TurnResults>): string[] {
  const ids = new Set<string>()
  for (const r of results.values()) {
    for (const x of [r.suggest, r.represent, r.strategies]) if (x?.trace_id) ids.add(x.trace_id)
    if (r.state?.update.trace_id) ids.add(r.state.update.trace_id)
  }
  return [...ids]
}

export function runFileName(e: RunExport, now = new Date()): string {
  const safe = (s: string | null) => (s ?? '').replace(/[^A-Za-z0-9_-]+/g, '_').slice(0, 40) || 'script'
  return `${e.explorer}-run_${safe(e.scenario_id ?? e.script_name)}_${e.mode}_${safe(e.run_id ?? 'cached')}_${now.toISOString().replace(/[:.]/g, '-').slice(0, 19)}.json`
}
