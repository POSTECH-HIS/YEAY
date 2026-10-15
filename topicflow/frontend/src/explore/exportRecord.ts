// Explorer examples for qualitative analysis: one record per (script, turn, assisted speaker, suggestion), with
// the context the model saw, all representations, generation status/limitations and researcher annotations.
// Exported as a local JSON download only (nothing is stored on the server; keep exports out of git).

import type { AnnotationTag, Candidate, FormatAnnotation, FormatKey, LoadedScript, RepresentResult, Speaker, SuggestResult } from './types.ts'

export interface ExampleRecord {
  schema: 'topicflow.explore.example/1'
  saved_at: string
  conversation_id: string
  conversation_name: string
  turn_index: number
  assisted_speaker: Speaker
  context: { id: string; speaker: Speaker; text: string }[] // only turns up to turn_index (what the model saw)
  suggestion: Candidate
  candidates_at_turn: Candidate[]
  representations: RepresentResult['representations'] | null
  generation: { status: string; error?: string; suggest_latency_ms?: number; represent_latency_ms?: number; model: string; prompt_version: string }
  limitations: Partial<Record<FormatKey, string>>
  annotations: Partial<Record<FormatKey, FormatAnnotation>>
  annotation_note: string
}

export function buildRecord(args: {
  script: LoadedScript
  turn: number
  assisted: Speaker
  suggest: SuggestResult
  suggestion: Candidate
  represent: RepresentResult | null
  annotations: Partial<Record<FormatKey, FormatAnnotation>>
  note?: string
  now?: Date
}): ExampleRecord {
  const { script, turn, assisted, suggest, suggestion, represent } = args
  const reps = represent?.representations ?? null
  const limitations: Partial<Record<FormatKey, string>> = {}
  if (reps) {
    for (const [k, v] of Object.entries(reps) as [FormatKey, { status: string; error?: string | null; model_limitation?: string }][]) {
      const parts = [v.status !== 'ok' ? v.status : '', v.error ?? '', v.model_limitation ?? ''].filter(Boolean)
      if (parts.length) limitations[k] = parts.join(' · ')
    }
  }
  const tagged: Partial<Record<FormatKey, FormatAnnotation>> = {}
  for (const [k, a] of Object.entries(args.annotations) as [FormatKey, FormatAnnotation][]) {
    if (a && (a.tags.length || a.note.trim())) tagged[k] = { tags: [...a.tags] as AnnotationTag[], note: a.note.trim() }
  }
  return {
    schema: 'topicflow.explore.example/1',
    saved_at: (args.now ?? new Date()).toISOString(),
    conversation_id: script.id,
    conversation_name: script.name,
    turn_index: turn,
    assisted_speaker: assisted,
    context: script.turns.slice(0, turn).map((t) => ({ id: t.id, speaker: t.speaker, text: t.text })),
    suggestion,
    candidates_at_turn: suggest.candidates,
    representations: reps,
    generation: {
      status: represent ? represent.status : suggest.status,
      error: represent?.error ?? suggest.error,
      suggest_latency_ms: suggest.latency_ms,
      represent_latency_ms: represent?.latency_ms,
      model: (represent ?? suggest).model,
      prompt_version: (represent ?? suggest).prompt_version,
    },
    limitations,
    annotations: tagged,
    annotation_note: (args.note ?? '').trim(),
  }
}

export function exportFileName(records: ExampleRecord[], now = new Date()): string {
  const stamp = now.toISOString().replace(/[:.]/g, '-').slice(0, 19)
  const name = records[0]?.conversation_name.replace(/[^A-Za-z0-9_-]+/g, '_').slice(0, 40) || 'examples'
  return `cue-explorer_${name}_${stamp}.json`
}
