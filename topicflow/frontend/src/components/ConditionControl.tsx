import type { Condition, Speaker } from '../api/client'
import { CONDITION_HINT, CONDITION_LABEL } from '../usermodel/view'

interface Props {
  condition: Condition
  profileSpeaker: Speaker
  disabled: boolean
  profileAvailable: boolean
  profileName: string | null
  onChange: (condition: Condition, profileSpeaker: Speaker) => void
}

const ORDER: Condition[] = ['context_only', 'context_youtube', 'youtube_only']

/** Experimental condition (1 context only, 2 YouTube only, 3 context + YouTube) and whose User Model is used. */
export function ConditionControl({ condition, profileSpeaker, disabled, profileAvailable, profileName, onChange }: Props) {
  const personal = condition !== 'context_only'
  return (
    <div className="mode">
      <div className="segmented" role="radiogroup" aria-label="추천 조건">
        {ORDER.map((c) => (
          <button key={c} type="button" role="radio" aria-checked={condition === c} title={CONDITION_HINT[c]}
            className={condition === c ? 'is-active' : ''}
            disabled={disabled || (c !== 'context_only' && !profileAvailable && condition !== c)}
            onClick={() => condition !== c && onChange(c, profileSpeaker)}>
            {CONDITION_LABEL[c]}
          </button>
        ))}
      </div>
      {personal && (
        <label className="mode__speaker">
          내 화자
          <select value={profileSpeaker} disabled={disabled} onChange={(e) => onChange(condition, e.target.value as Speaker)} aria-label="사용자 모델의 주인인 화자">
            <option value="A">A</option>
            <option value="B">B</option>
          </select>
        </label>
      )}
      {personal && <span className="muted">모델: {profileName ?? '없음'}</span>}
    </div>
  )
}
