// The local / Claude model picker shared by the suggestion model (dashboard 진행) and the profile analysis model
// (프로필 → 데이터·분석): one radio button per choice, Claude's price per 1M tokens as the tooltip.

import type { LlmChoice } from '../api/client'
import { bi, plain, usd } from '../i18n'

export function ModelChoiceButtons({ choices, chosen, disabled, label, onPick }: {
  choices: LlmChoice[]
  chosen: string
  disabled: boolean // e.g. while a change is being saved; unavailable choices are always disabled
  label: string // aria-label of the group (bilingual)
  onPick: (choice: string) => void
}) {
  return (
    <div className="seg" role="radiogroup" aria-label={plain(label)}>
      {choices.map((c) => (
        <button key={c.id} type="button" role="radio" aria-checked={c.id === chosen} className={c.id === chosen ? 'is-on' : ''}
          disabled={disabled || !c.available}
          title={c.external ? plain(bi(`100만 토큰당 입력 ${usd(c.price_in, 2)} · 출력 ${usd(c.price_out, 2)}`, `${usd(c.price_in, 2)} in · ${usd(c.price_out, 2)} out per 1M tokens`)) : undefined}
          onClick={() => onPick(c.id)}>{c.label}</button>
      ))}
    </div>
  )
}
