// Scripted demo conversation (Phase 6): school life → travel → running while travelling. These are prepared INPUT
// turns typed into the real pipeline (labelled "대본" on screen); every topic and card comes from the live system.

import type { Speaker } from '../api/client'

export const DEMO_SCRIPT: { speaker: Speaker; text: string }[] = [
  { speaker: 'A', text: '요즘 학교생활은 어때요? 과제 많아요?' },
  { speaker: 'B', text: '이번 주에 팀플 발표가 두 개나 있어서 정신없어요.' },
  { speaker: 'A', text: '저도 실험 보고서 때문에 밤새고 있어요.' },
  { speaker: 'B', text: '아 근데 이번 방학에 여행 계획 있어요?' },
  { speaker: 'A', text: '네 2월에 오사카 가려고요. 혹시 가 보셨어요?' },
  { speaker: 'B', text: '작년에 다녀왔는데 골목이랑 시장 구경이 제일 좋았어요.' },
  { speaker: 'A', text: '저는 여행 가면 아침에 숙소 근처에서 러닝을 해요.' },
  { speaker: 'B', text: '오 여행지에서 뛰면 동네가 다르게 보이겠네요.' },
]

export const DEMO_PERSONAS: Record<Speaker, string> = { A: 'demo_a', B: 'demo_b' }
