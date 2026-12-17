import assert from 'node:assert/strict'
import { test } from 'node:test'
import { MicCapture, MicError, type CaptureEnv } from '../src/audio/micCapture.ts'

/** Minimal fakes of the browser objects MicCapture touches, recording what happens to them. */
function fakeEnv(opts: { failGetUserMedia?: string; failAddModule?: boolean; secure?: boolean; gateGetUserMedia?: Promise<void>; gateAddModule?: Promise<void> } = {}) {
  const log: string[] = []
  const track = {
    label: 'MacBook Pro Microphone',
    onended: null as null | (() => void),
    stopped: false,
    stop() {
      this.stopped = true
      log.push('track.stop')
    },
    getSettings: () => ({ deviceId: 'mic-1', sampleRate: 48000, channelCount: 1 }),
  }
  const stream = { getAudioTracks: () => [track], getTracks: () => [track] }
  const port = {
    onmessage: null as null | ((e: { data: unknown }) => void),
    closed: false,
    postMessage(msg: { type: string }) {
      if (msg.type === 'flush') queueMicrotask(() => this.onmessage?.({ data: { type: 'flushed', pcm: new Int16Array([7, 8]).buffer } }))
    },
    close() {
      this.closed = true
      log.push('port.close')
    },
  }
  const node = { port, connect: () => log.push('node.connect'), disconnect: () => log.push('node.disconnect') }
  const ctx = {
    sampleRate: 48000,
    state: 'running' as string,
    destination: {},
    audioWorklet: {
      addModule: async (url: string) => {
        log.push(`addModule ${url}`)
        await opts.gateAddModule
        if (opts.failAddModule) throw new Error('no worklet')
      },
    },
    createMediaStreamSource: () => ({ connect: () => log.push('source.connect'), disconnect: () => log.push('source.disconnect') }),
    createGain: () => ({ gain: { value: 1 }, connect: () => log.push('sink.connect'), disconnect: () => log.push('sink.disconnect') }),
    resume: async () => undefined,
    close: async () => {
      ctx.state = 'closed'
      log.push('ctx.close')
    },
  }
  const env: CaptureEnv = {
    getUserMedia: async (c) => {
      log.push(`getUserMedia ${JSON.stringify((c.audio as MediaTrackConstraints).channelCount)}`)
      await opts.gateGetUserMedia
      if (opts.failGetUserMedia) throw Object.assign(new Error('x'), { name: opts.failGetUserMedia })
      return stream as unknown as MediaStream
    },
    createContext: () => ctx as unknown as AudioContext,
    createWorkletNode: (_c, options) => {
      log.push(`worklet chunkMs=${(options.processorOptions as { chunkMs: number }).chunkMs}`)
      return node as unknown as AudioWorkletNode
    },
    workletUrl: '/assets/worklet.js',
    isSecureContext: opts.secure ?? true,
  }
  return { env, log, track, port, ctx }
}

const noop = { onChunk: () => {}, onLevel: () => {}, onEnded: () => {} }

test('start wires mic -> worklet -> muted sink and forwards chunks and levels', async () => {
  const { env, log, port } = fakeEnv()
  const chunks: number[] = []
  const levels: number[] = []
  const mic = new MicCapture(env)
  const info = await mic.start({ onChunk: (pcm) => chunks.push(pcm.byteLength), onLevel: (l) => levels.push(l), onEnded: () => {} }, { chunkMs: 40 })
  assert.equal(info.inputSampleRate, 48000)
  assert.equal(info.deviceLabel, 'MacBook Pro Microphone')
  assert.deepEqual(log, ['getUserMedia 1', 'addModule /assets/worklet.js', 'worklet chunkMs=40', 'source.connect', 'node.connect', 'sink.connect'])
  port.onmessage?.({ data: { type: 'chunk', pcm: new ArrayBuffer(1280), level: 0.2, peak: 0.5 } })
  assert.deepEqual(chunks, [1280])
  assert.deepEqual(levels, [0.2])
  assert.ok(mic.active)
})

