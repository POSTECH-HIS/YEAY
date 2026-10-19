// Microphone capture lifecycle: getUserMedia -> AudioContext -> AudioWorklet (16 kHz PCM16 chunks).
// Browser APIs are injected (CaptureEnv) so start/stop/cleanup can be unit-tested without a browser.

import type { WorkletMessage } from './pcmCapture.worklet.ts'

export type MicErrorCode = 'permission_denied' | 'no_device' | 'device_busy' | 'insecure_context' | 'unsupported' | 'failed'

export class MicError extends Error {
  readonly code: MicErrorCode
  constructor(code: MicErrorCode, message: string) {
    super(message)
    this.code = code
  }
}

export interface CaptureEnv {
  getUserMedia(constraints: MediaStreamConstraints): Promise<MediaStream>
  createContext(): AudioContext
  createWorkletNode(ctx: AudioContext, options: AudioWorkletNodeOptions): AudioWorkletNode
  workletUrl: string
  isSecureContext: boolean
}

export interface CaptureCallbacks {
  onChunk(pcm: ArrayBuffer): void
  onLevel(level: number, peak: number): void
  /** Capture stopped by the system (device unplugged, permission revoked). */
  onEnded(reason: 'device_ended'): void
}

export interface CaptureInfo {
  inputSampleRate: number // AudioContext rate (what the worklet receives)
  deviceLabel: string
  deviceId: string | undefined
  trackSettings: MediaTrackSettings
}

export function browserEnv(workletUrl: string): CaptureEnv {
  return {
    getUserMedia: (c) => navigator.mediaDevices.getUserMedia(c),
    createContext: () => new AudioContext({ latencyHint: 'interactive' }),
    createWorkletNode: (ctx, options) => new AudioWorkletNode(ctx, 'pcm-capture', options),
    workletUrl,
    isSecureContext: window.isSecureContext,
  }
}

function toMicError(err: unknown): MicError {
  const name = err instanceof Error ? err.name : ''
  if (name === 'NotAllowedError' || name === 'SecurityError') return new MicError('permission_denied', '마이크 권한이 거부되었어요. 주소창의 사이트 설정에서 마이크를 허용해 주세요.')
  if (name === 'NotFoundError' || name === 'OverconstrainedError') return new MicError('no_device', '사용할 수 있는 마이크를 찾지 못했어요.')
  if (name === 'NotReadableError' || name === 'AbortError') return new MicError('device_busy', '마이크를 열 수 없어요. 다른 앱이 사용 중인지 확인해 주세요.')
  return new MicError('failed', '마이크를 시작하지 못했어요.')
}

export class MicCapture {
  private readonly env: CaptureEnv
  private stream: MediaStream | null = null
  private ctx: AudioContext | null = null
  private source: MediaStreamAudioSourceNode | null = null
  private node: AudioWorkletNode | null = null
  private sink: GainNode | null = null
  private callbacks: CaptureCallbacks | null = null
  private flushWaiter: ((pcm: ArrayBuffer | null) => void) | null = null
  private generation = 0 // incremented by stop(): a start() still awaiting the browser must not open anything after it

  constructor(env: CaptureEnv) {
    this.env = env
  }

  get active(): boolean {
    return this.ctx !== null
  }

