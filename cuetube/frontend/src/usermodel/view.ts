// Pure view derivations for the User Model screen and the recommendation panel (no React, unit-tested).

import type { Category, ConfidenceLabel, Engagement, EvidenceKind, SourceType, UserInterest } from '../api/client.ts'
import { bi, koOf, parts } from '../i18n.ts'

const enOf = (s: string) => parts(s).en || parts(s).ko

export const CATEGORY_ORDER: Category[] = ['hobbies_activities', 'entertainment_media', 'learning', 'cultural', 'lifestyle']

export const CATEGORY_LABEL: Record<Category, string> = {
  hobbies_activities: bi('취미·활동', 'Hobbies & activities'),
  entertainment_media: bi('엔터테인먼트·미디어', 'Entertainment & media'),
  learning: bi('학습', 'Learning'),
  cultural: bi('문화적 취향', 'Cultural affinities'),
  lifestyle: bi('라이프스타일', 'Lifestyle'),
}

export const CATEGORY_HINT: Record<Category, string> = {
  hobbies_activities: bi('관련 영상을 본다고 직접 한다는 뜻은 아니에요.', 'Watching videos about it doesn\'t mean doing it.'),
  entertainment_media: bi('즐겨 보는 콘텐츠·작품·장르', 'Content, works and genres they enjoy'),
  learning: bi('학습 영상 시청이 전문성을 뜻하지는 않아요.', 'Watching to learn doesn\'t mean expertise.'),
  cultural: bi('콘텐츠 취향이며 국적·정체성과는 무관해요.', 'A taste in content, not nationality or identity.'),
  lifestyle: bi('생활 관련 관심이며 실제 생활 습관을 단정하지 않아요.', 'An interest in everyday topics, not a claim about real habits.'),
}

export const ENGAGEMENT_LABEL: Record<Engagement, string> = {
  content_consumption: bi('콘텐츠 소비', 'Watches content'),
  learning_exploration: bi('학습·탐색', 'Learning & exploring'),
  activity_interest: bi('활동에 대한 관심', 'Interested in the activity'),
  confirmed_participation: bi('직접 참여 (내가 확인)', 'Does it (confirmed by person)'),
  unknown: bi('알 수 없음', 'Unknown'),
}

export const SOURCE_LABEL: Record<SourceType, string> = {
  subscription: bi('구독', 'Subscriptions'),
  liked_video: bi('좋아요', 'Likes'),
  playlist_item: bi('재생목록', 'Playlists'),
  watch_history: bi('시청 기록', 'Watch history'),
  music_history: 'YouTube Music',
  search_history: bi('검색 기록', 'Search history'),
  user_provided: bi('직접 입력', 'Added by hand'),
}

export const EVIDENCE_KIND_LABEL: Record<EvidenceKind, string> = {
  channel: bi('자주 본 채널', 'Channel watched often'),
  video: bi('본 영상', 'Video watched'),
  artist: bi('자주 들은 아티스트', 'Artist played often'),
  liked: bi('좋아요', 'Liked'),
  saved: bi('내 재생목록', 'My playlist'),
  subscription: bi('구독 채널', 'Subscribed channel'),
}

/** Interest-profiler label (low / medium / high from how often and how strongly it was supported). Shown as a word:
 *  the value behind it is a ranking value, not a probability. */
export const LABEL_TEXT: Record<ConfidenceLabel, string> = {
  high: bi('근거 많음', 'Strong evidence'), medium: bi('근거 보통', 'Moderate evidence'), low: bi('근거 적음', 'Thin evidence'),
}

/** Evidence in counts only (never titles): profiler interests show their observed days, older ones their channels. */
export function evidenceSummary(i: UserInterest): string {
  const sources = Object.entries(i.evidence_sources).filter(([, n]) => (n ?? 0) > 0)
  const channels = i.confidence_breakdown?.distinct_channels ?? 0
  const line = (lang: 'ko' | 'en') => {
    const label = (k: string) => (lang === 'ko' ? koOf : enOf)(SOURCE_LABEL[k as SourceType])
    const list = sources.map(([k, n]) => `${label(k)} ${n}`)
    const spread = i.support_days != null ? (lang === 'ko' ? `관찰 ${i.support_days}일` : `seen on ${i.support_days} days`)
      : channels ? (lang === 'ko' ? `채널 ${channels}곳` : `${channels} channels`) : null
    const count = lang === 'ko' ? `근거 ${i.evidence_count}개` : `${i.evidence_count} records`
    return [count, spread, list.length ? `(${list.join(', ')})` : null].filter(Boolean).join(' · ')
  }
  return bi(line('ko'), line('en'))
}

// ---- profile workspace (2026-11-18 redesign) ----

/** One of five states the person sees per interest. hidden = 숨기기 (status disabled), checked before the answer. */
export type InterestState = 'unanswered' | 'confirmed' | 'unsure' | 'rejected' | 'hidden'

export const STATE_LABEL: Record<InterestState, string> = {
  unanswered: bi('미확인', 'Unanswered'), confirmed: bi('맞아요', "That's me"), unsure: bi('잘 모르겠어요', 'Not sure'),
  rejected: bi('아니에요', 'Not me'), hidden: bi('숨김', 'Hidden'),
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
  thin: bi('본 날이 적어요(3일 미만)', 'Seen on few days (under 3)'),
  single_source: bi('한 채널에서만 나왔어요', 'Comes from a single channel'),
  concentrated: bi('한 기록이 근거의 대부분이에요', 'One record is most of the evidence'),
}

/** Plain-language reasons behind the label, from the server's quality facts (no numbers dressed as probabilities). */
export function strengthReasons(i: UserInterest): string[] {
  const q = i.quality as { sources?: number; support_days?: number; top_share?: number; flags?: string[]; label_before?: string } | undefined
  if (!q || q.sources == null) return []
  const out = [bi(`출처 ${q.sources}곳 · 본 날 ${q.support_days}일`, `${q.sources} sources · seen on ${q.support_days} days`)]
  if (q.top_share != null && q.top_share < 1) out.push(bi(`가장 큰 기록이 ${Math.round(q.top_share * 100)}%`, `Largest record is ${Math.round(q.top_share * 100)}%`))
  for (const f of q.flags ?? []) if (FLAG_TEXT[f]) out.push(FLAG_TEXT[f])
  if (q.label_before && i.confidence_label && q.label_before !== i.confidence_label) out.push(bi('근거에 맞춰 등급을 낮췄어요', 'Label lowered to match the evidence'))
  return out
}

/** The profiler's coverage warnings (fixed English formats, app/profiler/filtering.py) in Korean and English. */
export function coverageText(w: string): string {
  let m = /^history starts (\S+), after study start (\S+)$/.exec(w)
  if (m) return bi(`기록이 ${m[1]}부터 있어요 (분석 기간 시작 ${m[2]})`, `History starts ${m[1]} (analysis period starts ${m[2]})`)
  m = /^history ends (\S+), before study end (\S+)$/.exec(w)
  if (m) return bi(`기록이 ${m[1]}에서 끝나요 (분석 기간 끝 ${m[2]})`, `History ends ${m[1]} (analysis period ends ${m[2]})`)
  if (w === 'no events in file') return bi('파일에 기록이 없어요', 'No records in the file')
  return w
}
