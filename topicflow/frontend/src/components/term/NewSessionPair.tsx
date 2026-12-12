// "새 세션" step: whose profiles this conversation uses (profile first, then talk; user decision 2026-12-12). Starts
// with the pair used last (the server remembers it); without one, the first two analysed profiles, shown here before
// anything starts. Each side can be changed, or set to "talk only". Fewer than two profiles: said, and the session
// still starts.

import { useState } from 'react'
import type { ProfilePair, SharedOptions, Speaker } from '../../api/client'
import { B, Tx } from '../Tx'
import { bi, plain } from '../../i18n'

export function NewSessionPair({ options, initial, onChange }: {
  options: SharedOptions | null; initial: ProfilePair; onChange: (p: ProfilePair) => void
}) {
  const [pair, setPair] = useState<ProfilePair>(initial)
  const profiles = options?.profiles ?? []
  const set = (sp: Speaker, ref: string | null) => {
    const next = { ...pair, [sp]: ref }
    setPair(next)
    onChange(next)
  }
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
    </div>
  )
}
