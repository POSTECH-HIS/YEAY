// WebSocket client for the Live Voice protocol v1 (see backend/app/voice/protocol.py).
// Sends [uint32 seq][PCM16] frames, applies backpressure by dropping frames when the socket buffer is full
// (the sequence number still advances, so the server counts the gap), and records send times per sequence
// number so latency can be measured on this clock when the server echoes audio_seq / trigger_seq.

import { accessToken } from '../api/auth.ts'
import { encodeFrame } from '../audio/pcm.ts'

export const PROTOCOL_VERSION = 1
export type Language = 'auto' | 'ko' | 'en'

export interface VadParams {
  threshold: number
  min_speech_ms: number
  min_silence_ms: number
  speech_pad_ms: number
  max_utterance_ms: number
}

export type SpeakerStatus = 'confirmed' | 'provisional' | 'unknown'

export interface SpeakerSegment {
  speaker: string // "A" | "B" | "unknown" | "overlap"
  start_ms: number
  end_ms: number
}

/** Present on partials/finals when automatic speaker detection is on for the session. */
export interface SpeakerFields {
  speaker_id?: string // "A" | "B" | "unknown"
  speaker_status?: SpeakerStatus
  speaker_confidence?: number | null
  speaker_reason?: string | null
  overlap_ms?: number
  speaker_segments?: SpeakerSegment[]
}

export interface DiarizationInfo {
  enabled: boolean
  reason: string | null
  max_speakers: number
  final_wait_ms: number
  model?: string
  device?: string
  state?: string
  input_latency_ms?: number
  embed_model?: string | null
  [k: string]: unknown
}

interface BaseEvent {
  protocol: number
  session_id: string | null
  event_seq: number
  server_time: string
}

export type ServerEvent = BaseEvent &
  (
    | { type: 'session.ready'; language: Language; vad: VadParams; stt: Record<string, unknown>; partial_interval_ms: number; limits: Record<string, number>; diarization?: DiarizationInfo }
    | { type: 'session.configured'; language: Language; vad: VadParams }
    | { type: 'audio.status'; state: 'started' | 'streaming' | 'waiting'; [metric: string]: unknown }
    | { type: 'vad.speech_start'; utterance_id: string; start_ms: number }
    | { type: 'vad.speech_end'; utterance_id: string; start_ms: number; end_ms: number; reason: string; decision_delay_ms: number; trigger_seq: number }
    | ({ type: 'transcript.partial'; utterance_id: string; revision: number; text: string; language: string | null; start_ms: number; end_ms: number; audio_seq: number; stt_ms: number; queue_ms: number; latency_ms: number } & SpeakerFields)
    | ({ type: 'transcript.final'; utterance_id: string; text: string; language: string | null; language_probability: number | null; start_ms: number; end_ms: number; end_reason: string; trigger_seq: number; stt_ms: number; queue_ms: number; latency_ms: number; event_time: string; diar_wait_ms?: number } & SpeakerFields)
    | { type: 'speaker.registered'; speaker_id: string; model_speaker: number; at_ms: number; alias: boolean; similarity: number | null; speakers: number }
    | { type: 'speaker.change'; from: string | null; to: string; at_ms: number }
    | ({ type: 'speaker.revised'; utterance_id: string; previous: { speaker_id: string; speaker_status: SpeakerStatus }; label_latency_ms: number } & Required<Pick<SpeakerFields, 'speaker_id' | 'speaker_status'>> & SpeakerFields)
    | { type: 'diarization.status'; state: string; reason: string }
    | { type: 'transcript.empty'; utterance_id: string; reason: string }
    | { type: 'session.error'; code: string; message: string; fatal: boolean }
    | { type: 'session.stopped'; reason: string; utterances: number; audio_ms: number; metrics: Record<string, unknown> }
  )

export interface ClientHandlers {
  onEvent(event: ServerEvent, receivedAt: number): void
  onClose(code: number, wasClean: boolean): void
}

const MAX_BUFFERED_BYTES = 64 * 1024 // ~2 s of 16 kHz PCM16; beyond this, drop frames instead of queueing
const SEND_TIME_HISTORY = 2048

export interface WebSocketLike {
  readyState: number
  bufferedAmount: number
  binaryType: BinaryType
  onopen: ((ev: Event) => void) | null
  onmessage: ((ev: MessageEvent) => void) | null
  onclose: ((ev: CloseEvent) => void) | null
  onerror: ((ev: Event) => void) | null
  send(data: string | ArrayBuffer): void
  close(code?: number): void
}

