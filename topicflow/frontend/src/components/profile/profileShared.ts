// Helpers shared by the 프로필 tab's panels (UserModelView and its parts).

import type { ConfirmSpec } from '../ConfirmDialog'
import { useUserModel } from '../../hooks/useUserModel'
import { jobExplaining } from '../../usermodel/job'
import { parts, plain } from '../../i18n'

export type Ops = ReturnType<typeof useUserModel>
export type Ask = (spec: ConfirmSpec) => Promise<boolean>

export function analysing(ops: Ops): boolean {
  return ops.job?.status === 'running' || ops.job?.status === 'cancelling'
}
/** Answers and edits wait for a running analysis, except while it only writes descriptions (profile already saved). */
export function editsLocked(ops: Ops): boolean {
  return analysing(ops) && !jobExplaining(ops.job)
}

export function formatDate(iso: string | null | undefined) {
  return iso ? new Date(iso).toLocaleDateString('ko-KR') : '—'
}

export const enOf = (s: string) => parts(s).en || parts(s).ko

export function askName(message: string, initial: string, max = 20) {
  const name = window.prompt(plain(message), initial)?.trim()
  return name ? name.slice(0, max) : null
}
