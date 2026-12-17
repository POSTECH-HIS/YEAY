// Conversation flow for the dashboard: the topics the conversation went through, as a list a person can read (which turns,
// what it is about now, where a topic met someone's interest), drawn from the session state only. It replaced a chart of
// boxes and dots whose labels did not fit (user feedback 2026-12-13). The interest views live in InterestMap.

import type { SharedSession } from '../../api/client'
import { flowRows, personTags, TRANSITION_LABEL } from '../../term/model'
import { B, Tx } from '../Tx'
import { bi, koOf, parts } from '../../i18n'

const SHOWN = 6 // the latest stretches; older ones fold into one line

export function TopicRadar({ s }: { s: SharedSession | null }) {
  const rows = flowRows(s)
  const tags = personTags(s?.participants)
  const older = rows.slice(0, Math.max(0, rows.length - SHOWN))
  const shown = rows.slice(older.length)
  const shift = s?.context?.topic_transition ? TRANSITION_LABEL[s.context.topic_transition] : undefined
  const turnsOf = (r: { from: number; to: number }) => (r.from === r.to ? bi(`${r.from}번째 발화`, `turn ${r.from}`) : bi(`${r.from}–${r.to}번째 발화`, `turns ${r.from}–${r.to}`))
  return (
    <figure className="viz">
      <figcaption><B ko="대화 흐름" en="Conversation flow" /> <span className="viz-sub"><B ko="지금까지 나온 주제, 위에서 아래로 (◆ = 누군가의 관심사와 이어진 곳)" en="Topics so far, top to bottom (◆ = where it met someone's interest)" inline /></span></figcaption>
      {rows.length === 0 ? (
        <p className="viz-empty"><B ko="아직 주제가 정해지지 않았어요. 대화가 몇 마디 오가면 여기에 나와요." en="No topic yet. It appears here after a few turns." /></p>
      ) : (
        <ol className="flowlist">
          {older.length > 0 && (
            <li className="flowlist__older"><Tx>{bi(`이전 주제 ${older.length}개: ${older.map((r) => r.topic).join(' → ')}`, `${older.length} earlier topics: ${older.map((r) => r.topic).join(' → ')}`)}</Tx></li>
          )}
          {shown.map((r) => (
            <li key={`${r.topic}-${r.from}`} className={`flowlist__row ${r.current ? 'is-current' : ''}`}>
              <span className="flowlist__turns"><Tx inline>{turnsOf(r)}</Tx></span>
              <span className="flowlist__topic">{r.topic}{r.current && <span className="flowlist__now"><B ko="지금" en="Now" inline /></span>}</span>
              {r.links.length > 0 && (
                <span className="flowlist__links">
                  {r.links.map((l) => (
                    <span key={`${l.owner}-${l.name}-${l.turn}`} className={`flowlist__link flowlist__link--${l.owner}`}>
                      ◆ <Tx inline>{bi(`${tags[l.owner]}의 관심사 '${koOf(l.name)}'`, `${tags[l.owner]}'s interest '${parts(l.name).en || l.name}'`)}</Tx>
                    </span>
                  ))}
                </span>
              )}
            </li>
          ))}
        </ol>
      )}
      {shift && rows.length > 0 && <p className="viz-foot"><B ko="방금" en="Just now" inline />: <Tx inline>{bi(shift[0], shift[1])}</Tx></p>}
    </figure>
  )
}
