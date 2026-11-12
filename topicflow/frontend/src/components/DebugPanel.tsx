import { useState } from 'react'
import type { RoundTrace, Session } from '../api/client'

// Developer view (TOPICFLOW_DEBUG=true): what each recommendation round saw and decided. Separate from the user UI.

function fmt(n: number | undefined | null, digits = 2) {
  return n == null ? '—' : Number(n).toFixed(digits)
}

function Round({ t }: { t: RoundTrace }) {
  if (t.held) {
    return (
      <p className="debug__held">
        턴 {t.turn_count}: <code>{t.trigger}</code> — 새 라운드 없음 (이전 추천 유지)
      </p>
    )
  }
  const ctx = t.context
  return (
    <div className="debug__round">
      <p>
        <b>턴 {t.turn_count}</b> · 조건 <code>{t.condition}</code> · 트리거 <code>{t.trigger}</code> · 개인화 <code>{t.personalization}</code> · 상태{' '}
        <code>{t.status}{t.error_type ? `/${t.error_type}` : ''}</code> · {t.latency_ms ?? '—'} ms
        {t.stages_ms && ` (생성 ${t.stages_ms.generation ?? '—'} · 필터·순위 ${t.stages_ms.filter_rank ?? '—'})`} · 시도 {t.attempts ?? '—'} · {t.prompt_version} · {t.model}
        {t.kept_shown && ' · 새 후보가 모두 반복 → 기존 추천 유지'}
      </p>
      {ctx && (
        <dl className="debug__grid">
          <dt>현재 주제</dt><dd>{ctx.current_topic ?? '—'} <code>{ctx.topic_transition}</code></dd>
          <dt>최근 주제</dt><dd>{ctx.recent_topics.join(' · ') || '—'}</dd>
          <dt>주제 기록</dt><dd>{ctx.topic_history.map((h) => `${h.topic}(${h.from_turn}–${h.to_turn})`).join(' → ') || '—'}</dd>
          <dt>언급 대상</dt><dd>{ctx.mentioned_entities.map((e) => `${e.text}/${e.kind}`).join(', ') || '—'}</dd>
          <dt>말한 관심사</dt><dd>{ctx.expressed_interests.map((e) => `${e.name}(${e.speaker})`).join(', ') || '—'}</dd>
          <dt>최근 질문</dt><dd>{ctx.recent_questions.map((q) => `턴${q.turn}/${q.speaker}`).join(', ') || '—'}</dd>
          <dt>방향 · 기회</dt><dd>{ctx.conversation_direction ?? '—'} · {ctx.opportunities.join(', ') || '—'}</dd>
        </dl>
      )}
      {t.links && t.links.length > 0 && (
        <>
          <h4>후보 관심사 (검색 결과)</h4>
          <table className="debug__table">
            <thead><tr><th>관심사</th><th>연결</th><th>세기×신뢰도</th><th>일치</th><th>말한 사람</th><th>제외</th></tr></thead>
            <tbody>
              {t.links.map((l) => (
                <tr key={l.interest_id} className={l.eligible && !l.excluded_reason ? '' : 'is-off'}>
                  <td>{l.name} <code>{l.interest_id}</code></td>
                  <td>{l.connection_type}{l.bridge ? ` (${l.bridge})` : ''}</td>
                  <td>{fmt(l.strength)}×{fmt(l.confidence)}={fmt(l.score, 3)}</td>
                  <td>{l.matched_terms.join(', ')} {l.matched_turns.length ? `@${l.matched_turns.join(',')}` : ''}</td>
                  <td>{l.mentioned_by.join(',') || '—'}</td>
                  <td>{l.excluded_reason ?? (t.offered_interest_ids?.includes(l.interest_id) ? '모델에 전달' : '')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      {t.ranking && t.ranking.length > 0 && (
        <>
          <h4>생성 후보 · 필터 · 순위</h4>
          <table className="debug__table">
            <thead><tr><th>후보</th><th>유형</th><th>관심사</th><th>근거 턴</th><th>관련</th><th>자연</th><th>새로움</th><th>확장</th><th>개인</th><th>점수</th><th>결과</th></tr></thead>
            <tbody>
              {t.ranking.map((c, n) => (
                <tr key={`${c.topic}-${n}`} className={c.rejected ? 'is-off' : ''}>
                  <td>{c.topic}</td><td>{c.type}</td><td>{c.interest_id ?? '—'}</td><td>{c.context_turns.join(',') || '—'}</td>
                  <td>{fmt(c.factors.relevance)}</td><td>{fmt(c.factors.naturalness)}</td><td>{fmt(c.factors.novelty)}</td><td>{fmt(c.factors.potential)}</td>
                  <td>{fmt((c.factors.support ?? 0) * (c.factors.reliability ?? 0))}</td>
                  <td>{c.rejected ? '—' : fmt(c.score, 3)}</td>
                  <td>{c.rejected ?? '선택'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </div>
  )
}

export function DebugPanel({ session }: { session: Session | null }) {
  const [all, setAll] = useState(false)
  const rec = session?.recommendation
  const traces = session?.traces ?? []
  const shown = all ? [...traces].reverse() : traces.slice(-1)
  return (
    <section className="debug" aria-label="디버그 정보">
      <dl className="debug__grid">
        <dt>조건</dt>
        <dd>{session?.condition ?? '—'} · 모델 주인 {session?.profile_speaker} · 사용자 모델 {session?.profile_name ?? '—'}</dd>
        <dt>상태</dt>
        <dd>{rec?.status ?? '—'}{rec?.error_type ? ` (${rec.error_type})` : ''} · {rec?.trigger ?? '—'}{rec?.held ? ' (보류)' : ''}</dd>
        <dt>지연</dt>
        <dd>{rec?.latency_ms != null ? `${rec.latency_ms} ms` : '—'} · {rec?.model ?? '—'} · 맥락 턴 {rec?.context_turn_count ?? '—'} / {session?.turns.length ?? 0}</dd>
        <dt>모델에 보낸 관심사</dt>
        <dd>{rec?.used_interests?.length ? rec.used_interests.join(', ') : '—'}</dd>
        <dt>검색</dt>
        <dd>{session?.search ? `${session.search.status}: ${session.search.query}${session.search.cached ? ' (cache)' : ''}` : '—'}</dd>
        <dt>피드백</dt>
        <dd>{session?.feedback?.length ? session.feedback.map((f) => `${f.topic}:${f.action}`).join(', ') : '—'}</dd>
      </dl>
      {session && session.suggestions.length > 0 && (
        <ol className="debug__list">
          {session.suggestions.map((s) => (
            <li key={s.id ?? s.topic}>
              <b>{s.topic}</b> <code>{s.type}</code> <code>{s.source}</code>
              {s.connection_type && <code> {s.connection_type}</code>}
              {s.interest && <code> {s.interest}</code>}
              {s.video_id && <code> video: {s.video_id}</code>}
              {s.score != null && <code> score {s.score}</code>}
              <div>{s.explanation ?? '—'}</div>
            </li>
          ))}
        </ol>
      )}
      <div className="debug__bar">
        <b>라운드 기록</b>
        <button type="button" className="link" onClick={() => setAll((v) => !v)}>{all ? '마지막만' : `전체 ${traces.length}개`}</button>
      </div>
      {shown.length === 0 ? <p className="muted">아직 기록이 없어요.</p> : shown.map((t, n) => <Round key={`${t.turn_count}-${n}`} t={t} />)}
    </section>
  )
}
