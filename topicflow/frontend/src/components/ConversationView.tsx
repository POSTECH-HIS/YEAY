import { useEffect, useRef } from 'react'
import type { Turn } from '../api/client'

interface Props {
  turns: Turn[]
  pendingTurn: Turn | null
}

function formatTime(iso: string) {
  return new Date(iso).toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit' })
}

export function ConversationView({ turns, pendingTurn }: Props) {
  const endRef = useRef<HTMLDivElement>(null)
  const all = pendingTurn ? [...turns, pendingTurn] : turns

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [all.length])

  if (all.length === 0) {
    return (
      <section className="conversation conversation--empty" aria-label="대화 기록">
        <p className="empty">
          두 사람의 대화를 아래에 입력해 보세요.
          <br />
          대화 흐름에 맞춰 다음 이야깃거리를 추천해 드려요.
        </p>
      </section>
    )
  }

  return (
    <section className="conversation" aria-label="대화 기록" aria-live="polite">
      {all.map((t, i) => (
        <div
          key={`${t.timestamp}-${i}`}
          className={`bubble bubble--${t.speaker} ${t === pendingTurn ? 'bubble--pending' : ''}`}
        >
          <span className="bubble__speaker">{t.speaker}</span>
          {/* Rendered as text by React: user input is never interpreted as HTML. */}
          <p className="bubble__text">{t.text}</p>
          <time className="bubble__time" dateTime={t.timestamp}>
            {formatTime(t.timestamp)}
          </time>
        </div>
      ))}
      <div ref={endRef} />
    </section>
  )
}
