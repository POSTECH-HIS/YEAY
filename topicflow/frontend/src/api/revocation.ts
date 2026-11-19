// The Google side of disconnecting a YouTube account or deleting a profile (the server reports it separately from
// deleting its own token: a deleted local token never reads as a revoked grant).
/** Google's answer to revoking a YouTube grant (the server's own token is deleted in every case). */
export type GoogleRevocation = 'none' | 'revoked' | 'already_invalid' | 'failed'

/** What to tell the person about the Google side of a disconnect / profile deletion; null when there is nothing to say. */
export function revocationNotice(result: GoogleRevocation | null | undefined): { text: string; warn: boolean } | null {
  switch (result) {
    case 'revoked':
      return { text: 'Google 계정의 YouTube 읽기 권한도 취소했어요.', warn: false }
    case 'already_invalid':
      return { text: 'Google 쪽 권한은 이미 만료되었거나 취소된 상태였어요.', warn: false }
    case 'failed':
      return {
        text: '서버의 토큰은 지웠지만 Google 권한 취소는 확인하지 못했어요. Google 계정 → 보안 → 서드 파티 연결(myaccount.google.com/permissions)에서 직접 해제해 주세요.',
        warn: true,
      }
    default:
      return null
  }
}
