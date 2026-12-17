// Korean first, English alongside (2026-11-20, user request: every Korean text has its English next to or under it).
//
// A UI string is written once as bi('한국어', 'English'): one plain string holding both, joined by SEP. Rendered
// through <Tx> it becomes Korean with the English set smaller beneath (or beside, `inline`). Anywhere it is rendered
// as plain text (an attribute, document.title, a test) it still reads "한국어 · English", so nothing ever shows Korean
// alone. Content that people or the model wrote (transcripts, topics, interest names, descriptions) is data, not UI
// text, and is shown as it is.

import { serverEn } from './serverEn.ts'

/** Zero-width non-joiners around a middle dot: invisible markers that make the split exact, a readable "·" if not split. */
export const SEP = '\u200c · \u200c'

export function bi(ko: string, en: string): string {
  return en ? `${ko}${SEP}${en}` : ko
}

/** Korean and English parts of a bi() string (English '' when the string has none). */
export function parts(text: string): { ko: string; en: string } {
  const i = text.indexOf(SEP)
  return i < 0 ? { ko: text, en: '' } : { ko: text.slice(0, i), en: text.slice(i + SEP.length) }
}

/** A bi() string for places that take plain text only (aria-label, title, placeholder, <option>). */
export function plain(text: string): string {
  const { ko, en } = parts(text)
  return en ? `${ko} · ${en}` : ko
}

export function koOf(text: string): string {
  return parts(text).ko
}

/** A Korean sentence the server sent (error message, status note) with its English from serverEn.ts, if known. */
export function serverText(ko: string | null | undefined): string {
  if (!ko) return ''
  if (ko.includes(SEP)) return ko
  return bi(ko, serverEn(ko))
}

/** A dollar amount (Claude prices and spend), the same in both languages. */
export const usd = (x: number | undefined, digits: number) => `$${(x ?? 0).toFixed(digits)}`
