// How the phone shows the current suggestions (pure, unit-tested).

import type { FlowState } from '../api/client.ts'

export const FLOW_LABEL: Record<FlowState, string> = {
  warming_up: '대화 시작',
  needs_help: '대화가 잠시 멈춤',
  flowing: '대화가 잘 이어지는 중',
  steady: '대화 중',
}

/** How loudly the phone shows the current suggestions: quiet while the conversation flows, highlighted in a lull.
 *  A silence gap in live audio counts as a lull even if the last turns looked lively. */
export type Presentation = 'empty' | 'quiet' | 'normal' | 'highlight'
export const SILENCE_LULL_MS = 6000

export function presentation(flow: FlowState | undefined, suggestionCount: number, silenceMs: number | null): Presentation {
  if (suggestionCount === 0) return 'empty'
  if (silenceMs !== null && silenceMs >= SILENCE_LULL_MS) return 'highlight'
  if (flow === 'needs_help') return 'highlight'
  if (flow === 'flowing') return 'quiet'
  return 'normal'
}