export class LiveVoiceClient {
  private readonly url: string
  private readonly handlers: ClientHandlers
  private readonly now: () => number
  private readonly factory: (url: string) => WebSocketLike
  private ws: WebSocketLike | null = null
  private seq = 0
  private sendTimes = new Map<number, number>()
  private lastSendAt: number | null = null
  framesSent = 0
  framesDropped = 0
  sendIntervalMs: number | null = null // EWMA of actual send intervals

  constructor(
    url: string,
    handlers: ClientHandlers,
    now: () => number = () => performance.now(),
    factory: (url: string) => WebSocketLike = (u) => new WebSocket(u),
  ) {
    this.url = url
    this.handlers = handlers
    this.now = now
    this.factory = factory
  }

  get connected(): boolean {
    return this.ws?.readyState === 1
  }

  get bufferedAmount(): number {
    return this.ws?.bufferedAmount ?? 0
  }

  /** Opens the socket and sends session.start; resolves when the socket is open. */
  connect(start: { language: Language; vad?: Partial<VadParams>; diarization?: boolean; cue?: Record<string, unknown>; client: { input_sample_rate?: number; chunk_ms: number } }): Promise<void> {
    return new Promise((resolve, reject) => {
      const ws = this.factory(this.url)
      ws.binaryType = 'arraybuffer'
      this.ws = ws
      this.seq = 0
      this.sendTimes.clear()
      ws.onopen = () => {
        const token = accessToken.get()
        ws.send(JSON.stringify({ type: 'session.start', protocol: PROTOCOL_VERSION, sample_rate: 16000, encoding: 'pcm_s16le', channels: 1, ...start, ...(token ? { token } : {}) }))
        resolve()
      }
      ws.onerror = () => reject(new Error('websocket_error'))
      ws.onmessage = (e) => {
        if (typeof e.data !== 'string') return
        try {
          this.handlers.onEvent(JSON.parse(e.data) as ServerEvent, this.now())
        } catch {
          /* ignore malformed event */
        }
      }
      ws.onclose = (e) => {
        if (this.ws === ws) this.ws = null
        this.handlers.onClose(e.code, e.wasClean)
      }
    })
  }

  sendAudio(pcm: ArrayBuffer): void {
    const ws = this.ws
    if (!ws || ws.readyState !== 1) return
    const seq = this.seq++
    if (ws.bufferedAmount > MAX_BUFFERED_BYTES) {
      this.framesDropped++ // the server sees the sequence gap and reports it as dropped_frames
      return
    }
    const now = this.now()
    ws.send(encodeFrame(seq, new Int16Array(pcm)))
    this.framesSent++
    this.sendTimes.set(seq, now)
    if (this.sendTimes.size > SEND_TIME_HISTORY) this.sendTimes.delete(this.sendTimes.keys().next().value!)
    if (this.lastSendAt !== null) {
      const interval = now - this.lastSendAt
      this.sendIntervalMs = this.sendIntervalMs === null ? interval : 0.9 * this.sendIntervalMs + 0.1 * interval
    }
    this.lastSendAt = now
  }

  /** Client-clock time from sending frame `seq` until `receivedAt` (network + server processing), if known. */
  sinceSent(seq: number, receivedAt: number): number | null {
    const sent = this.sendTimes.get(seq)
    return sent === undefined ? null : Math.round(receivedAt - sent)
  }

  configure(update: { language?: Language; vad?: Partial<VadParams> }): void {
    this.ws?.send(JSON.stringify({ type: 'session.config', ...update }))
  }

  /** Any other control message (e.g. cue.config, cue.trigger); ignored when not connected. */
  send(message: { type: string } & Record<string, unknown>): void {
    if (this.ws?.readyState === 1) this.ws.send(JSON.stringify(message))
  }

  stop(): void {
    if (this.ws?.readyState === 1) this.ws.send(JSON.stringify({ type: 'session.stop' }))
  }

  close(): void {
    const ws = this.ws
    this.ws = null
    if (ws && ws.readyState <= 1) ws.close(1000)
  }
}

export function liveVoiceUrl(location: Location = window.location): string {
  const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${scheme}//${location.host}/api/voice/ws`
}
