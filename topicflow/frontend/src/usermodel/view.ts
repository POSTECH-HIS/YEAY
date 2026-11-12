// Pure view derivations for the User Model screen and the recommendation panel (no React, unit-tested).

import type { Category, Condition, Engagement, Personalization, SourceType, UserInterest } from '../api/client.ts'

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
  search_history: '검색 기록',
  user_provided: '직접 입력',
}

export const CONDITION_LABEL: Record<Condition, string> = {
  context_only: '대화만',
  youtube_only: 'YouTube만',
  context_youtube: '대화+YouTube',
}

export const CONDITION_HINT: Record<Condition, string> = {
  context_only: '조건 1: 현재 대화 맥락만 사용',
  youtube_only: '조건 2: 대화 내용 없이 YouTube 관심사만 사용',
  context_youtube: '조건 3: 대화와 연결되는 YouTube 관심사만 함께 사용',
}

export const PERSONALIZATION_LABEL: Record<Personalization, string> = {
  used: '대화와 연결된 관심사 사용',
  no_profile: '사용자 모델 없음 → 대화만 사용',
  no_relevant_interest: '연결되는 관심사 없음 → 대화만 사용',
  insufficient_data: '쓸 만한 관심사 부족 → 대화만 사용',
  not_applicable: '관심사 사용 안 함',
}

export const TRANSITION_LABEL: Record<string, string> = {
  start: '시작',
  continue: '이어짐',
  shift: '전환',
  return: '복귀',
  unknown: '',
}

export type ConfidenceBand = 'high' | 'medium' | 'low'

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
