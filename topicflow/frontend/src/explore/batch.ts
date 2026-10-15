// Batch exploration ("Analyze Scenario"): offline, researcher-started runs over a whole script. Strictly one
// request at a time (the local GPU serves one LLM call at a time; the server also serializes), cancellable
// between and during steps. Not real-time assistance: nothing here is shown to a participant.

import type { Candidate, RepresentResult, Speaker, SuggestResult } from './types.ts'
import type { DecisionRecord } from '../voice/cueModel.ts'

export type BatchMode = 'explore' | 'natural'
export type RepsOption = 'none' | 'first' | 'all'

export interface BatchExploreEntry {
  turn: number
  suggest: SuggestResult | null
  representations: { candidate_id: string; result: RepresentResult | null; error?: string }[]
  error?: string
}

export interface BatchNaturalEntry {
  turn: number
  speaker: Speaker
  decision: DecisionRecord | null
  cue: { keyword: string; brief_text: string; category: string } | null
  error?: string
}

export interface BatchProgress {
  done: number
  total: number
  current?: number
}

export class Cancelled extends Error {
  constructor() {
    super('cancelled')
  }
}

/**
 * Runs `step` for every item, strictly sequentially. Stops at the first check after `signal` aborts and
 * resolves with what was finished (`cancelled: true`). A step error is recorded by the step itself; an
 * unexpected throw ends the run.
 */
export async function runSequential<I, R>(
  items: I[],
  step: (item: I, signal: AbortSignal) => Promise<R>,
  opts: { signal: AbortSignal; onResult?: (r: R, progress: BatchProgress) => void; onStart?: (item: I, progress: BatchProgress) => void },
): Promise<{ results: R[]; cancelled: boolean }> {
  const results: R[] = []
  for (const item of items) {
    if (opts.signal.aborted) return { results, cancelled: true }
    opts.onStart?.(item, { done: results.length, total: items.length })
    let r: R
    try {
      r = await step(item, opts.signal)
    } catch (e) {
      if (opts.signal.aborted || e instanceof Cancelled || (e as Error).name === 'AbortError') return { results, cancelled: true }
      throw e
    }
    results.push(r)
    opts.onResult?.(r, { done: results.length, total: items.length })
  }
  return { results, cancelled: opts.signal.aborted }
}

/** Which candidates of one suggestion result get representations. */
export function candidatesToRepresent(s: SuggestResult | null, reps: RepsOption): Candidate[] {
  if (!s || s.status !== 'ok' || reps === 'none') return []
  return reps === 'first' ? s.candidates.slice(0, 1) : s.candidates
}
