import assert from 'node:assert/strict'
import { test } from 'node:test'
import { LiveVoiceClient, liveVoiceUrl, type ServerEvent, type WebSocketLike } from '../src/voice/liveVoiceClient.ts'

class FakeSocket implements WebSocketLike {
  readyState = 0
  bufferedAmount = 0
  binaryType: BinaryType = 'blob'
  sent: (string | ArrayBuffer)[] = []
  closedWith: number | null = null
  onopen: ((ev: Event) => void) | null = null
  onmessage: ((ev: MessageEvent) => void) | null = null
  onclose: ((ev: CloseEvent) => void) | null = null
  onerror: ((ev: Event) => void) | null = null
  send(data: string | ArrayBuffer) {
    this.sent.push(data)
  }
  close(code?: number) {
    this.closedWith = code ?? 1000
    this.readyState = 3
  }
  open() {
    this.readyState = 1
    this.onopen?.({} as Event)
  }
  emit(event: object) {
    this.onmessage?.({ data: JSON.stringify(event) } as MessageEvent)
  }
}

function setup() {
  const socket = new FakeSocket()
  let clock = 1000
  const events: ServerEvent[] = []
  const client = new LiveVoiceClient('ws://localhost:8000/api/voice/ws', { onEvent: (e) => events.push(e), onClose: () => {} }, () => clock, () => socket)
  return { socket, client, events, tick: (ms: number) => (clock += ms) }
}

test('connect sends the protocol v1 handshake first, with binary frames as arraybuffers', async () => {
  const { socket, client } = setup()
  const connected = client.connect({ language: 'ko', client: { chunk_ms: 40 } })
  socket.open()
  await connected
  assert.equal(socket.binaryType, 'arraybuffer')
  assert.deepEqual(JSON.parse(socket.sent[0] as string), { type: 'session.start', protocol: 1, sample_rate: 16000, encoding: 'pcm_s16le', channels: 1, language: 'ko', client: { chunk_ms: 40 } })
})

test('audio frames carry increasing sequence numbers; latency is measured per echoed sequence', async () => {
  const { socket, client, events, tick } = setup()
  const connected = client.connect({ language: 'auto', client: { chunk_ms: 40 } })
  socket.open()
  await connected
  for (let i = 0; i < 3; i++) {
    client.sendAudio(new Int16Array(640).buffer)
    tick(40)
  }
  const frames = socket.sent.slice(1) as ArrayBuffer[]
  assert.deepEqual(frames.map((f) => new DataView(f).getUint32(0, true)), [0, 1, 2])
  assert.ok(frames.every((f) => f.byteLength === 4 + 1280))
  assert.equal(client.sendIntervalMs, 40)
  socket.emit({ type: 'transcript.final', trigger_seq: 1, utterance_id: 'utt_0001', text: 'x' })
  assert.equal(events[0].type, 'transcript.final')
  assert.equal(client.sinceSent(1, 1000 + 120 + 300), 380) // sent at t=1040, received at t=1420
  assert.equal(client.sinceSent(99, 2000), null)
})

test('backpressure: frames are dropped (not queued) when the socket buffer is full, and the gap stays visible', async () => {
  const { socket, client } = setup()
  const connected = client.connect({ language: 'auto', client: { chunk_ms: 40 } })
  socket.open()
  await connected
  client.sendAudio(new Int16Array(640).buffer)
  socket.bufferedAmount = 1_000_000
  client.sendAudio(new Int16Array(640).buffer)
  socket.bufferedAmount = 0
  client.sendAudio(new Int16Array(640).buffer)
  const seqs = (socket.sent.slice(1) as ArrayBuffer[]).map((f) => new DataView(f).getUint32(0, true))
  assert.deepEqual(seqs, [0, 2]) // server sees seq 1 missing -> dropped_frames
  assert.equal(client.framesDropped, 1)
})

test('stop sends session.stop; close closes the socket; nothing is sent when not connected', async () => {
  const { socket, client } = setup()
  client.sendAudio(new Int16Array(640).buffer) // before connect: ignored
  assert.equal(socket.sent.length, 0)
  const connected = client.connect({ language: 'en', client: { chunk_ms: 40 } })
  socket.open()
  await connected
  client.stop()
  assert.deepEqual(JSON.parse(socket.sent.at(-1) as string), { type: 'session.stop' })
  client.close()
  assert.equal(socket.closedWith, 1000)
})

test('websocket URL follows the page origin (works through the SSH tunnel and HTTPS)', () => {
  assert.equal(liveVoiceUrl({ protocol: 'http:', host: 'localhost:8000' } as Location), 'ws://localhost:8000/api/voice/ws')
  assert.equal(liveVoiceUrl({ protocol: 'https:', host: 'lab.example' } as Location), 'wss://lab.example/api/voice/ws')
})
