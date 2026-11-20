// The phone's microphone stream: one Live Voice WebSocket, the microphone, and the transcript in progress.
// Audio stays in the browser until it is sent as PCM frames; nothing is recorded locally. Speaker attribution and the
// shared session's turns happen on the server (chat/voice_bridge.py): this hook only shows what is being said now.

import { useCallback, useEffect, useRef, useState } from 'react'
import workletUrl from '../audio/pcmCapture.worklet.ts?worker&url'
import { MicCapture, MicError, browserEnv } from '../audio/micCapture'
import { LiveVoiceClient, liveVoiceUrl, type Language, type ServerEvent } from '../voice/liveVoiceClient'
import { applyTranscript, type Utterance } from '../voice/transcript'
import { bi, serverText } from '../i18n.ts'

export const CHUNK_MS = 40

export type ConnState = 'disconnected' | 'connecting' | 'connected' | 'stopping'
export type MicState = 'off' | 'starting' | 'on'

/** onFinal: called when an utterance is committed (the phone measures silence from it). */
export function useLiveVoice(onFinal?: () => void) {
  const [conn, setConn] = useState<ConnState>('disconnected')
  const [mic, setMic] = useState<MicState>('off')
  const [sessionId, setSessionId] = useState<string | null>(null)
  const [utterances, setUtterances] = useState<Utterance[]>([])
  const [error, setError] = useState<string | null>(null)
  const clientRef = useRef<LiveVoiceClient | null>(null)
  const micRef = useRef<MicCapture | null>(null)
  const languageRef = useRef<Language>('auto')
  const onFinalRef = useRef(onFinal)
  useEffect(() => {
    onFinalRef.current = onFinal
  }, [onFinal])

  const handleEvent = useCallback((e: ServerEvent) => {
    switch (e.type) {
      case 'session.ready':
        setSessionId(e.session_id)
        setUtterances([])
        break
      case 'session.error':
        if (e.fatal) setError(serverText(e.message))
        break
      case 'session.stopped':
        clientRef.current?.close()
        break
      default:
        setUtterances((prev) => applyTranscript(prev, e))
        if (e.type === 'transcript.final') onFinalRef.current?.()
    }
  }, [])

  const stopMicOnly = useCallback(async () => {
    const m = micRef.current
    micRef.current = null
    if (m) await m.stop()
    setMic('off')
  }, [])

  const connect = useCallback(async () => {
    if (clientRef.current) return
    setError(null)
    setConn('connecting')
    const c = new LiveVoiceClient(liveVoiceUrl(), {
      onEvent: handleEvent,
      onClose: () => {
        if (clientRef.current === c) clientRef.current = null
        setConn('disconnected')
        void stopMicOnly()
      },
    })
    clientRef.current = c
    try {
      await c.connect({ language: languageRef.current, client: { chunk_ms: CHUNK_MS } })
      setConn('connected')
    } catch {
      clientRef.current = null
      setConn('disconnected')
      setError(bi('음성 서버(WebSocket)에 연결하지 못했어요. 백엔드와 포트 포워딩을 확인해 주세요.', "Couldn't connect to the voice server (WebSocket). Check the backend and port forwarding."))
    }
  }, [handleEvent, stopMicOnly])

  const startMic = useCallback(async () => {
    if (micRef.current) return
    setError(null)
    if (!clientRef.current) await connect()
    if (!clientRef.current) return
    setMic('starting')
    const capture = new MicCapture(browserEnv(workletUrl))
    micRef.current = capture
    try {
      await capture.start(
        {
          onChunk: (pcm) => clientRef.current?.sendAudio(pcm),
          onLevel: () => undefined,
          onEnded: () => {
            micRef.current = null
            setMic('off')
            setError(bi('마이크 연결이 끊겼어요(장치 분리 또는 권한 해제).', 'The microphone was disconnected (device removed or permission revoked).'))
            clientRef.current?.stop()
          },
        },
        { chunkMs: CHUNK_MS },
      )
      setMic('on')
    } catch (err) {
      if (micRef.current !== capture) return // stopped (disconnect, unmount) while starting: nothing to report
      micRef.current = null
      setMic('off')
      setError(err instanceof MicError ? err.message : bi('마이크를 시작하지 못했어요.', "Couldn't start the microphone."))
    }
  }, [connect])

  /** Stop the microphone and end the session gracefully (the server finalizes the utterance in progress). */
  const stopMic = useCallback(async () => {
    await stopMicOnly()
    if (clientRef.current) {
      setConn('stopping')
      clientRef.current.stop()
    }
  }, [stopMicOnly])

  const setLanguage = useCallback((lang: Language) => {
    languageRef.current = lang
    clientRef.current?.configure({ language: lang })
  }, [])

  // Release everything when the view unmounts
  useEffect(
    () => () => {
      void micRef.current?.stop()
      clientRef.current?.close()
    },
    [],
  )

  return { conn, mic, sessionId, utterances, error, dismissError: () => setError(null), startMic, stopMic, setLanguage }
}