  async start(callbacks: CaptureCallbacks, options: { deviceId?: string; chunkMs: number }): Promise<CaptureInfo> {
    if (this.active) throw new MicError('failed', '이미 녹음 중이에요.')
    if (!this.env.isSecureContext) throw new MicError('insecure_context', '마이크는 localhost 또는 HTTPS 주소에서만 쓸 수 있어요.')
    this.callbacks = callbacks
    const gen = this.generation
    const stoppedMeanwhile = () => new MicError('failed', '마이크 시작이 취소되었어요.')
    try {
      const stream = await this.env.getUserMedia({
        audio: {
          deviceId: options.deviceId ? { exact: options.deviceId } : undefined,
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
        video: false,
      })
      if (gen !== this.generation) {
        for (const track of stream.getTracks()) track.stop() // stopped during the permission prompt: release at once
        throw stoppedMeanwhile()
      }
      this.stream = stream
    } catch (err) {
      if (gen !== this.generation) throw err instanceof MicError ? err : stoppedMeanwhile()
      await this.stop()
      throw toMicError(err)
    }
    try {
      this.ctx = this.env.createContext()
      await this.ctx.audioWorklet.addModule(this.env.workletUrl)
      if (gen !== this.generation) throw stoppedMeanwhile()
      this.source = this.ctx.createMediaStreamSource(this.stream)
      this.node = this.env.createWorkletNode(this.ctx, {
        numberOfInputs: 1,
        numberOfOutputs: 1,
        channelCount: 1,
        channelCountMode: 'explicit',
        channelInterpretation: 'speakers',
        processorOptions: { chunkMs: options.chunkMs },
      })
      this.node.port.onmessage = (e: MessageEvent<WorkletMessage>) => this.onMessage(e.data)
      // Keep the node in the rendering graph without playing anything back
      this.sink = this.ctx.createGain()
      this.sink.gain.value = 0
      this.source.connect(this.node)
      this.node.connect(this.sink)
      this.sink.connect(this.ctx.destination)
      if (this.ctx.state === 'suspended') await this.ctx.resume()
      if (gen !== this.generation) throw stoppedMeanwhile()
    } catch (err) {
      await this.stop()
      throw err instanceof MicError ? err : new MicError('unsupported', '이 브라우저에서 오디오 처리를 시작하지 못했어요(AudioWorklet).')
    }
    const track = this.stream.getAudioTracks()[0]
    track.onended = () => {
      const cb = this.callbacks
      void this.stop().then(() => cb?.onEnded('device_ended'))
    }
    return { inputSampleRate: this.ctx.sampleRate, deviceLabel: track.label, deviceId: track.getSettings().deviceId, trackSettings: track.getSettings() }
  }

  /** Stop capturing. Sends the last partial chunk (if any) through onChunk first. Safe to call repeatedly. */
  async stop(): Promise<void> {
    this.generation++
    const node = this.node
    if (node && this.ctx?.state === 'running') {
      const rest = await new Promise<ArrayBuffer | null>((resolve) => {
        this.flushWaiter = resolve
        node.port.postMessage({ type: 'flush' })
        setTimeout(() => resolve(null), 200) // worklet gone: don't hang
      })
      if (rest && rest.byteLength > 0) this.callbacks?.onChunk(rest)
    }
    this.flushWaiter = null
    if (node) {
      node.port.onmessage = null
      node.port.close()
      node.disconnect()
    }
    this.source?.disconnect()
    this.sink?.disconnect()
    for (const track of this.stream?.getTracks() ?? []) {
      track.onended = null
      track.stop()
    }
    const ctx = this.ctx
    this.node = this.source = this.sink = this.stream = this.ctx = null
    this.callbacks = null
    if (ctx && ctx.state !== 'closed') await ctx.close()
  }

  private onMessage(msg: WorkletMessage) {
    if (msg.type === 'flushed') {
      this.flushWaiter?.(msg.pcm)
      return
    }
    this.callbacks?.onLevel(msg.level, msg.peak)
    this.callbacks?.onChunk(msg.pcm)
  }
}

export async function listMicrophones(): Promise<MediaDeviceInfo[]> {
  if (!navigator.mediaDevices?.enumerateDevices) return []
  return (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === 'audioinput')
}

export type PermissionStatus = 'granted' | 'denied' | 'prompt' | 'unknown'

export async function microphonePermission(): Promise<PermissionStatus> {
  try {
    const status = await navigator.permissions.query({ name: 'microphone' as PermissionName })
    return status.state
  } catch {
    return 'unknown' // Permissions API without 'microphone' (e.g. some Safari versions)
  }
}
