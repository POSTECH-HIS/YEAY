// Reading a researcher's local script file in the browser. The file is untrusted data: only its text is read
// (never executed or rendered as HTML), the extension decides the parser, the size is checked before reading,
// and invalid UTF-8 is rejected instead of being replaced. The file name is display text only; the server
// sanitizes it again. Parsing and validation happen on the server with the same parser as every other source.

import type { ScriptFormat } from './types.ts'

export const MAX_SCRIPT_BYTES = 64 * 1024 // same limit as backend/app/explore/script.py
export const ACCEPTED = ['txt', 'json', 'csv'] as const

export type FileCheck = { ok: true; text: string; format: ScriptFormat; name: string } | { ok: false; error: string }

export function extensionOf(name: string): string {
  const i = name.lastIndexOf('.')
  return i > 0 ? name.slice(i + 1).toLowerCase() : ''
}

export async function readScriptFile(file: Blob & { name: string }): Promise<FileCheck> {
  const ext = extensionOf(file.name)
  if (!(ACCEPTED as readonly string[]).includes(ext)) return { ok: false, error: `지원하지 않는 파일 형식입니다 (.${ext || '?'}). .txt, .json, .csv만 됩니다.` }
  if (file.size === 0) return { ok: false, error: '빈 파일입니다.' }
  if (file.size > MAX_SCRIPT_BYTES) return { ok: false, error: `파일이 너무 큽니다 (${Math.ceil(file.size / 1024)} KB > ${MAX_SCRIPT_BYTES / 1024} KB).` }
  let text: string
  try {
    text = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer())
  } catch {
    return { ok: false, error: 'UTF-8 텍스트가 아닙니다. UTF-8로 저장한 뒤 다시 올려 주세요.' }
  }
  if (text.includes('\u0000')) return { ok: false, error: '텍스트 파일이 아닙니다 (바이너리 내용).' }
  return { ok: true, text, format: ext as ScriptFormat, name: file.name.replace(/^.*[\\/]/, '').slice(0, 120) }
}
