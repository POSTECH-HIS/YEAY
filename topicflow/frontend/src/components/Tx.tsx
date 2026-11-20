// Renders the bilingual strings of ../i18n.ts (Korean, English beneath or beside).
import type { ReactNode } from 'react'
import { parts } from '../i18n.ts'

/** Renders a bi() string: Korean, then English (beneath by default, `inline` beside). Plain strings pass through. */
export function Tx({ children, inline = false, className }: { children: string | null | undefined; inline?: boolean; className?: string }) {
  if (children == null) return null
  const { ko, en } = parts(children)
  if (!en) return <>{ko}</>
  return (
    <span className={`bi ${inline ? 'bi--inline' : ''} ${className ?? ''}`} lang="ko">
      <span className="bi__ko">{ko}</span>
      <span className="bi__en" lang="en">{en}</span>
    </span>
  )
}

/** Shorthand for JSX: <B ko="진행" en="Live" />. */
export function B({ ko, en, inline = false, className }: { ko: ReactNode; en: string; inline?: boolean; className?: string }) {
  return (
    <span className={`bi ${inline ? 'bi--inline' : ''} ${className ?? ''}`} lang="ko">
      <span className="bi__ko">{ko}</span>
      <span className="bi__en" lang="en">{en}</span>
    </span>
  )
}
