// Pure audio helpers shared by the AudioWorklet and tests (no DOM, no Web Audio).
//
// Browsers usually run the AudioContext at 44.1 or 48 kHz. The server expects 16 kHz mono PCM16, so audio is
// resampled here with a windowed-sinc low-pass interpolator (anti-aliasing included), not by relabeling the
// sample rate. The resampler and chunker keep state between calls, so arbitrary block sizes (the worklet
// delivers 128 frames per call) produce the same samples as one big call: no gaps or duplicates at boundaries.

export const TARGET_RATE = 16000

/** Streaming windowed-sinc resampler (Blackman window). */
export class StreamingResampler {
  readonly inRate: number
  readonly outRate: number
  private readonly step: number // input samples per output sample
  private readonly cutoff: number // normalized to the input Nyquist (1 = inRate / 2)
  private readonly halfTaps: number
  private history = new Float32Array(0)
  private t = 0 // position of the next output sample, in history coordinates
  private readonly scratch: Float64Array // kernel weights of the current fractional position
  private weightsFrac = NaN // the position `scratch` holds (NaN: none yet)

  constructor(inRate: number, outRate: number = TARGET_RATE, halfTaps = 16) {
    this.inRate = inRate
    this.outRate = outRate
    this.step = inRate / outRate
    // Pass band up to ~92% of the output Nyquist (7.4 kHz at 16 kHz); stop band starts at the output Nyquist
    this.cutoff = Math.min(1, outRate / inRate) * 0.92
    // Wider kernel when decimating so the transition band stays narrow in output terms
    this.halfTaps = Math.ceil(halfTaps * Math.max(1, this.step))
    this.scratch = new Float64Array(2 * this.halfTaps)
  }

  process(input: Float32Array): Float32Array {
    if (this.inRate === this.outRate) return input.slice()
    const x = new Float32Array(this.history.length + input.length)
    x.set(this.history)
    x.set(input, this.history.length)

    const { halfTaps, step } = this
    let count = 0 // same accumulation as the loop below, so the size is exact
    for (let t = this.t; t + halfTaps < x.length; t += step) count++
    const out = new Float32Array(count)
    let n = 0
    while (this.t + halfTaps < x.length) {
      const center = Math.floor(this.t)
      const w = this.weights(this.t - center)
      let acc = 0
      let norm = 0
      for (let j = 0, k = center - halfTaps + 1; j < w.length; j++, k++) {
        norm += w[j]
        if (k >= 0) acc += x[k] * w[j] // before the first sample: silence
      }
      out[n++] = norm !== 0 ? acc / norm : 0
      this.t += step
    }
    // Keep only what the next call still needs
    const drop = Math.max(0, Math.floor(this.t) - halfTaps)
    this.history = x.slice(drop)
    this.t -= drop
    return out
  }

  /** Kernel weights for taps k = center-halfTaps+1 .. center+halfTaps at fractional position `frac` = t - center.
   * frac is exact (t - floor(t)), and frac + (halfTaps-1-j) is the same real number as t - k, so every weight is
   * bit-identical to computing kernel(t - k) per tap. With an integer step (48 kHz -> 16 kHz: step 3) frac is
   * always 0, so the weights are computed once; otherwise (44.1 kHz) positions do not repeat and the weights are
   * recomputed per output sample into a reused buffer (no allocation). */
  private weights(frac: number): Float64Array {
    if (frac === this.weightsFrac) return this.scratch
    const { halfTaps, cutoff, scratch } = this
    for (let j = 0; j < scratch.length; j++) scratch[j] = kernel(frac + (halfTaps - 1 - j), cutoff, halfTaps)
    this.weightsFrac = frac
    return scratch
  }
}

function kernel(d: number, cutoff: number, halfTaps: number): number {
  const ad = Math.abs(d)
  if (ad >= halfTaps) return 0
  const sinc = ad < 1e-9 ? 1 : Math.sin(Math.PI * cutoff * d) / (Math.PI * cutoff * d)
  const n = (d + halfTaps) / (2 * halfTaps) // 0..1 across the window
  const blackman = 0.42 - 0.5 * Math.cos(2 * Math.PI * n) + 0.08 * Math.cos(4 * Math.PI * n)
  return cutoff * sinc * blackman
}

/** Float [-1, 1] -> signed 16-bit little-endian PCM (clipped, rounded). */
export function floatToPcm16(samples: Float32Array): Int16Array<ArrayBuffer> {
  const out = new Int16Array(samples.length)
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]))
    out[i] = Math.round(s < 0 ? s * 32768 : s * 32767)
  }
  return out
}

/** Collects samples and emits fixed-size chunks; leftover samples carry over to the next push. */
export class PcmChunker {
  readonly chunkSamples: number
  private buffer: Float32Array
  private filled = 0

  constructor(chunkSamples: number) {
    this.chunkSamples = chunkSamples
    this.buffer = new Float32Array(chunkSamples)
  }

  push(samples: Float32Array): Float32Array[] {
    const chunks: Float32Array[] = []
    let offset = 0
    while (offset < samples.length) {
      const n = Math.min(this.chunkSamples - this.filled, samples.length - offset)
      this.buffer.set(samples.subarray(offset, offset + n), this.filled)
      this.filled += n
      offset += n
      if (this.filled === this.chunkSamples) {
        chunks.push(this.buffer)
        this.buffer = new Float32Array(this.chunkSamples)
        this.filled = 0
      }
    }
    return chunks
  }

  /** Remaining partial chunk (on stop), or null. */
  flush(): Float32Array | null {
    if (this.filled === 0) return null
    const rest = this.buffer.slice(0, this.filled)
    this.filled = 0
    return rest
  }
}

/** Root-mean-square level of a block, 0..1. */
export function rms(samples: Float32Array): number {
  let sum = 0
  for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i]
  return samples.length ? Math.sqrt(sum / samples.length) : 0
}

/** Binary WebSocket frame: [uint32 LE sequence number][PCM16 LE samples] (protocol v1). */
export function encodeFrame(seq: number, pcm: Int16Array): ArrayBuffer {
  const frame = new ArrayBuffer(4 + pcm.byteLength)
  new DataView(frame).setUint32(0, seq >>> 0, true)
  new Int16Array(frame, 4).set(pcm) // Int16Array uses platform endianness; all browser targets are little-endian
  return frame
}
