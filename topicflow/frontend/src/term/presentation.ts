// How the phone shows the current suggestions (pure, unit-tested).

import { bi } from '../i18n.ts'
import type { FlowState } from '../api/client.ts'

export const FLOW_LABEL: Record<FlowState, string> = {
  warming_up: bi('대화 시작', 'Warming up'),
  needs_help: bi('대화가 잠시 멈춤', 'Lull'),
  flowing: bi('대화가 잘 이어지는 중', 'Flowing'),
  steady: bi('대화 중', 'Talking'),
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
