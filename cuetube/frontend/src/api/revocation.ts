// The Google side of disconnecting a YouTube account or deleting a profile (the server reports it separately from
// deleting its own token: a deleted local token never reads as a revoked grant).

import { bi } from '../i18n.ts'

/** Google's answer to revoking a YouTube grant (the server's own token is deleted in every case). */
export type GoogleRevocation = 'none' | 'revoked' | 'already_invalid' | 'failed'

/** What to tell the person about the Google side of a disconnect / profile deletion; null when there is nothing to say. */
export function revocationNotice(result: GoogleRevocation | null | undefined): { text: string; warn: boolean } | null {
  switch (result) {
    case 'revoked':
      return { text: bi('Google 계정의 YouTube 읽기 권한도 취소했어요.', "YouTube read access on the Google account was revoked too."), warn: false }
    case 'already_invalid':
      return { text: bi('Google 쪽 권한은 이미 만료되었거나 취소된 상태였어요.', "The Google-side access had already expired or been revoked."), warn: false }
    case 'failed':
      return {
        text: bi('서버의 토큰은 지웠지만 Google 권한 취소는 확인하지 못했어요. Google 계정 → 보안 → 서드 파티 연결(myaccount.google.com/permissions)에서 직접 해제해 주세요.', "The server's token was deleted, but revoking the Google access could not be confirmed. Remove it yourself under Google Account → Security → Third-party connections (myaccount.google.com/permissions)."),
        warn: true,
      }
    default:
      return null
  }
}
