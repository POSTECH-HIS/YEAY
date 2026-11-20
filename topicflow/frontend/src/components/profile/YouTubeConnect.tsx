// Connect a person's YouTube account (OAuth, youtube.readonly) to a profile slot, see what was read, re-sync, disconnect
// (optionally deleting what was read). The records go into the same interest profiler as the Takeout watch history.
// Each person signs in with their own Google account; the browser only ever sees the Google consent URL.

import { useCallback, useEffect, useState } from 'react'
import { api, errorMessage, type YouTubeConfig, type YouTubeSlotStatus } from '../../api/client'
import { revocationNotice } from '../../api/revocation'
import { bi, koOf, parts, plain, serverText } from '../../i18n'
import { B, Tx } from '../Tx'

const COUNT_LABEL: Record<string, string> = {
  subscription: bi('구독 채널', 'Subscribed channels'), liked_video: bi('좋아요 영상', 'Liked videos'),
  playlist_item: bi('재생목록 영상', 'Playlist videos'), playlists: bi('내 재생목록', 'My playlists'),
}
const SYNC_ERROR: Record<string, string> = {
  reconnect_required: bi('연결이 만료되었어요(테스트 모드 앱은 7일). 다시 연결해 주세요.', 'The connection expired (7 days for an app in test mode). Please connect again.'),
  quota_exceeded: bi('YouTube API 일일 할당량을 넘었어요.', 'The daily YouTube API quota is used up.'),
  api_disabled: bi('Google Cloud 프로젝트에서 YouTube Data API v3가 사용 설정되어 있지 않아요.', 'YouTube Data API v3 is not enabled in the Google Cloud project.'),
  forbidden: bi('YouTube가 접근을 거부했어요.', 'YouTube refused access.'),
  unauthorized: bi('권한이 없어요. 다시 연결해 주세요.', 'Not authorised. Please connect again.'),
}

/** "구독 채널 12 · 좋아요 영상 30" in both languages (unknown keys as they are). */
function countLine(counts: Record<string, number>): string {
  const line = (pick: (s: string) => string) => Object.entries(counts).map(([k, v]) => `${COUNT_LABEL[k] ? pick(COUNT_LABEL[k]) : k} ${v}`).join(' · ')
  return bi(line(koOf), line((s) => parts(s).en))
}

