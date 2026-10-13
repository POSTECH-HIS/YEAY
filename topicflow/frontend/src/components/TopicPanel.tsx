import type { Session, SuggestionType } from '../api/client'

const TYPE_LABEL: Record<SuggestionType, string> = {
  deepening: '심화',
  bridging: '연결',
  transition: '전환',
}

interface Props {
  session: Session | null
  generating: boolean
}

export function TopicPanel({ session, generating }: Props) {
  const rec = session?.recommendation ?? null
  const suggestions = session?.suggestions ?? []
  const hint =
    rec?.status === 'error' || rec?.status === 'skipped'
      ? rec.message
      : suggestions.length === 0 && !generating
        ? '대화가 이어지면 추천 주제가 여기에 표시돼요.'
        : null

  return (
    <section className="topics" aria-label="추천 주제" aria-busy={generating}>
      <div className="topics__head">
        <span className="topics__label">지금 이야기</span>
        <strong className="topics__current">{session?.current_topic ?? '—'}</strong>
        {generating && (
          <span className="spinner" role="status">
            추천 생성 중…
          </span>
        )}
      </div>

      {suggestions.length > 0 && (
        // key forces the fade-in animation whenever a new result arrives
        <ul className={`topics__list ${generating ? 'is-stale' : ''}`} key={rec?.based_on_turn_count ?? 0}>
          {suggestions.map((s) => (
            <li key={s.topic} className={`card card--${s.type}`}>
              <span className="card__type">{TYPE_LABEL[s.type]}</span>
              <span className="card__topic">{s.topic}</span>
            </li>
          ))}
        </ul>
      )}

      {hint && <p className={`topics__hint ${rec?.status === 'error' ? 'is-error' : ''}`}>{hint}</p>}
    </section>
  )
}
