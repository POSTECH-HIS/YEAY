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
        <dt>Request ID</dt>
        <dd>{rec?.request_id ?? '—'}</dd>
      </dl>
      {session && session.suggestions.length > 0 && (
        <ol className="debug__list">
          {session.suggestions.map((s) => (
            <li key={s.topic}>
              <b>{s.topic}</b> <code>{s.type}</code>
              <div>{s.reason ?? '—'}</div>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}