export function YouTubeConnect({ slotId, slotName, returnTo, compact = false }: { slotId: string | null; slotName?: string; returnTo: string; compact?: boolean }) {
  const [config, setConfig] = useState<YouTubeConfig | null>(null)
  const [status, setStatus] = useState<YouTubeSlotStatus | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<{ text: string; warn: boolean } | null>(null) // Google's answer to the last disconnect
  const load = useCallback(async () => {
    try {
      const [c, st] = await Promise.all([api.youtubeConfig(), api.youtubeStatus()])
      setConfig(c)
      setStatus(st.slots.find((x) => x.slot_id === slotId) ?? null)
    } catch (e) {
      setError(errorMessage(e))
    }
  }, [slotId])
  useEffect(() => {
    const first = window.setTimeout(() => void load(), 0)
    const id = window.setInterval(() => void load(), 5000) // shows sync progress after the redirect back
    return () => {
      window.clearTimeout(first)
      window.clearInterval(id)
    }
  }, [load])
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true)
    try {
      await fn()
      await load()
      setError(null)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const disconnect = (erase: boolean) => run(async () => {
    const r = await api.youtubeDisconnect(slotId!, erase)
    setNotice(revocationNotice(r.google_revocation))
  })
  const connect = () => run(async () => {
    const r = await api.youtubeStart(slotId ? { slot_id: slotId, return_to: returnTo } : { name: slotName ?? '', return_to: returnTo })
    window.location.assign(r.auth_url) // Google sign-in with this person's own account
  })
  if (!config) return null
  if (!config.configured) {
    return <p className="op-small">{config.profiles_enabled
      ? <B ko="Google OAuth 클라이언트가 없어 YouTube 계정을 연결할 수 없어요." en="No Google OAuth client is set up, so a YouTube account can't be connected." />
      : <B ko="YouTube 계정 연결은 접근 토큰(TOPICFLOW_ACCESS_TOKEN)이 설정된 서버에서만 쓸 수 있어요." en="Connecting a YouTube account needs a server with an access token (TOPICFLOW_ACCESS_TOKEN) set." />}</p>
  }
  const sync = status?.last_sync
  return (
    <div className={`yt ${compact ? 'yt--compact' : ''}`}>
      {status?.connected ? (
        <>
          <span className="ph-badge ph-badge--live"><B ko="YouTube 연결됨" en="YouTube connected" inline />{status.channel_title ? ` · ${status.channel_title}` : ''}</span>
          {status.syncing && <span className="op-small"><B ko="데이터 읽는 중…" en="Reading data…" inline /></span>}
          {sync?.status === 'ok' && <span className="op-small"><Tx inline>{countLine(sync.counts ?? {})}</Tx> ({new Date(sync.at).toLocaleString()})</span>}
          {sync?.status === 'empty' && <span className="op-small"><B ko="읽을 수 있는 구독·좋아요·재생목록이 없어요 (비공개 설정일 수 있어요)." en="No readable subscriptions, likes or playlists (they may be private)." /></span>}
          {sync?.status === 'error' && <span className="op-warn"><Tx>{SYNC_ERROR[sync.error ?? ''] ?? serverText(sync.error)}</Tx></span>}
          <button type="button" className="btn btn--ghost btn--small" disabled={busy || status.syncing || !slotId} onClick={() => void run(() => api.youtubeSync(slotId!))}><B ko="다시 읽기" en="Read again" inline /></button>
          <button type="button" className="btn btn--ghost btn--small" disabled={busy || !slotId}
            onClick={() => window.confirm(plain(bi('YouTube 계정 연결을 해제할까요? Google의 권한도 취소돼요. 이미 읽은 기록은 남아요(‘예전 연결’로 표시).', 'Disconnect the YouTube account? The Google permission is revoked too. Records already read stay (marked as an earlier connection).'))) && void disconnect(false)}><B ko="연결 해제" en="Disconnect" inline /></button>
          <button type="button" className="btn btn--ghost btn--small" disabled={busy || !slotId}
            onClick={() => window.confirm(plain(bi('연결을 해제하고, 계정 연결로 읽은 기록(구독·좋아요·재생목록)도 서버에서 지울까요? Takeout 시청 기록이 있으면 그것만으로 다시 분석해요.', 'Disconnect and also delete the records read from the account (subscriptions, likes, playlists) from the server? If there is a Takeout watch history, the profile is analysed again from that alone.'))) && void disconnect(true)}><B ko="해제하고 기록 삭제" en="Disconnect & delete records" inline /></button>
        </>
      ) : (
        <button type="button" className="btn btn--small" disabled={busy} onClick={() => void connect()}>
          {slotId ? <B ko="YouTube 계정 연결" en="Connect YouTube account" inline />
            : <>{slotName ? `${slotName} ` : ''}<B ko="YouTube 계정 연결 (새 프로필)" en="Connect YouTube account (new profile)" inline /></>}
        </button>
      )}
      {!compact && <p className="op-small"><B ko="본인 Google 계정으로 로그인해 읽기 권한(youtube.readonly, 읽기만)에 동의하면 구독 채널·좋아요 영상·내 재생목록을 읽어 Takeout 시청 기록과 함께 분석해요. 시청 기록·검색 기록·나중에 볼 동영상은 API로 읽을 수 없어요. 토큰은 서버에만 저장되고 화면에는 오지 않아요. 테스트 모드 앱은 7일 뒤 다시 연결해야 해요."
        en="Sign in with your own Google account and allow read access (youtube.readonly, read only): your subscriptions, liked videos and playlists are read and analysed together with the Takeout watch history. Watch history, search history and Watch Later can't be read through the API. The token is stored only on the server and never reaches this screen. An app in test mode must be reconnected after 7 days." /></p>}
      {notice && <span className={notice.warn ? 'op-warn' : 'op-small'} role="status"><Tx>{serverText(notice.text)}</Tx></span>}
      {error && <span className="op-warn"><Tx>{serverText(error)}</Tx></span>}
    </div>
  )
}
