// AudioWorklet processor: mono downmix -> resample to 16 kHz -> fixed-size PCM16 chunks -> main thread.
// Runs on the audio rendering thread (no ScriptProcessorNode). Bundled by Vite via `?worker&url`.
import { PcmChunker, StreamingResampler, TARGET_RATE, floatToPcm16 } from './pcm.ts'

// Minimal AudioWorkletGlobalScope declarations (not part of TypeScript's DOM lib)
declare const sampleRate: number
declare class AudioWorkletProcessor {
  readonly port: MessagePort
  constructor(options?: { processorOptions?: unknown })
}
declare function registerProcessor(name: string, ctor: new (options: { processorOptions?: unknown }) => AudioWorkletProcessor): void

export interface CaptureOptions {
  chunkMs: number
}

export type WorkletMessage =
  | { type: 'chunk'; pcm: ArrayBuffer; level: number; peak: number }
  | { type: 'flushed'; pcm: ArrayBuffer | null }

class PcmCaptureProcessor extends AudioWorkletProcessor {
  private resampler = new StreamingResampler(sampleRate, TARGET_RATE)
  private chunker: PcmChunker
  private sumSquares = 0
  private count = 0
  private peak = 0
  private stopped = false

  constructor(options: { processorOptions?: unknown }) {
    super(options)
    const { chunkMs } = (options.processorOptions ?? { chunkMs: 40 }) as CaptureOptions
    this.chunker = new PcmChunker(Math.round((TARGET_RATE * chunkMs) / 1000))
    this.port.onmessage = (e: MessageEvent<{ type: string }>) => {
      if (e.data.type !== 'flush') return
      this.stopped = true
      const rest = this.chunker.flush()
      const pcm = rest ? floatToPcm16(rest).buffer : null
      this.port.postMessage({ type: 'flushed', pcm } satisfies WorkletMessage, pcm ? [pcm] : [])
    }
  }

  process(inputs: Float32Array[][]): boolean {
    if (this.stopped) return false
    const channels = inputs[0]
    if (!channels || channels.length === 0) return true // no input yet (or device gone)
    let mono = channels[0]
    if (channels.length > 1) {
      mono = new Float32Array(channels[0].length)
      for (const ch of channels) for (let i = 0; i < mono.length; i++) mono[i] += ch[i] / channels.length
    }
    for (let i = 0; i < mono.length; i++) {
      const v = mono[i]
      this.sumSquares += v * v
      if (Math.abs(v) > this.peak) this.peak = Math.abs(v)
    }
    this.count += mono.length
    for (const chunk of this.chunker.push(this.resampler.process(mono))) {
      const pcm = floatToPcm16(chunk).buffer
      const message: WorkletMessage = { type: 'chunk', pcm, level: Math.sqrt(this.sumSquares / Math.max(this.count, 1)), peak: this.peak }
      this.port.postMessage(message, [pcm])
      this.sumSquares = 0
      this.count = 0
      this.peak = 0
    }
    return true
  }
}

registerProcessor('pcm-capture', PcmCaptureProcessor)
