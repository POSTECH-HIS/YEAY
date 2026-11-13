// Pure derivations for the Live Conversation screen and Scenario Replay (no React, unit-tested).

import type { FlowState, ReplayLaneStep, ReplayStep } from '../api/client.ts'

export const FLOW_LABEL: Record<FlowState, string> = {
  warming_up: '대화 시작',
  needs_help: '대화가 잠시 멈춤',
  flowing: '대화가 잘 이어지는 중',
  steady: '대화 중',
}

export const CONNECTION_LABEL: Record<string, string> = {
  exact: '직접 일치',
  shared_entity: '같은 대상',
  semantic: '관련 주제',
  thematic_bridge: '주제 다리',
}

export const EXCLUDED_LABEL: Record<string, string> = {
  low_confidence: '근거 약함',
  topic_shifted: '주제 전환',
  previous_topic: '지난 주제',
  not_in_top_links: '순위 밖',
}

export function triggerLabel(trigger: string | null): string {
  if (!trigger) return '—'
  const held: Record<string, string> = {
    too_short: '대기: 발화 부족',
    no_new_content: '유지: 새 내용 없음',
    no_new_turns: '유지',
  }
  const ran: Record<string, string> = {
    first: '첫 추천',
    question: '질문 감지',
    new_interest_link: '관심사 연결 변화',
    new_content: '새 내용',
    max_gap: '주기 갱신',
    forced: '수동 갱신',
    every_turn: '매 발화',
  }
  if (trigger.startsWith('held:')) return held[trigger.slice(5)] ?? `유지: ${trigger.slice(5)}`
  return ran[trigger] ?? trigger
}

/** How loudly the Live screen shows the current suggestions (docs/YEAY_DESIGN.md §7, D33).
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

export interface LaneSummary {
  rounds: number
  held: number
  errors: number
  personalCards: number
  distinctTopics: number
  medianLatencyMs: number | null
}

export function laneRows(steps: ReplayStep[], laneId: string): ReplayLaneStep[] {
  return steps.flatMap((s) => s.lanes.filter((l) => l.lane_id === laneId))
}

export function median(xs: number[]): number | null {
  if (!xs.length) return null
  const s = [...xs].sort((a, b) => a - b)
  const m = Math.floor(s.length / 2)
  return s.length % 2 ? s[m] : Math.round((s[m - 1] + s[m]) / 2)
}

export function summarizeLane(steps: ReplayStep[], laneId: string): LaneSummary {
  const rows = laneRows(steps, laneId)
  const ran = rows.filter((r) => r.ran)
  const shown = new Set<string>()
  let personal = 0
  for (const r of ran) {
    for (const s of r.suggestions) {
      if (!shown.has(s.topic) && s.source === 'youtube') personal++
      shown.add(s.topic)
    }
  }
  return {
    rounds: ran.length,
    held: rows.filter((r) => r.held).length,
    errors: ran.filter((r) => r.status === 'error').length,
    personalCards: personal,
    distinctTopics: shown.size,
    medianLatencyMs: median(ran.map((r) => r.latency_ms).filter((x): x is number => x !== null)),
  }
}

/** Rows to show for one lane: only turns where something changed (a round ran), plus the last turn. */
export function changedRows(steps: ReplayStep[], laneId: string): { step: ReplayStep; lane: ReplayLaneStep }[] {
  const out: { step: ReplayStep; lane: ReplayLaneStep }[] = []
  steps.forEach((step, n) => {
    const lane = step.lanes.find((l) => l.lane_id === laneId)
    if (lane && (lane.ran || n === steps.length - 1)) out.push({ step, lane })
  })
  return out
}

/** Exports one finished run as JSON text (researcher action, browser-side only). */
export function exportRun(run: unknown): string {
  return JSON.stringify({ exported_at: new Date().toISOString(), note: 'TopicFlow Scenario Replay (real pipeline; synthetic sample personas)', run }, null, 1)
}
