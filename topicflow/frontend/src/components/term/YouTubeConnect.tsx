// Connect a person's YouTube account (OAuth, youtube.readonly) to a profile slot, see what was read, re-sync, disconnect
// (optionally deleting what was read). The records go into the same interest profiler as the Takeout watch history.
// Each person signs in with their own Google account; the browser only ever sees the Google consent URL.

import { useCallback, useEffect, useState } from 'react'
import { api, errorMessage, type YouTubeConfig, type YouTubeSlotStatus } from '../../api/client'
import { revocationNotice } from '../../api/revocation'

const COUNT_LABEL: Record<string, string> = { subscription: '구독 채널', liked_video: '좋아요 영상', playlist_item: '재생목록 영상', playlists: '내 재생목록' }
const SYNC_ERROR: Record<string, string> = {
  reconnect_required: '연결이 만료되었어요(테스트 모드 앱은 7일). 다시 연결해 주세요.',
  quota_exceeded: 'YouTube API 일일 할당량을 넘었어요.',
  api_disabled: 'Google Cloud 프로젝트에서 YouTube Data API v3가 사용 설정되어 있지 않아요.',
  forbidden: 'YouTube가 접근을 거부했어요.',
  unauthorized: '권한이 없어요. 다시 연결해 주세요.',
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
    return <p className="op-small">{config.profiles_enabled ? 'Google OAuth 클라이언트가 없어 YouTube 계정을 연결할 수 없어요.' : 'YouTube 계정 연결은 접근 토큰(TOPICFLOW_ACCESS_TOKEN)이 설정된 서버에서만 쓸 수 있어요.'}</p>
  }
  const sync = status?.last_sync
  return (
    <div className={`yt ${compact ? 'yt--compact' : ''}`}>
      {status?.connected ? (
        <>
          <span className="ph-badge ph-badge--live">YouTube 연결됨{status.channel_title ? ` · ${status.channel_title}` : ''}</span>
          {status.syncing && <span className="op-small">데이터 읽는 중…</span>}
          {sync?.status === 'ok' && <span className="op-small">{Object.entries(sync.counts ?? {}).map(([k, v]) => `${COUNT_LABEL[k] ?? k} ${v}`).join(' · ')} ({new Date(sync.at).toLocaleString()})</span>}
          {sync?.status === 'empty' && <span className="op-small">읽을 수 있는 구독·좋아요·재생목록이 없어요 (비공개 설정일 수 있어요).</span>}
          {sync?.status === 'error' && <span className="op-warn">{SYNC_ERROR[sync.error ?? ''] ?? sync.error}</span>}
          <button type="button" className="btn btn--ghost btn--small" disabled={busy || status.syncing || !slotId} onClick={() => void run(() => api.youtubeSync(slotId!))}>다시 읽기</button>
          <button type="button" className="btn btn--ghost btn--small" disabled={busy || !slotId}
            onClick={() => window.confirm('YouTube 계정 연결을 해제할까요? Google의 권한도 취소돼요. 이미 읽은 기록은 남아요(‘예전 연결’로 표시).') && void disconnect(false)}>연결 해제</button>
          <button type="button" className="btn btn--ghost btn--small" disabled={busy || !slotId}
            onClick={() => window.confirm('연결을 해제하고, 계정 연결로 읽은 기록(구독·좋아요·재생목록)도 서버에서 지울까요? Takeout 시청 기록이 있으면 그것만으로 다시 분석해요.') && void disconnect(true)}>해제하고 기록 삭제</button>
        </>
      ) : (
        <button type="button" className="btn btn--small" disabled={busy} onClick={() => void connect()}>
          {slotId ? 'YouTube 계정 연결' : `${slotName ?? ''} YouTube 계정 연결 (새 프로필)`}
        </button>
      )}
      {!compact && <p className="op-small">본인 Google 계정으로 로그인해 읽기 권한(youtube.readonly, 읽기만)에 동의하면 구독 채널·좋아요 영상·내 재생목록을 읽어 Takeout 시청 기록과 함께 분석해요. 시청 기록·검색 기록·나중에 볼 동영상은 API로 읽을 수 없어요. 토큰은 서버에만 저장되고 화면에는 오지 않아요. 테스트 모드 앱은 7일 뒤 다시 연결해야 해요.</p>}
      {notice && <span className={notice.warn ? 'op-warn' : 'op-small'} role="status">{notice.text}</span>}
      {error && <span className="op-warn">{error}</span>}
    </div>
  )
}
