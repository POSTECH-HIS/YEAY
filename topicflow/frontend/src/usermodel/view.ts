// Pure view derivations for the User Model screen and the recommendation panel (no React, unit-tested).

import type { Category, ConfidenceLabel, Engagement, EvidenceKind, SourceType, UserInterest } from '../api/client.ts'

export const CATEGORY_ORDER: Category[] = ['hobbies_activities', 'entertainment_media', 'learning', 'cultural', 'lifestyle']

export const CATEGORY_LABEL: Record<Category, string> = {
  hobbies_activities: '취미·활동',
  entertainment_media: '엔터테인먼트·미디어',
  learning: '학습',
  cultural: '문화적 취향',
  lifestyle: '라이프스타일',
}

export const CATEGORY_HINT: Record<Category, string> = {
  hobbies_activities: '관련 영상을 본다고 직접 한다는 뜻은 아니에요.',
  entertainment_media: '즐겨 보는 콘텐츠·작품·장르',
  learning: '학습 영상 시청이 전문성을 뜻하지는 않아요.',
  cultural: '콘텐츠 취향이며 국적·정체성과는 무관해요.',
  lifestyle: '생활 관련 관심이며 실제 생활 습관을 단정하지 않아요.',
}

export const ENGAGEMENT_LABEL: Record<Engagement, string> = {
  content_consumption: '콘텐츠 소비',
  learning_exploration: '학습·탐색',
  activity_interest: '활동에 대한 관심',
  confirmed_participation: '직접 참여 (내가 확인)',
  unknown: '알 수 없음',
}

export const SOURCE_LABEL: Record<SourceType, string> = {
  subscription: '구독',
  liked_video: '좋아요',
  playlist_item: '재생목록',
  watch_history: '시청 기록',
  music_history: 'YouTube Music',
  search_history: '검색 기록',
  user_provided: '직접 입력',
}

export type ConfidenceBand = 'high' | 'medium' | 'low'

export const EVIDENCE_KIND_LABEL: Record<EvidenceKind, string> = {
  channel: '자주 본 채널',
  video: '본 영상',
  artist: '자주 들은 아티스트',
  liked: '좋아요',
  saved: '내 재생목록',
  subscription: '구독 채널',
}

/** Interest-profiler label (low / medium / high from how often and how strongly it was supported). Shown as a word:
 *  the value behind it is a ranking value, not a probability. */
export const LABEL_TEXT: Record<ConfidenceLabel, string> = { high: '근거 많음', medium: '근거 보통', low: '근거 적음' }

/** Band shown for an interest: its profiler label when it has one (raised to high once the person confirmed it). */
export function interestBand(i: UserInterest, min: number): ConfidenceBand {
  if (i.confidence_label) return i.user_confirmed ? 'high' : i.confidence < min ? 'low' : i.confidence_label
  return confidenceBand(i.confidence, min)
}

/** Display band; `min` is the server's threshold below which an interest is not used for recommendations. */
export function confidenceBand(confidence: number, min: number): ConfidenceBand {
  if (confidence >= 0.65) return 'high'
  if (confidence >= min) return 'medium'
  return 'low'
}

export const BAND_LABEL: Record<ConfidenceBand, string> = { high: '높음', medium: '보통', low: '낮음 (추천에 사용 안 함)' }

/** Interests grouped by category (multi-label: an interest appears under each of its categories), each group
 *  sorted by confidence, active first. Empty categories are kept so the five-way structure stays visible. */
export function groupByCategory(interests: UserInterest[]): { category: Category; items: UserInterest[] }[] {
  return CATEGORY_ORDER.map((category) => ({
    category,
    items: interests
      .filter((i) => i.categories.includes(category))
      .sort((a, b) => Number(a.status === 'disabled') - Number(b.status === 'disabled') || b.confidence - a.confidence),
  }))
}

/** Whether the recommender may use this interest (mirrors backend retrieval rules). */
export function usable(i: UserInterest, min: number): boolean {
  return i.status === 'active' && i.confidence >= min
}

