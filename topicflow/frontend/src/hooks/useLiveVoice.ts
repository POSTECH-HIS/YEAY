// Live Voice Lab state: connection, microphone, transcript (partial vs final), metrics and event log.
// Audio stays in the browser until it is sent as PCM frames; nothing is recorded locally.

import { authHeaders } from '../api/auth'
import { useCallback, useEffect, useRef, useState } from 'react'
import workletUrl from '../audio/pcmCapture.worklet.ts?worker&url'
import { LevelStore } from '../audio/levelStore'
import { MicCapture, MicError, browserEnv, listMicrophones, microphonePermission, type CaptureInfo, type PermissionStatus } from '../audio/micCapture'
import {
  LiveVoiceClient,
  liveVoiceUrl,
  type DiarizationInfo,
  type Language,
  type ServerEvent,
  type SpeakerFields,
  type SpeakerSegment,
  type SpeakerStatus,
  type VadParams,
} from '../voice/liveVoiceClient'
import { applyCueEvent, emptyCueModel, fromSnapshot, type CueConfig, type CueEvent, type CueModel, type CueSnapshot } from '../voice/cueModel'

export const CHUNK_MS = 40
const MAX_LOG = 400

export type ConnState = 'disconnected' | 'connecting' | 'connected' | 'stopping'
export type MicState = 'off' | 'starting' | 'on'

export interface Utterance {
  key: string // session_id/utterance_id (utterance ids restart in every session)
  sessionId: string | null
  id: string
  startMs: number
  endMs: number | null
  text: string
  final: boolean
  revision: number
  language: string | null
  serverLatencyMs?: number // VAD end decision -> final sent (server clock)
  sttMs?: number
  queueMs?: number
  clientLatencyMs?: number | null // triggering frame sent -> final received (this browser's clock)
  decisionDelayMs?: number // audio time between utterance end and the end decision
  empty?: string // reason if no text came out
  // automatic speaker detection (absent when off for the session)
  speakerId?: string // "A" | "B" | "unknown"
  speakerStatus?: SpeakerStatus
  speakerConfidence?: number | null
  speakerReason?: string | null
  overlapMs?: number
  segments?: SpeakerSegment[]
  diarWaitMs?: number
  revisedFrom?: { speakerId: string; status: SpeakerStatus } // model revision (speaker.revised)
  correctedSpeaker?: 'A' | 'B' | 'unknown' | null // researcher correction (stored separately on the server)
}

export type CorrectionLabel = 'A' | 'B' | 'unknown' | null

function speakerOf(e: SpeakerFields): Partial<Utterance> {
  if (e.speaker_id === undefined) return {}
  return {
    speakerId: e.speaker_id,
    speakerStatus: e.speaker_status,
    speakerConfidence: e.speaker_confidence ?? null,
    speakerReason: e.speaker_reason ?? null,
    overlapMs: e.overlap_ms,
    segments: e.speaker_segments,
  }
}

export interface SpeakerInfo {
  label: string
  modelSpeakers: number[]
  atMs: number
}

export interface LogEntry {
  at: string
  type: string
  sessionId: string | null
  utteranceId?: string
  detail?: string
  level: 'info' | 'warn' | 'error'
}

export interface ClientMetrics {
  inputSampleRate: number | null
  framesSent: number
  framesDropped: number
  sendIntervalMs: number | null
  bufferedBytes: number
  lastPartialClientMs: number | null
  lastPartialServerMs: number | null
  lastFinalClientMs: number | null
}

export interface VoiceStatus {
  available: boolean
  reason: string | null
  stt: { model: string; device: string; compute_type: string; state: string; error: string | null; load_ms: number | null; warmup_ms: number | null }
  language: Language
  vad: VadParams
  partial_interval_ms: number
  store_transcripts: boolean
  diarization?: { available: boolean; default_on: boolean; reason: string | null; model?: string; device?: string; state?: string; embed_model?: string | null; input_latency_ms?: number }
}

function clock(): string {
  const d = new Date()
  return `${d.toLocaleTimeString('en-GB', { hour12: false })}.${String(d.getMilliseconds()).padStart(3, '0')}`
}

