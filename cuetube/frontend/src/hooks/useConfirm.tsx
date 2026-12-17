// Promise-style confirmation: `const [dialog, ask] = useConfirm()`; render `dialog`, then `if (await ask({...})) …`.

import { useCallback, useRef, useState, type ReactNode } from 'react'
import { ConfirmDialog, type ConfirmSpec } from '../components/ConfirmDialog'

export function useConfirm(): [ReactNode, (spec: ConfirmSpec) => Promise<boolean>] {
  const [spec, setSpec] = useState<ConfirmSpec | null>(null)
  const pending = useRef<((ok: boolean) => void) | null>(null)
  const ask = useCallback((next: ConfirmSpec) => new Promise<boolean>((resolve) => {
    pending.current?.(false) // a second request replaces an unanswered one (answered as "no")
    pending.current = resolve
    setSpec(next)
  }), [])
  const done = useCallback((ok: boolean) => {
    const resolve = pending.current
    pending.current = null
    setSpec(null)
    resolve?.(ok)
  }, [])
  const dialog = spec ? <ConfirmDialog spec={spec} onDone={done} /> : null
  return [dialog, ask]
}
