// "새 세션" step: whose profiles this conversation uses (profile first, then talk; user decision 2026-12-12) and which
// model writes its suggestions (chosen here, not switched while talking; user decision 2026-12-13). Starts with the pair
// and the model used last (the server remembers both, and how the phone shows suggestions: cards, keywords or a notice;
// midterm feedback 2026-12-14); without a pair, the first two analysed profiles. Each side can be
// changed, or set to "talk only". Fewer than two profiles: said, and the session still starts.

import { useState } from 'react'
import type { CardDisplay, LlmStatus, NewSessionSetup, SharedOptions, Speaker } from '../../api/client'
import { B, Tx } from '../Tx'
import { ModelChoiceButtons } from '../ModelChoiceButtons'
import { bi, plain, usd } from '../../i18n'

const DISPLAY_CHOICES: [CardDisplay, string][] = [
  ['cards', bi('주제 카드', 'Topic cards')],
  ['keywords', bi('키워드만', 'Keywords only')],
  ['notify', bi('알림만', 'Notice only')],
]
const DISPLAY_HINT: Record<CardDisplay, string> = {
  cards: bi('주제와 누구 관심사인지 함께 보여요. "왜?"를 누르면 이유가 나와요.', 'Topic and whose interest it is; "Why?" shows the reason.'),
  keywords: bi('주제 단어만 크게 보여요. 화면을 잠깐 봐도 알 수 있게요.', 'Only the topic words, large, readable at a glance.'),
  notify: bi('평소엔 숨겨 두고, 공통 관심사가 대화에 나오거나 대화가 멈추면 진동과 알림으로 알려요 (아이폰은 진동 없음).',
    'Hidden until a common interest comes up or the talk stalls; then a vibration and a notice (no vibration on iPhone).'),
}

export function NewSessionPair({ options, llm, initial, onChange }: {
  options: SharedOptions | null; llm: LlmStatus | null; initial: NewSessionSetup; onChange: (p: NewSessionSetup) => void
}) {
  const [pair, setPair] = useState<NewSessionSetup>(initial)
  const profiles = options?.profiles ?? []
  const set = (sp: Speaker, ref: string | null) => {
    const next = { ...pair, [sp]: ref }
    setPair(next)
    onChange(next)
  }
  const pickModel = (id: string) => {
    const next = { ...pair, llm: id }
    setPair(next)
    onChange(next)
  }
  const pickDisplay = (display: CardDisplay) => {
    const next = { ...pair, display }
    setPair(next)
    onChange(next)
  }
  const display = pair.display ?? 'cards'
  const model = llm?.routed ? llm.choices.find((c) => c.id === (pair.llm ?? llm.choice)) : undefined
  const usable = profiles.filter((p) => p.has_model).length
  return (
    <div className="newpair">
      <p><B ko="이번 대화의 두 사람을 고르세요. 다음 세션도 이 둘로 시작해요." en="Pick the two people of this talk. The next session starts with them too." /></p>
      {(['A', 'B'] as Speaker[]).map((sp) => (
        <label key={sp} className="newpair__row">
          <span className={`ph-spk ph-spk--${sp}`}>{sp}</span>
          <select aria-label={plain(bi(`${sp}의 프로필`, `${sp}'s profile`))} value={pair[sp] ?? ''} onChange={(e) => set(sp, e.target.value || null)}>
            <option value="">{plain(bi('프로필 없음 (대화만)', 'No profile (talk only)'))}</option>
            {profiles.map((p) => (
              <option key={p.id} value={p.id} disabled={!p.has_model}>
                {p.name}{p.has_model ? '' : ` — ${plain(bi('아직 분석 안 됨', 'not analysed yet'))}`}
              </option>
            ))}
          </select>
        </label>
      ))}
      {pair.A && pair.A === pair.B && <p className="tr__hint" role="status"><B ko="두 사람에 같은 프로필을 골랐어요." en="The same profile is picked for both people." /></p>}
      {usable < 2 && (
        <p className="tr__hint" role="status"><Tx>{usable === 0
          ? bi('분석된 프로필이 없어요. 대화만으로 추천해요. 프로필 탭에서 만들 수 있어요.', 'No analysed profile: suggestions use the talk alone. Create one in Profile.')
          : bi('분석된 프로필이 하나뿐이에요. 다른 사람은 대화만으로 추천해요.', 'Only one analysed profile: the other person is talk only.')}</Tx></p>
      )}
      <div className="newpair__model">
        <p><B ko="휴대폰에 추천을 보여 주는 방식" en="How the phone shows suggestions" /></p>
        <div className="seg" role="radiogroup" aria-label={plain(bi('추천 표시 방식', 'Suggestion display'))}>
          {DISPLAY_CHOICES.map(([id, label]) => (
            <button key={id} type="button" role="radio" aria-checked={id === display} className={id === display ? 'is-on' : ''}
              onClick={() => pickDisplay(id)}><Tx inline>{label}</Tx></button>
          ))}
        </div>
        <p className="tr__hint"><Tx>{DISPLAY_HINT[display]}</Tx></p>
      </div>
      {llm?.routed && (
        <div className="newpair__model">
          <p><B ko="추천·근거를 쓸 모델 (이 세션 동안 그대로, 다음 세션도 이 모델로 시작)" en="Model for suggestions and reasons (kept for this session; the next one starts with it)" /></p>
          <ModelChoiceButtons choices={llm.choices} chosen={pair.llm ?? llm.choice} disabled={false}
            label={bi('이 세션의 추천 모델', 'Suggestion model for this session')} onPick={pickModel} />
          {model?.external && <p className="tr__hint"><B ko="Claude를 쓰면 최근 발화와 쓰인 관심사·채널 이름이 Anthropic으로 전송돼요." en="With Claude, recent turns and the interest / channel names used are sent to Anthropic." /></p>}
          {llm.claude_configured
            ? <p className={`llm-spend${llm.over_budget ? ' llm-spend--over' : ''}`}><Tx>{bi(
              `오늘 Claude 사용 ${usd(llm.spent_today_usd, 3)} / 한도 ${usd(llm.budget_usd, 2)}${llm.over_budget ? ' · 오늘 한도를 다 써서 로컬 모델로 답해요' : ' · 한도를 다 쓰면 그날은 로컬 모델로 자동 전환돼요'}`,
              `Claude today ${usd(llm.spent_today_usd, 3)} of ${usd(llm.budget_usd, 2)}${llm.over_budget ? ' · limit used up: the local model answers today' : ' · when it is used up, the local model answers for the rest of the day'}`,
            )}</Tx></p>
            : <p className="tr__hint"><B ko="Claude는 서버에 키가 없어서 고를 수 없어요 (backend/.env의 TOPICFLOW_CLAUDE_API_KEY)." en="Claude needs a key on the server (TOPICFLOW_CLAUDE_API_KEY in backend/.env)." /></p>}
        </div>
      )}
    </div>
  )
}