export function evidenceSummary(i: UserInterest): string {
  if (i.support_days != null) {
    const parts = Object.entries(i.evidence_sources)
      .filter(([, n]) => (n ?? 0) > 0)
      .map(([k, n]) => `${SOURCE_LABEL[k as SourceType]} ${n}`)
    return [`근거 ${i.evidence_count}개`, `관찰 ${i.support_days}일`, parts.length ? `(${parts.join(', ')})` : null].filter(Boolean).join(' · ')
  }
  const parts = Object.entries(i.evidence_sources)
    .filter(([, n]) => (n ?? 0) > 0)
    .map(([k, n]) => `${SOURCE_LABEL[k as SourceType]} ${n}`)
  const channels = i.confidence_breakdown?.distinct_channels ?? 0
  return [`근거 ${i.evidence_count}개`, channels ? `채널 ${channels}곳` : null, parts.length ? `(${parts.join(', ')})` : null]
    .filter(Boolean)
    .join(' · ')
}

export function recencyLabel(days: number | null): string {
  if (days == null) return '날짜 없음'
  if (days <= 30) return '최근'
  if (days <= 180) return `${Math.round(days / 30)}개월 전`
  return `${(days / 365).toFixed(1)}년 전 (오래됨)`
}

/** Short topic trail for the conversation panel: oldest → newest, at most `n`, with the transition into each. */
export function topicTrail(history: { topic: string; from_turn: number }[], n = 4): { topic: string; turn: number }[] {
  return history.slice(-n).map((h) => ({ topic: h.topic, turn: h.from_turn }))
}

// ---- profile workspace (2026-11-18 redesign) ----

/** One of five states the person sees per interest. hidden = 숨기기 (status disabled), checked before the answer. */
export type InterestState = 'unanswered' | 'confirmed' | 'unsure' | 'rejected' | 'hidden'

export const STATE_LABEL: Record<InterestState, string> = {
  unanswered: '미확인', confirmed: '맞아요', unsure: '잘 모르겠어요', rejected: '아니에요', hidden: '숨김',
}
export const STATE_ORDER: InterestState[] = ['unanswered', 'confirmed', 'unsure', 'rejected', 'hidden']

export function interestState(i: UserInterest): InterestState {
  if (i.status === 'disabled') return 'hidden'
  return i.validation ?? 'unanswered'
}

/** Whether recommendations may use it now (mirrors the server: not rejected, not hidden, value >= threshold). */
export function usableNow(i: UserInterest, min: number): boolean {
  const s = interestState(i)
  return s !== 'rejected' && s !== 'hidden' && i.confidence >= min
}

export function stateCounts(interests: UserInterest[]): Record<InterestState, number> {
  const out: Record<InterestState, number> = { unanswered: 0, confirmed: 0, unsure: 0, rejected: 0, hidden: 0 }
  for (const i of interests) out[interestState(i)] += 1
  return out
}

/** 1..3 filled dots for the evidence label (legacy interests: from the value). */
export function strengthDots(i: UserInterest): number {
  const label = i.confidence_label ?? (i.confidence >= 0.65 ? 'high' : i.confidence >= 0.35 ? 'medium' : 'low')
  return label === 'high' ? 3 : label === 'medium' ? 2 : 1
}

const FLAG_TEXT: Record<string, string> = {
  thin: '본 날이 적어요(3일 미만)',
  single_source: '한 채널에서만 나왔어요',
  concentrated: '한 기록이 근거의 대부분이에요',
}

/** Plain-language reasons behind the label, from the server's quality facts (no numbers dressed as probabilities). */
export function strengthReasons(i: UserInterest): string[] {
  const q = i.quality as { sources?: number; support_days?: number; top_share?: number; flags?: string[]; label_before?: string } | undefined
  if (!q || q.sources == null) return []
  const out = [`출처 ${q.sources}곳 · 본 날 ${q.support_days}일`]
  if (q.top_share != null && q.top_share < 1) out.push(`가장 큰 기록이 ${Math.round(q.top_share * 100)}%`)
  for (const f of q.flags ?? []) if (FLAG_TEXT[f]) out.push(FLAG_TEXT[f])
  if (q.label_before && i.confidence_label && q.label_before !== i.confidence_label) out.push('근거에 맞춰 등급을 낮췄어요')
  return out
}

/** The profiler's coverage warnings (fixed English formats, app/profiler/filtering.py) in Korean. */
export function coverageText(w: string): string {
  let m = /^history starts (\S+), after study start (\S+)$/.exec(w)
  if (m) return `기록이 ${m[1]}부터 있어요 (분석 기간 시작 ${m[2]})`
  m = /^history ends (\S+), before study end (\S+)$/.exec(w)
  if (m) return `기록이 ${m[1]}에서 끝나요 (분석 기간 끝 ${m[2]})`
  if (w === 'no events in file') return '파일에 기록이 없어요'
  return w
}
