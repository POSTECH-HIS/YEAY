import { useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import type { Speaker } from '../api/client'

interface Props {
  disabled: boolean
  busy: boolean
  maxChars: number
  onSubmit: (speaker: Speaker, text: string) => Promise<boolean>
}

export function TurnInput({ disabled, busy, maxChars, onSubmit }: Props) {
  const [speaker, setSpeaker] = useState<Speaker>('A')
  const [text, setText] = useState('')
  const inputRef = useRef<HTMLInputElement>(null)
  const canSend = !disabled && !busy && text.trim().length > 0

  const send = async () => {
    if (!canSend) return
    const ok = await onSubmit(speaker, text)
    if (ok) {
      setText('')
      setSpeaker((s) => (s === 'A' ? 'B' : 'A')) // the other person usually speaks next
    }
    inputRef.current?.focus()
  }

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    void send()
  }

  const handleKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    // Ignore Enter while a Korean IME composition is active (isComposing / keyCode 229),
    // otherwise the last syllable gets submitted twice or split off.
    if (e.key !== 'Enter' || e.nativeEvent.isComposing || e.keyCode === 229) return
    e.preventDefault()
    void send()
  }

  return (
    <form className="composer" onSubmit={handleSubmit}>
      <div className="speaker-toggle" role="radiogroup" aria-label="발화자">
        {(['A', 'B'] as const).map((s) => (
          <button
            key={s}
            type="button"
            role="radio"
            aria-checked={speaker === s}
            className={`speaker-toggle__btn speaker-toggle__btn--${s} ${speaker === s ? 'is-active' : ''}`}
            onClick={() => setSpeaker(s)}
          >
            {s}
          </button>
        ))}
      </div>
      <input
        ref={inputRef}
        className="composer__input"
        type="text"
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={handleKeyDown}
        maxLength={maxChars}
        placeholder={`${speaker}의 발화를 입력하세요`}
        aria-label={`${speaker}의 발화`}
        enterKeyHint="send"
        autoComplete="off"
        disabled={disabled}
      />
      <button type="submit" className="btn btn--primary composer__send" disabled={!canSend}>
        {busy ? '…' : '전송'}
      </button>
    </form>
  )
}
