// The person's answer about one inferred interest: 맞아요 / 아니에요 / 잘 모르겠어요 (stored per profile on the server,
// revisioned, changeable at any time; pressing the current answer again clears it). 아니에요 = never used for
// recommendations; 잘 모르겠어요 = left as inferred. Used by the dashboard's 프로필 tab (UserModelView).

import type { Validation } from '../../api/client'
import { VALIDATION_LABEL } from '../../term/model'
import { bi, plain } from '../../i18n'
import { Tx } from '../Tx'

export function ValidationButtons({ value, busy, onAnswer }: { value: Validation | null; busy: boolean; onAnswer: (v: Validation | 'clear') => void }) {
  return (
    <div className="vb" role="group" aria-label={plain(bi('이 관심사가 맞나요?', 'Is this interest right?'))}>
      {(['confirmed', 'rejected', 'unsure'] as Validation[]).map((v) => (
        <button key={v} type="button" className={`vb__btn vb__btn--${v} ${value === v ? 'is-on' : ''}`} aria-pressed={value === v} disabled={busy}
          onClick={() => onAnswer(value === v ? 'clear' : v)}>
          <Tx>{VALIDATION_LABEL[v]}</Tx>
        </button>
      ))}
    </div>
  )
}