function describe(e: ServerEvent): Pick<LogEntry, 'utteranceId' | 'detail' | 'level'> {
  switch (e.type) {
    case 'vad.speech_start':
      return { utteranceId: e.utterance_id, detail: `start ${e.start_ms} ms`, level: 'info' }
    case 'vad.speech_end':
      return { utteranceId: e.utterance_id, detail: `${e.start_ms}–${e.end_ms} ms, ${e.reason}, decided +${e.decision_delay_ms} ms`, level: 'info' }
    case 'transcript.partial':
      return { utteranceId: e.utterance_id, detail: `rev ${e.revision}, ${e.text.length} chars, stt ${e.stt_ms} ms`, level: 'info' }
    case 'transcript.final':
      return { utteranceId: e.utterance_id, detail: `${e.text.length} chars, ${e.language ?? '?'}, stt ${e.stt_ms} ms, queue ${e.queue_ms} ms, total ${e.latency_ms} ms`, level: 'info' }
    case 'transcript.empty':
      return { utteranceId: e.utterance_id, detail: e.reason, level: 'warn' }
    case 'session.error':
      return { detail: `${e.code}${e.fatal ? ' (fatal)' : ''}: ${e.message}`, level: 'error' }
    case 'session.ready':
      return { detail: `stt ${String(e.stt.model)} on ${String(e.stt.device)} (${String(e.stt.state)}), lang ${e.language}`, level: 'info' }
    case 'session.configured':
      return { detail: `lang ${e.language}, silence ${e.vad.min_silence_ms} ms, threshold ${e.vad.threshold}`, level: 'info' }
    case 'session.stopped':
      return { detail: `${e.reason}, ${e.utterances} utterances, ${(e.audio_ms / 1000).toFixed(1)} s audio`, level: 'info' }
    case 'audio.status':
      return { detail: e.state, level: 'info' }
    case 'speaker.registered':
      return {
        detail: e.alias
          ? `model speaker ${e.model_speaker} = ${e.speaker_id} (same voice, sim ${e.similarity}) at ${(e.at_ms / 1000).toFixed(1)} s`
          : `${e.speaker_id} = model speaker ${e.model_speaker} at ${(e.at_ms / 1000).toFixed(1)} s (${e.speakers} speakers)`,
        level: 'info',
      }
    case 'speaker.change':
      return { detail: `${e.from ?? '—'} → ${e.to} at ${(e.at_ms / 1000).toFixed(1)} s`, level: 'info' }
    case 'speaker.revised':
      return { utteranceId: e.utterance_id, detail: `${e.previous.speaker_id}/${e.previous.speaker_status} → ${e.speaker_id}/${e.speaker_status} (+${e.label_latency_ms} ms)`, level: 'warn' }
    case 'diarization.status':
      return { detail: `${e.state}: ${e.reason}`, level: 'error' }
  }
}

