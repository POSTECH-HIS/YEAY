import { useState } from 'react'
import type { FeedbackAction, Session, Suggestion, SuggestionType } from '../api/client'
import { PERSONALIZATION_LABEL, TRANSITION_LABEL, topicTrail } from '../usermodel/view'

const TYPE_LABEL: Record<SuggestionType, string> = {
  deepening: '심화',
  bridging: '연결',
  transition: '전환',
}

interface Props {
  session: Session | null
  generating: boolean
  onFeedback?: (s: Suggestion, action: FeedbackAction) => void
}

function Card({ s, onFeedback, given }: { s: Suggestion; onFeedback?: Props['onFeedback']; given?: FeedbackAction }) {
  const [open, setOpen] = useState(false)
  return (
    <li className={`card card--${s.type}`}>
      <div className="card__main">
        <span className="card__type">{TYPE_LABEL[s.type]}</span>
        <span className="card__topic">{s.topic}</span>
        <span className={`source source--${s.source}`} title={s.source === 'youtube' ? 'YouTube 관심사와 대화를 연결한 추천' : '대화 맥락만으로 만든 추천'}>
          {s.source === 'youtube' ? 'YouTube' : '대화'}
        </span>
        {s.explanation && (
          <button type="button" className="link card__why" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
            왜?
          </button>
        )}
      </div>
      {open && s.explanation && <p className="card__why-text">{s.explanation}</p>}
      {onFeedback && s.id && (
        <div className="card__feedback" role="group" aria-label="추천 평가">
          {(
            [
              ['used', '이야기했어요'],
              ['helpful', '도움 됨'],
              ['not_helpful', '별로'],
            ] as const
          ).map(([action, label]) => (
            <button key={action} type="button" className={`chip ${given === action ? 'is-active' : ''}`} onClick={() => onFeedback(s, action)}>
              {label}
            </button>
          ))}
        </div>
      )}
    </li>
  )
}

export function TopicPanel({ session, generating, onFeedback }: Props) {
  const rec = session?.recommendation ?? null
  const suggestions = session?.suggestions ?? []
  const ctx = session?.context ?? null
  const [given, setGiven] = useState<Record<string, FeedbackAction>>({})
  const hint =
    rec?.status === 'error' || (rec?.status === 'skipped' && !rec.held)
      ? rec.message
      : suggestions.length === 0 && !generating
        ? rec?.message ?? '대화가 이어지면 추천 주제가 여기에 표시돼요.'
        : null
  const trail = topicTrail(ctx?.topic_history ?? [])
  const personalization = rec && rec.condition !== 'context_only' ? rec.personalization : null

  return (
    <section className="topics" aria-label="추천 주제" aria-busy={generating}>
      <div className="topics__head">
        <span className="topics__label">지금 이야기</span>
        <strong className="topics__current">{session?.current_topic ?? '—'}</strong>
        {ctx && ctx.topic_transition !== 'unknown' && <span className="badge badge--muted">{TRANSITION_LABEL[ctx.topic_transition]}</span>}
        {generating && (
          <span className="spinner" role="status">
            추천 생성 중…
          </span>
        )}
      </div>
      {trail.length > 1 && (
        <ol className="trail" aria-label="최근 주제 흐름">
          {trail.map((t, n) => (
            <li key={`${t.topic}-${t.turn}`} className={n === trail.length - 1 ? 'is-current' : ''}>
              {t.topic}
            </li>
          ))}
        </ol>
      )}

      {suggestions.length > 0 && (
        // key forces the fade-in animation whenever a new result arrives
        <ul className={`topics__list ${generating ? 'is-stale' : ''}`} key={rec?.based_on_turn_count ?? 0}>
          {suggestions.map((s) => (
            <Card key={s.id ?? s.topic} s={s} given={s.id ? given[s.id] : undefined}
              onFeedback={onFeedback ? (x, a) => { if (x.id) setGiven((g) => ({ ...g, [x.id!]: a })); onFeedback(x, a) } : undefined} />
          ))}
        </ul>
      )}

      {hint && <p className={`topics__hint ${rec?.status === 'error' ? 'is-error' : ''}`}>{hint}</p>}
      {personalization && personalization !== 'used' && <p className="topics__hint">{PERSONALIZATION_LABEL[personalization]}</p>}
    </section>
  )
}
