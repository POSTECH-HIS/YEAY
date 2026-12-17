// The detailed reason of a suggestion (backend topics/rationale.py): from the conversation, from YouTube interests,
// and why now. Model-written content (shown as written); the labels are bilingual UI text.
import type { Rationale } from '../../api/client'
import { B } from '../Tx'

export function Why({ why, compact = false }: { why: Rationale | null; compact?: boolean }) {
  if (!why) return null
  if (why.status === 'pending') return <p className="why why--pending" role="status"><B ko="근거를 쓰는 중…" en="Writing the reason…" inline /></p>
  if (why.status === 'failed') return <p className="why why--failed"><B ko="자세한 근거를 만들지 못했어요." en="Couldn't write a detailed reason." inline /></p>
  const parts: [string, string, string | undefined][] = [
    ['대화에서', 'From the conversation', why.conversation],
    ['관심사에서', 'From interests (YouTube)', why.interests],
    ['왜 지금', 'Why now', why.why_now],
  ]
  return (
    <dl className={`why ${compact ? 'why--compact' : ''}`}>
      {parts.filter(([, , text]) => text).map(([ko, en, text]) => (
        <div key={ko} className="why__row">
          <dt><B ko={ko} en={en} /></dt>
          <dd>{text}</dd>
        </div>
      ))}
    </dl>
  )
}
