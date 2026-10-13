import type { CompareItem, CompareResult } from '../api/client'

const TYPE_LABEL = { deepening: '심화', bridging: '연결', transition: '전환' } as const

const PERSONALIZATION: Record<string, string> = {
  used: '관련 관심사 사용',
  no_profile: '프로필 없음 → 대화만 사용',
  no_relevant_interest: '관련 관심사 없음 → 대화만 사용',
}

function Column({ title, item, debug }: { title: string; item: CompareItem | null; debug: boolean }) {
  return (
    <div className="compare__col">
      <h3>{title}</h3>
      {item?.recommendation.personalization && (
        <p className="compare__note">{PERSONALIZATION[item.recommendation.personalization]}</p>
      )}
      {!item || item.suggestions.length === 0 ? (
        <p className="compare__note">{item?.recommendation.message ?? '추천 없음'}</p>
      ) : (
        <ul>
          {item.suggestions.map((s) => (
            <li key={s.topic}>
              <span className={`tag tag--${s.type}`}>{TYPE_LABEL[s.type]}</span> {s.topic}
              {s.basis === 'interest' && <span className="badge">개인화{debug && s.interest ? `: ${s.interest}` : ''}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

export function ComparePanel({ result, loading, debug, onClose }: { result: CompareResult | null; loading: boolean; debug: boolean; onClose: () => void }) {
  if (!result && !loading) return null
  return (
    <section className="compare" aria-label="모드 비교" aria-busy={loading}>
      <div className="compare__bar">
        <strong>같은 대화로 모드 비교</strong>
        {loading ? <span className="spinner" role="status">비교 생성 중…</span> : <button type="button" className="link" onClick={onClose}>닫기</button>}
      </div>
      {result && (
        <div className="compare__grid">
          <Column title="대화만" item={result.conversation} debug={debug} />
          <Column title="개인화" item={result.personalized} debug={debug} />
        </div>
      )}
    </section>
  )
}
