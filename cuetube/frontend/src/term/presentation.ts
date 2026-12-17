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

/** The phone's "알림만" display: why the hidden suggestions deserve a notice now, or null (stay hidden). A card built on an
 *  interest both people share, or a lull with cards waiting (midterm feedback 2026-12-14: "only notify when common
 *  ground turns up"). */
export type NoticeReason = 'common' | 'lull'

export function noticeReason(cards: { common: boolean }[], mode: Presentation): NoticeReason | null {
  if (cards.some((c) => c.common)) return 'common'
  if (mode === 'highlight') return 'lull'
  return null
}

export const NOTICE_TEXT: Record<NoticeReason, string> = {
  common: bi('두 사람의 공통 관심사가 대화에 나왔어요', 'Something you both like just came up'),
  lull: bi('이야깃거리가 준비됐어요', 'A topic is ready'),
}

export function presentation(flow: FlowState | undefined, suggestionCount: number, silenceMs: number | null): Presentation {
  if (suggestionCount === 0) return 'empty'
  if (silenceMs !== null && silenceMs >= SILENCE_LULL_MS) return 'highlight'
  if (flow === 'needs_help') return 'highlight'
  if (flow === 'flowing') return 'quiet'
  return 'normal'
}
