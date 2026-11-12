import type { CompareItem, CompareResult, Condition } from '../api/client'
import { CONDITION_HINT, CONDITION_LABEL, PERSONALIZATION_LABEL } from '../usermodel/view'

const TYPE_LABEL = { deepening: '심화', bridging: '연결', transition: '전환' } as const
const ORDER: Condition[] = ['context_only', 'youtube_only', 'context_youtube']

function Column({ condition, item, debug }: { condition: Condition; item: CompareItem | undefined; debug: boolean }) {
  const p = item?.recommendation.personalization
  return (
    <div className="compare__col">
      <h3 title={CONDITION_HINT[condition]}>{CONDITION_LABEL[condition]}</h3>
      {p && p !== 'not_applicable' && <p className="compare__note">{PERSONALIZATION_LABEL[p]}</p>}
      {!item || item.suggestions.length === 0 ? (
        <p className="compare__note">{item?.recommendation.message ?? '추천 없음'}</p>
      ) : (
        <ul>
          {item.suggestions.map((s) => (
            <li key={s.id ?? s.topic} title={s.explanation ?? ''}>
              <span className={`tag tag--${s.type}`}>{TYPE_LABEL[s.type]}</span> {s.topic}
              {s.source === 'youtube' && <span className="badge">YouTube{debug && s.interest ? `: ${s.interest}` : ''}</span>}
            </li>
          ))}
        </ul>
      )}
      {debug && item?.recommendation.latency_ms != null && <p className="compare__note">{item.recommendation.latency_ms} ms</p>}
    </div>
  )
}

export function ComparePanel({ result, loading, debug, onClose }: { result: CompareResult | null; loading: boolean; debug: boolean; onClose: () => void }) {
  if (!result && !loading) return null
  return (
    <section className="compare" aria-label="조건 비교" aria-busy={loading}>
      <div className="compare__bar">
        <strong>같은 대화로 세 조건 비교</strong>
        {loading ? <span className="spinner" role="status">비교 생성 중… (조건마다 모델을 한 번씩 호출해요)</span> : <button type="button" className="link" onClick={onClose}>닫기</button>}
      </div>
      {result && (
        <div className="compare__grid compare__grid--3">
          {ORDER.map((c) => <Column key={c} condition={c} item={result.conditions?.[c]} debug={debug} />)}
        </div>
      )}
    </section>
  )
}