export function useLiveVoice(onFinal?: (u: Utterance) => void, onSpeakerUpdate?: (u: Utterance) => void) {
  const [status, setStatus] = useState<VoiceStatus | null>(null)
  const [conn, setConn] = useState<ConnState>('disconnected')
  const [mic, setMic] = useState<MicState>('off')
  const [permission, setPermission] = useState<PermissionStatus>('unknown')
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([])
  const [deviceId, setDeviceId] = useState<string>('')
  const [captureInfo, setCaptureInfo] = useState<CaptureInfo | null>(null)
  const [language, setLanguageState] = useState<Language>('auto')
  const [vad, setVad] = useState<VadParams | null>(null)
  const [sessionId, setSessionId] = useState<string | null>(null)
  const [utterances, setUtterances] = useState<Utterance[]>([])
  const [levelStore] = useState(() => new LevelStore()) // not React state: see audio/levelStore.ts
  const [server, setServer] = useState<Record<string, unknown>>({})
  const [client, setClient] = useState<ClientMetrics>({ inputSampleRate: null, framesSent: 0, framesDropped: 0, sendIntervalMs: null, bufferedBytes: 0, lastPartialClientMs: null, lastPartialServerMs: null, lastFinalClientMs: null })
  const [log, setLog] = useState<LogEntry[]>([])
  const [error, setError] = useState<string | null>(null)
  const [diarWanted, setDiarWantedState] = useState<boolean | null>(null) // null = server default
  const [diar, setDiar] = useState<DiarizationInfo | null>(null) // what the current session got
  const [diarFailed, setDiarFailed] = useState<string | null>(null)
  const [speakers, setSpeakers] = useState<SpeakerInfo[]>([])
  const [cue, setCue] = useState<CueModel>(emptyCueModel)
  const [cueClientMs, setCueClientMs] = useState<number | null>(null)
  const cueRef = useRef<CueModel>(cue)
  const cueWanted = useRef<Partial<CueConfig>>({}) // settings chosen before connecting (sent in session.start)
  const finalAt = useRef(new Map<string, number>()) // voice utterance_id -> when its final arrived (this clock)

  const clientRef = useRef<LiveVoiceClient | null>(null)
  const micRef = useRef<MicCapture | null>(null)
  const onFinalRef = useRef(onFinal)
  const onSpeakerRef = useRef(onSpeakerUpdate)
  const utterancesRef = useRef<Utterance[]>([])
  const diarWantedRef = useRef<boolean | null>(null)
  const finalIds = useRef(new Set<string>())
  const vadRef = useRef<VadParams | null>(null)
  const languageRef = useRef<Language>('auto')
  useEffect(() => {
    onFinalRef.current = onFinal
    onSpeakerRef.current = onSpeakerUpdate
  }, [onFinal, onSpeakerUpdate])
  useEffect(() => {
    utterancesRef.current = utterances
  }, [utterances])
  useEffect(() => {
    cueRef.current = cue
  }, [cue])

  const addLog = useCallback((entry: Omit<LogEntry, 'at'>) => {
    setLog((prev) => [...prev.slice(-(MAX_LOG - 1)), { at: clock(), ...entry }])
  }, [])

  // ---- server status (model loading state), devices, permission ----
  const loadStatus = useCallback(async () => {
    try {
      const res = await fetch('/api/voice/status', { cache: 'no-store', headers: authHeaders() })
      if (!res.ok) throw new Error(`status ${res.status}`) // an error body is not a VoiceStatus
      const body = (await res.json()) as VoiceStatus
      setStatus(body)
      setVad((v) => v ?? body.vad)
      vadRef.current = vadRef.current ?? body.vad
      return body
    } catch {
      setStatus(null)
      return null
    }
  }, [])

  const refreshDevices = useCallback(async () => {
    setPermission(await microphonePermission())
    setDevices(await listMicrophones())
  }, [])

  useEffect(() => {
    void loadStatus()
    void refreshDevices()
    const onChange = () => void refreshDevices()
    navigator.mediaDevices?.addEventListener('devicechange', onChange)
    return () => navigator.mediaDevices?.removeEventListener('devicechange', onChange)
  }, [loadStatus, refreshDevices])

  useEffect(() => {
    if (status?.stt.state !== 'loading') return
    const timer = window.setInterval(() => void loadStatus(), 2000)
    return () => window.clearInterval(timer)
  }, [status?.stt.state, loadStatus])

  // ---- event handling ----
  const handleCueEvent = useCallback(
    (e: CueEvent, receivedAt: number) => {
      setCue((m) => applyCueEvent(m, e, receivedAt))
      if (e.type === 'cue.decision') {
        if (e.outcome === 'displayed' && e.trigger_utterance_id) {
          const src = cueRef.current.utterances.find((u) => u.id === e.trigger_utterance_id)?.source_id
          const at = src ? finalAt.current.get(src) : undefined
          if (at !== undefined) setCueClientMs(Math.round(receivedAt - at))
        }
        const lat = [e.decision_ms != null ? `decision ${e.decision_ms} ms` : null, e.generation_ms != null ? `cue ${e.generation_ms} ms` : null, e.event_to_display_ms != null ? `to display ${e.event_to_display_ms} ms` : null]
        // metadata only (no cue text, no model reason): same policy as the rest of this log
        addLog({ type: 'cue.decision', sessionId: null, utteranceId: e.trigger_utterance_id ?? undefined, detail: [e.trigger, e.stage, e.decision, e.outcome, e.suppression, e.stage === 'llm' ? null : e.reason, ...lat].filter(Boolean).join(' · '), level: e.outcome === 'error' ? 'error' : e.outcome === 'displayed' ? 'warn' : 'info' })
      } else if (e.type === 'cue.update') {
        addLog({ type: 'cue.update', sessionId: null, detail: `${e.id} ${e.state} · ${e.category}${e.end_reason ? ` · ${e.end_reason}` : ''}`, level: 'info' })
      }
    },
    [addLog],
  )

  const handleEvent = useCallback(
    (e: ServerEvent, receivedAt: number) => {
      const raw = e as unknown as { type: string; session_id?: string }
      if (raw.type.startsWith('cue.')) {
        handleCueEvent(e as unknown as CueEvent, receivedAt)
        return
      }
      const c = clientRef.current
      if (e.type !== 'audio.status' || e.state === 'started') addLog({ type: e.type, sessionId: e.session_id, ...describe(e) })
      switch (e.type) {
        case 'session.ready':
          setSessionId(e.session_id)
          setVad(e.vad)
          setDiar(e.diarization ?? null)
          setDiarFailed(null)
          setSpeakers([])
          finalAt.current.clear()
          setCueClientMs(null)
          {
            const snap = (e as unknown as { cue?: CueSnapshot | null }).cue
            setCue(snap ? fromSnapshot(snap, receivedAt) : { ...emptyCueModel(), available: false })
          }
          break
        case 'session.configured':
          setVad(e.vad)
          setLanguageState(e.language)
          break
        case 'audio.status':
          if (e.state !== 'started') setServer(e as Record<string, unknown>)
          break
        case 'vad.speech_start':
          setUtterances((prev) => [...prev, { key: `${e.session_id}/${e.utterance_id}`, sessionId: e.session_id, id: e.utterance_id, startMs: e.start_ms, endMs: null, text: '', final: false, revision: 0, language: null }])
          break
        case 'vad.speech_end':
          setUtterances((prev) => prev.map((u) => (u.key === `${e.session_id}/${e.utterance_id}` && !u.final ? { ...u, endMs: e.end_ms, decisionDelayMs: e.decision_delay_ms } : u)))
          break
        case 'transcript.partial':
          // Provisional: replace the in-progress text of this utterance; ignore late or stale revisions
          setUtterances((prev) => prev.map((u) => (u.key === `${e.session_id}/${e.utterance_id}` && !u.final && e.revision > u.revision ? { ...u, text: e.text, revision: e.revision, language: e.language, ...speakerOf(e) } : u)))
          setClient((m) => ({ ...m, lastPartialClientMs: c?.sinceSent(e.audio_seq, receivedAt) ?? null, lastPartialServerMs: e.latency_ms }))
          break
        case 'transcript.final': {
          const key = `${e.session_id}/${e.utterance_id}`
          if (finalIds.current.has(key)) break // committed exactly once
          finalIds.current.add(key)
          finalAt.current.set(e.utterance_id, receivedAt)
          const clientMs = c?.sinceSent(e.trigger_seq, receivedAt) ?? null
          const committed: Utterance = {
            key, sessionId: e.session_id, id: e.utterance_id, startMs: e.start_ms, endMs: e.end_ms, text: e.text, final: true, revision: Number.MAX_SAFE_INTEGER,
            language: e.language, serverLatencyMs: e.latency_ms, sttMs: e.stt_ms, queueMs: e.queue_ms, clientLatencyMs: clientMs,
            ...speakerOf(e), diarWaitMs: e.diar_wait_ms,
          }
          setUtterances((prev) =>
            prev.some((u) => u.key === key)
              ? prev.map((u) => (u.key === key ? { ...committed, decisionDelayMs: u.decisionDelayMs } : u))
              : [...prev, committed],
          )
          setClient((m) => ({ ...m, lastFinalClientMs: clientMs }))
          onFinalRef.current?.(committed)
          break
        }
        case 'speaker.revised': {
          // Same utterance id; the committed text is unchanged, only its speaker evidence improved
          const key = `${e.session_id}/${e.utterance_id}`
          const old = utterancesRef.current.find((u) => u.key === key)
          if (!old) break
          const updated: Utterance = { ...old, ...speakerOf(e), revisedFrom: { speakerId: e.previous.speaker_id, status: e.previous.speaker_status } }
          setUtterances((prev) => prev.map((u) => (u.key === key ? updated : u)))
          onSpeakerRef.current?.(updated)
          break
        }
        case 'speaker.registered':
          setSpeakers((prev) => {
            const found = prev.find((sp) => sp.label === e.speaker_id)
            if (found) return prev.map((sp) => (sp === found ? { ...sp, modelSpeakers: [...sp.modelSpeakers, e.model_speaker] } : sp))
            return [...prev, { label: e.speaker_id, modelSpeakers: [e.model_speaker], atMs: e.at_ms }]
          })
          break
        case 'diarization.status':
          setDiarFailed(e.reason)
          break
        case 'transcript.empty':
          setUtterances((prev) => prev.map((u) => (u.key === `${e.session_id}/${e.utterance_id}` && !u.final ? { ...u, final: true, text: '', empty: e.reason } : u)))
          break
        case 'session.error':
          if (e.fatal) setError(e.message)
          break
        case 'session.stopped':
          setServer((s) => ({ ...s, ...e.metrics }))
          clientRef.current?.close()
          break
      }
    },
    [addLog, handleCueEvent],
  )

  // Client-side metrics refresh (cheap; avoids a React update per audio frame)
  useEffect(() => {
    if (conn === 'disconnected') return
    const timer = window.setInterval(() => {
      const c = clientRef.current
      if (!c) return
      setClient((m) => ({ ...m, framesSent: c.framesSent, framesDropped: c.framesDropped, sendIntervalMs: c.sendIntervalMs, bufferedBytes: c.bufferedAmount }))
    }, 500)
    return () => window.clearInterval(timer)
  }, [conn])

  // ---- actions ----
  const stopMicOnly = useCallback(async () => {
    const m = micRef.current
    micRef.current = null
    if (m) await m.stop()
    setMic('off')
    levelStore.set(0, 0)
  }, [levelStore])

  const connect = useCallback(async () => {
    if (clientRef.current) return
    setError(null)
    setConn('connecting')
    const c = new LiveVoiceClient(liveVoiceUrl(), {
      onEvent: handleEvent,
      onClose: (code) => {
        if (clientRef.current === c) clientRef.current = null
        setConn('disconnected')
        void stopMicOnly()
        addLog({ type: 'websocket.closed', sessionId: null, detail: `code ${code}`, level: code === 1000 ? 'info' : 'warn' })
      },
    })
    clientRef.current = c
    try {
      await c.connect({
        language: languageRef.current,
        vad: vadRef.current ?? undefined,
        ...(diarWantedRef.current === null ? {} : { diarization: diarWantedRef.current }),
        ...(Object.keys(cueWanted.current).length ? { cue: cueWanted.current } : {}),
        client: { chunk_ms: CHUNK_MS },
      })
      setConn('connected')
      addLog({ type: 'websocket.open', sessionId: null, level: 'info' })
    } catch {
      clientRef.current = null
      setConn('disconnected')
      setError('음성 서버(WebSocket)에 연결하지 못했어요. 백엔드와 SSH 터널을 확인해 주세요.')
    }
  }, [handleEvent, stopMicOnly, addLog])

  const startMic = useCallback(async () => {
    if (micRef.current) return
    setError(null)
    if (!clientRef.current) await connect()
    if (!clientRef.current) return
    setMic('starting')
    const capture = new MicCapture(browserEnv(workletUrl))
    micRef.current = capture
    try {
      const info = await capture.start(
        {
          onChunk: (pcm) => clientRef.current?.sendAudio(pcm),
          onLevel: (lv, peak) => levelStore.set(lv, peak),
          onEnded: () => {
            micRef.current = null
            setMic('off')
            setError('마이크 연결이 끊겼어요(장치 분리 또는 권한 해제).')
            addLog({ type: 'mic.ended', sessionId: null, detail: 'device ended', level: 'error' })
            clientRef.current?.stop()
          },
        },
        { deviceId: deviceId || undefined, chunkMs: CHUNK_MS },
      )
      setCaptureInfo(info)
      setClient((m) => ({ ...m, inputSampleRate: info.inputSampleRate }))
      setMic('on')
      addLog({ type: 'mic.started', sessionId: null, detail: `${info.inputSampleRate} Hz → 16000 Hz, ${CHUNK_MS} ms chunks`, level: 'info' })
      void refreshDevices() // labels become available after permission is granted
    } catch (err) {
      if (micRef.current !== capture) return // stopped (disconnect, unmount) while starting: nothing to report
      micRef.current = null
      setMic('off')
      setError(err instanceof MicError ? err.message : '마이크를 시작하지 못했어요.')
      addLog({ type: 'mic.error', sessionId: null, detail: err instanceof MicError ? err.code : 'failed', level: 'error' })
      void refreshDevices()
    }
  }, [connect, deviceId, refreshDevices, addLog, levelStore])

  /** Stop the microphone and end the session gracefully (server finalizes the utterance in progress). */
  const stopMic = useCallback(async () => {
    await stopMicOnly()
    addLog({ type: 'mic.stopped', sessionId: null, level: 'info' })
    if (clientRef.current) {
      setConn('stopping')
      clientRef.current.stop()
    }
  }, [stopMicOnly, addLog])

  /** Close immediately (the server still commits the utterance in progress, but sends nothing more). */
  const disconnect = useCallback(async () => {
    await stopMicOnly()
    clientRef.current?.close()
    clientRef.current = null
    setConn('disconnected')
  }, [stopMicOnly])

  const setLanguage = useCallback((lang: Language) => {
    languageRef.current = lang
    setLanguageState(lang)
    clientRef.current?.configure({ language: lang })
  }, [])

  const applyVad = useCallback((params: VadParams) => {
    vadRef.current = params
    setVad(params)
    clientRef.current?.configure({ vad: params })
  }, [])

  const setDiarWanted = useCallback((on: boolean) => {
    diarWantedRef.current = on
    setDiarWantedState(on) // applies to the next connection (a session keeps one speaker model)
  }, [])

  /** Researcher correction of a committed utterance's speaker (null removes it). Stored next to the model's
   *  prediction; it does not change the session's speaker identities. */
  const correctSpeaker = useCallback(
    async (u: Utterance, label: CorrectionLabel): Promise<boolean> => {
      if (!u.sessionId || !u.final) return false
      try {
        const res = await fetch(`/api/voice/sessions/${encodeURIComponent(u.sessionId)}/utterances/${encodeURIComponent(u.id)}/speaker`, {
          method: 'POST',
          headers: authHeaders(true),
          body: JSON.stringify({ speaker: label }),
        })
        if (!res.ok) throw new Error(String(res.status))
        const updated: Utterance = { ...u, correctedSpeaker: label }
        setUtterances((prev) => prev.map((x) => (x.key === u.key ? updated : x)))
        addLog({ type: 'speaker.corrected', sessionId: u.sessionId, utteranceId: u.id, detail: `model ${u.speakerId ?? '—'} → researcher ${label ?? '(cleared)'}`, level: 'warn' })
        onSpeakerRef.current?.(updated)
        return true
      } catch {
        setError('화자 수정을 저장하지 못했어요 (서버 저장이 꺼져 있거나 연결 문제).')
        return false
      }
    },
    [addLog],
  )

  // ---- Cue Engine controls (over this session's WebSocket) ----
  const cueConfig = useCallback((update: Partial<CueConfig>) => {
    cueWanted.current = { ...cueWanted.current, ...update }
    setCue((m) => ({ ...m, config: { ...m.config, ...update } })) // immediate feedback; the server echoes cue.config
    clientRef.current?.send({ type: 'cue.config', ...update })
  }, [])
  const cueAction = useCallback((type: 'cue.trigger' | 'cue.force' | 'cue.dismiss' | 'cue.reset') => {
    clientRef.current?.send({ type })
  }, [])

  const clearDisplay = useCallback(() => {
    setUtterances((prev) => prev.filter((u) => !u.final)) // keep the utterance in progress
    setLog([])
  }, [])

  // Release everything when the view unmounts
  useEffect(
    () => () => {
      void micRef.current?.stop()
      clientRef.current?.close()
    },
    [],
  )

  return {
    status,
    conn,
    mic,
    permission,
    devices,
    deviceId,
    setDeviceId,
    captureInfo,
    language,
    setLanguage,
    vad,
    applyVad,
    sessionId,
    utterances,
    levelStore,
    server,
    client,
    log,
    error,
    dismissError: () => setError(null),
    connect,
    disconnect,
    startMic,
    stopMic,
    clearDisplay,
    diarWanted: diarWanted ?? status?.diarization?.default_on ?? false,
    setDiarWanted,
    diar,
    diarFailed,
    speakers,
    correctSpeaker,
    cue,
    cueClientMs,
    cueConfig,
    cueAction,
  }
}
