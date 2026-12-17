// Run: npm test  (Node's built-in test runner; TypeScript types are stripped by Node itself)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { PcmChunker, StreamingResampler, encodeFrame, floatToPcm16 } from '../src/audio/pcm.ts'

/** Root-mean-square level of a block, 0..1 (measures the resampler's output level). */
function rms(samples: Float32Array): number {
  let sum = 0
  for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i]
  return samples.length ? Math.sqrt(sum / samples.length) : 0
}

function sine(rate: number, freq: number, seconds: number, amp = 0.5): Float32Array {
  const out = new Float32Array(Math.round(rate * seconds))
  for (let i = 0; i < out.length; i++) out[i] = amp * Math.sin((2 * Math.PI * freq * i) / rate)
  return out
}

/** Feed in browser-sized blocks (AudioWorklet render quantum = 128 frames). */
function resampleInBlocks(r: StreamingResampler, input: Float32Array, block = 128): Float32Array {
  const parts: number[] = []
  for (let i = 0; i < input.length; i += block) parts.push(...r.process(input.subarray(i, i + block)))
  return Float32Array.from(parts)
}

function dominantFrequency(x: Float32Array, rate: number): number {
  let crossings = 0
  for (let i = 1; i < x.length; i++) if (x[i - 1] < 0 && x[i] >= 0) crossings++
  return (crossings * rate) / x.length
}

for (const inRate of [48000, 44100]) {
  test(`resamples ${inRate} Hz to 16 kHz: length, frequency and amplitude preserved`, () => {
    const input = sine(inRate, 1000, 2)
    const out = resampleInBlocks(new StreamingResampler(inRate, 16000), input)
    const expected = (input.length * 16000) / inRate
    assert.ok(Math.abs(out.length - expected) < 40, `length ${out.length} vs ${expected}`) // filter delay only
    const steady = out.subarray(800, out.length - 800)
    assert.ok(Math.abs(dominantFrequency(steady, 16000) - 1000) < 5)
    assert.ok(Math.abs(rms(steady) - 0.5 / Math.SQRT2) < 0.01, `rms ${rms(steady)}`)
  })

  test(`${inRate} Hz: block-wise streaming equals one-shot processing (no boundary artifacts)`, () => {
    const input = sine(inRate, 440, 1)
    const oneShot = new StreamingResampler(inRate, 16000).process(input)
    for (const block of [128, 1000, 4410]) {
      const streamed = resampleInBlocks(new StreamingResampler(inRate, 16000), input, block)
      assert.equal(streamed.length, oneShot.length)
      let maxDiff = 0
      for (let i = 0; i < oneShot.length; i++) maxDiff = Math.max(maxDiff, Math.abs(streamed[i] - oneShot[i]))
      assert.ok(maxDiff < 1e-5, `block ${block}: max diff ${maxDiff}`)
    }
  })
}

test('anti-aliasing: content above 8 kHz is removed instead of folding into the speech band', () => {
  const out = new StreamingResampler(48000, 16000).process(sine(48000, 12000, 1))
  const steady = out.subarray(500, out.length - 500)
  // A naive decimator would alias 12 kHz to 4 kHz at nearly full level (0.35 rms)
  assert.ok(rms(steady) < 0.35 * 0.03, `aliased rms ${rms(steady)} (should be < -30 dB)`)
})

test('same rate passes through unchanged', () => {
  const input = sine(16000, 300, 0.1)
  assert.deepEqual(new StreamingResampler(16000, 16000).process(input), input)
})

test('PCM16 encoding clips and rounds', () => {
  assert.deepEqual(Array.from(floatToPcm16(Float32Array.from([0, 1, -1, 1.5, -2, 0.5, -0.5]))), [0, 32767, -32768, 32767, -32768, 16384, -16384])
})

test('chunker emits fixed-size chunks and loses no samples across pushes', () => {
  const chunker = new PcmChunker(640) // 40 ms at 16 kHz
  const input = Float32Array.from({ length: 5000 }, (_, i) => i)
  const chunks: Float32Array[] = []
  for (let i = 0; i < input.length; i += 43) chunks.push(...chunker.push(input.subarray(i, i + 43)))
  assert.ok(chunks.every((c) => c.length === 640))
  const rest = chunker.flush()!
  const joined = [...chunks.flatMap((c) => Array.from(c)), ...Array.from(rest)]
  assert.deepEqual(joined, Array.from(input))
  assert.equal(chunker.flush(), null)
})

test('frame = uint32 LE sequence number + PCM16 LE payload', () => {
  const frame = encodeFrame(258, Int16Array.from([1, -2]))
  assert.deepEqual(Array.from(new Uint8Array(frame)), [2, 1, 0, 0, 1, 0, 0xfe, 0xff])
})

/** The resampler before the weight memo (2026-10-19): computes kernel(t - k) for every tap of every output sample.
 * Kept as the reference: the optimized version must produce bit-identical samples. */
function referenceResample(inRate: number, input: Float32Array, block: number): Float32Array {
  const step = inRate / 16000
  const cutoff = Math.min(1, 16000 / inRate) * 0.92
  const halfTaps = Math.ceil(16 * Math.max(1, step))
  const kernel = (d: number): number => {
    const ad = Math.abs(d)
    if (ad >= halfTaps) return 0
    const sinc = ad < 1e-9 ? 1 : Math.sin(Math.PI * cutoff * d) / (Math.PI * cutoff * d)
    const n = (d + halfTaps) / (2 * halfTaps)
    return cutoff * sinc * (0.42 - 0.5 * Math.cos(2 * Math.PI * n) + 0.08 * Math.cos(4 * Math.PI * n))
  }
  let history = new Float32Array(0)
  let t = 0
  const all: number[] = []
  for (let i = 0; i < input.length; i += block) {
    const chunk = input.subarray(i, i + block)
    const x = new Float32Array(history.length + chunk.length)
    x.set(history)
    x.set(chunk, history.length)
    const out: number[] = []
    while (t + halfTaps < x.length) {
      const center = Math.floor(t)
      let acc = 0
      let norm = 0
      for (let k = center - halfTaps + 1; k <= center + halfTaps; k++) {
        const w = kernel(t - k)
        norm += w
        if (k >= 0) acc += x[k] * w
      }
      out.push(norm !== 0 ? acc / norm : 0)
      t += step
    }
    const drop = Math.max(0, Math.floor(t) - halfTaps)
    history = x.slice(drop)
    t -= drop
    all.push(...Float32Array.from(out))
  }
  return Float32Array.from(all)
}

test('resampler output is bit-identical to the reference implementation (noise, all block sizes, 44.1/48/22.05 kHz)', () => {
  let seed = 7
  const noise = new Float32Array(24000).map(() => ((seed = (seed * 1103515245 + 12345) % 2 ** 31) / 2 ** 31) * 2 - 1)
  for (const inRate of [48000, 44100, 22050]) {
    for (const block of [128, 1, 127, 1000, 4410]) {
      const expected = referenceResample(inRate, noise, block)
      const actual = resampleInBlocks(new StreamingResampler(inRate, 16000), noise, block)
      assert.equal(actual.length, expected.length, `${inRate}/${block}: length`)
      assert.ok(actual.every((v, i) => Object.is(v, expected[i])), `${inRate}/${block}: not bit-identical`)
    }
  }
})
