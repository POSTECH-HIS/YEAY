// Pure replay helpers (tested): which turns a step may use, and how Natural Mode reaches a cursor position.

import type { DecisionRecord } from '../voice/cueModel.ts'
import type { ScriptTurn, Speaker } from './types.ts'

/** What Natural Mode records about a displayed cue (the participant-facing parts). */
export interface NaturalCue {
  keyword: string
  brief_text: string
  category: string
}

/** Response of POST /api/cue/sessions/{id}/utterances with `wait: true` (fields Natural Mode reads). */
export interface CueUtteranceResponse {
  decision: DecisionRecord | null
  current_cue: NaturalCue | null
}

/** The cue the engine displayed for this utterance, or null (no decision, or a cue that was not displayed). */
export function naturalCueOf(r: CueUtteranceResponse): NaturalCue | null {
  return r.decision?.outcome === 'displayed' && r.current_cue
    ? { keyword: r.current_cue.keyword, brief_text: r.current_cue.brief_text, category: r.current_cue.category }
    : null
}

/**
 * Natural Mode feeds the unchanged Cue Engine one turn at a time. Going back cannot "un-feed" the engine, so the
 * session is reset and replayed from turn 1: the state at turn N is always rebuilt from turns 1..N only.
 */
export function naturalPlan(fed: number, target: number): { reset: boolean; feed: number[] } {
  const reset = target < fed
  const from = reset ? 0 : fed
  const feed: number[] = []
  for (let i = from; i < target; i++) feed.push(i + 1)
  return { reset, feed }
}

/** The only turns any request for `turn` may carry (1-based, inclusive). */
export function visibleTurns(turns: ScriptTurn[], turn: number): ScriptTurn[] {
  return turns.slice(0, Math.max(0, Math.min(turn, turns.length)))
}

export type EligibleRule = 'partner_turns' | 'all_turns'

/**
 * Turns at which batch exploration asks for suggestions. `partner_turns`: right after the partner spoke (the
 * moment the assisted person would answer). The first turn is skipped (no context yet).
 */
export function eligibleTurns(turns: ScriptTurn[], assisted: Speaker, rule: EligibleRule, minTurn = 2): number[] {
  return turns.filter((t) => t.index >= minTurn && (rule === 'all_turns' || t.speaker !== assisted)).map((t) => t.index)
}
