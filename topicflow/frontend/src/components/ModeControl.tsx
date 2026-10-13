import type { RecommendationMode, Speaker } from '../api/client'

interface Props {
  mode: RecommendationMode
  profileSpeaker: Speaker
  disabled: boolean
  profileAvailable: boolean
  onChange: (mode: RecommendationMode, profileSpeaker: Speaker) => void
}

export function ModeControl({ mode, profileSpeaker, disabled, profileAvailable, onChange }: Props) {
  return (
    <div className="mode">
      <div className="segmented" role="radiogroup" aria-label="추천 모드">
        {(
          [
            ['conversation', '대화만'],
            ['personalized', '개인화'],
          ] as const
        ).map(([value, label]) => (
          <button
            key={value}
            type="button"
            role="radio"
            aria-checked={mode === value}
            className={mode === value ? 'is-active' : ''}
            disabled={disabled || (value === 'personalized' && !profileAvailable && mode !== 'personalized')}
            onClick={() => mode !== value && onChange(value, profileSpeaker)}
          >
            {label}
          </button>
        ))}
      </div>
      {mode === 'personalized' && (
        <label className="mode__speaker">
          내 화자
          <select
            value={profileSpeaker}
            disabled={disabled}
            onChange={(e) => onChange(mode, e.target.value as Speaker)}
            aria-label="YouTube 프로필의 주인인 화자"
          >
            <option value="A">A</option>
            <option value="B">B</option>
          </select>
        </label>
      )}
    </div>
  )
}
