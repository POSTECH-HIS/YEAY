import type { Session } from '../api/client'

export function DebugPanel({ session }: { session: Session | null }) {
  const rec = session?.recommendation
  return (
    <section className="debug" aria-label="디버그 정보">
      <dl className="debug__grid">
        <dt>Current Topic</dt>
        <dd>{session?.current_topic ?? '—'}</dd>
        <dt>Status</dt>
        <dd>
          {rec?.status ?? '—'}
          {rec?.error_type ? ` (${rec.error_type})` : ''}
        </dd>
        <dt>Model</dt>
        <dd>{rec?.model ?? '—'}</dd>
        <dt>Model Latency</dt>
        <dd>{rec?.latency_ms != null ? `${rec.latency_ms} ms` : '—'}</dd>
        <dt>Context Turns</dt>
        <dd>
          {rec?.context_turn_count ?? '—'} / {session?.turns.length ?? 0}
        </dd>
        <dt>Mode</dt>
        <dd>
          {rec?.mode ?? session?.mode ?? '—'}
          {rec?.personalization ? ` (${rec.personalization})` : ''}
        </dd>
        <dt>Interests sent</dt>
        <dd>{rec?.used_interests?.length ? rec.used_interests.join(', ') : '—'}</dd>
        <dt>Search</dt>
        <dd>{session?.search ? `${session.search.status}: ${session.search.query}${session.search.cached ? ' (cache)' : ''}` : '—'}</dd>
        <dt>Request ID</dt>
        <dd>{rec?.request_id ?? '—'}</dd>
      </dl>
      {session && session.suggestions.length > 0 && (
        <ol className="debug__list">
          {session.suggestions.map((s) => (
            <li key={s.topic}>
              <b>{s.topic}</b> <code>{s.type}</code> <code>basis: {s.basis}</code>
              {s.interest && <code> interest: {s.interest}</code>}
              {s.video_id && <code> video: {s.video_id}</code>}
              <div>{s.reason ?? '—'}</div>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}