test('stop flushes the last partial chunk, then releases tracks, graph and context (idempotent)', async () => {
  const { env, log, track, port, ctx } = fakeEnv()
  const chunks: number[] = []
  const mic = new MicCapture(env)
  await mic.start({ ...noop, onChunk: (pcm) => chunks.push(pcm.byteLength) }, { chunkMs: 40 })
  await mic.stop()
  assert.deepEqual(chunks, [4]) // flushed remainder (2 samples)
  assert.ok(track.stopped && port.closed && ctx.state === 'closed' && !mic.active)
  assert.ok(['node.disconnect', 'source.disconnect', 'sink.disconnect', 'track.stop', 'ctx.close'].every((s) => log.includes(s)))
  const before = log.length
  await mic.stop()
  assert.equal(log.length, before)
})

test('permission denied and missing device become clear errors and leave nothing open', async () => {
  for (const [name, code] of [
    ['NotAllowedError', 'permission_denied'],
    ['NotFoundError', 'no_device'],
    ['NotReadableError', 'device_busy'],
  ]) {
    const { env, log } = fakeEnv({ failGetUserMedia: name })
    const mic = new MicCapture(env)
    await assert.rejects(mic.start(noop, { chunkMs: 40 }), (e: unknown) => e instanceof MicError && e.code === code)
    assert.ok(!mic.active && !log.includes('addModule /assets/worklet.js'))
  }
})

test('worklet failure releases the already-open microphone', async () => {
  const { env, track, ctx } = fakeEnv({ failAddModule: true })
  const mic = new MicCapture(env)
  await assert.rejects(mic.start(noop, { chunkMs: 40 }), (e: unknown) => e instanceof MicError && e.code === 'unsupported')
  assert.ok(track.stopped && ctx.state === 'closed' && !mic.active)
})

test('insecure context is refused before asking for the microphone', async () => {
  const { env, log } = fakeEnv({ secure: false })
  await assert.rejects(new MicCapture(env).start(noop, { chunkMs: 40 }), (e: unknown) => e instanceof MicError && e.code === 'insecure_context')
  assert.deepEqual(log, [])
})

test('device disconnect cleans up and reports device_ended', async () => {
  const { env, track, ctx } = fakeEnv()
  const mic = new MicCapture(env)
  const ended = new Promise<string>((resolve) => void mic.start({ ...noop, onEnded: resolve }, { chunkMs: 40 }).then(() => track.onended?.()))
  assert.equal(await ended, 'device_ended')
  assert.ok(track.stopped && ctx.state === 'closed' && !mic.active)
})

function deferred() {
  let resolve!: () => void
  const promise = new Promise<void>((r) => (resolve = r))
  return { promise, resolve }
}

test('stop during the permission prompt: the stream that arrives later is released, nothing else is opened', async () => {
  const gate = deferred()
  const { env, log, track } = fakeEnv({ gateGetUserMedia: gate.promise })
  const mic = new MicCapture(env)
  const started = mic.start(noop, { chunkMs: 40 })
  await mic.stop() // e.g. "disconnect" or leaving the tab while the browser asks for permission
  gate.resolve()
  await assert.rejects(started, (e: unknown) => e instanceof MicError)
  assert.ok(track.stopped && !mic.active)
  assert.ok(!log.includes('addModule /assets/worklet.js'))
})

test('stop while the worklet loads: the audio context and microphone are closed', async () => {
  const gate = deferred()
  const { env, log, track, ctx } = fakeEnv({ gateAddModule: gate.promise })
  const mic = new MicCapture(env)
  const started = mic.start(noop, { chunkMs: 40 })
  while (!log.includes('addModule /assets/worklet.js')) await new Promise((r) => setTimeout(r, 1))
  await mic.stop()
  gate.resolve()
  await assert.rejects(started, (e: unknown) => e instanceof MicError)
  assert.ok(track.stopped && ctx.state === 'closed' && !mic.active)
  assert.ok(!log.includes('source.connect'))
})
