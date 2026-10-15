// Forwards committed (final) Live Voice utterances to the conversation engine as speaker-labelled turns.
//
// Policy (also in the README):
// * Only finals, in utterance order, each at most once (keyed by session/utterance id). Partials never.
// * Speaker: researcher correction (A/B) > model label (A/B, confirmed or provisional). With diarization off
//   for the session, the fixed fallback speaker chosen in the UI is used (the old manual mode).
// * An utterance whose speaker is unknown is NOT given an invented A/B. It waits up to holdMs for a
//   speaker.revised or a correction; after that it is "held" (skipped, the queue moves on) and can be sent
//   later only by an explicit researcher action.
// * Sends are serialized and wait until the conversation is idle (submitTurn rejects while a turn is in
//   flight), so a quick sequence of finals cannot drop turns or trigger overlapping recommendations.
// * If a speaker is revised or corrected after the turn was sent, the turn and the recommendation made from
//   it are left as they are (append-only conversation); the record notes the newer label for the researcher.

export type ChatSpeaker = 'A' | 'B'
export type ForwardState = 'waiting_speaker' | 'queued' | 'sending' | 'sent' | 'held' | 'failed'

export interface ForwardItem {
  key: string
  text: string
  speakerId: string | null // model label ("A" | "B" | "unknown"), null when diarization is off
  correctedSpeaker: 'A' | 'B' | 'unknown' | null
}

export interface ForwardRecord {
  state: ForwardState
  sentSpeaker?: ChatSpeaker
  laterSpeaker?: string // label after a revision/correction that arrived after sending
  reason?: string
}

export interface ForwarderOptions {
  send: (speaker: ChatSpeaker, text: string) => Promise<boolean>
  canSend: () => boolean
  fallbackSpeaker: () => ChatSpeaker | null // used only for items without diarization (speakerId === null)
  holdMs?: number
  retryMs?: number
  now?: () => number
  schedule?: (fn: () => void, ms: number) => void
}

export function resolveSpeaker(item: ForwardItem, fallback: ChatSpeaker | null): ChatSpeaker | null {
  if (item.correctedSpeaker === 'A' || item.correctedSpeaker === 'B') return item.correctedSpeaker
  if (item.correctedSpeaker === 'unknown') return null
  if (item.speakerId === 'A' || item.speakerId === 'B') return item.speakerId
  if (item.speakerId === null) return fallback
  return null
}

export class ChatForwarder {
  private readonly opts: Required<ForwarderOptions>
  private readonly items = new Map<string, ForwardItem & { addedAt: number }>()
  private readonly queue: string[] = []
  readonly records = new Map<string, ForwardRecord>()
  private busy = false
  private timer = false
  private listeners = new Set<() => void>()

  constructor(opts: ForwarderOptions) {
    this.opts = {
      holdMs: 4000,
      retryMs: 300,
      now: () => Date.now(),
      schedule: (fn, ms) => void setTimeout(fn, ms),
      ...opts,
    }
  }

  onChange(fn: () => void): () => void {
    this.listeners.add(fn)
    return () => this.listeners.delete(fn)
  }

  /** A new final. Ignored if this utterance was seen before (exactly once). */
  add(item: ForwardItem): void {
    if (this.items.has(item.key) || !item.text.trim()) return
    this.items.set(item.key, { ...item, addedAt: this.opts.now() })
    this.queue.push(item.key)
    this.records.set(item.key, { state: 'queued' })
    this.changed()
    void this.pump()
  }

  /** speaker.revised or a researcher correction for an utterance. */
  update(key: string, patch: Partial<Pick<ForwardItem, 'speakerId' | 'correctedSpeaker'>>): void {
    const item = this.items.get(key)
    if (!item) return
    Object.assign(item, patch)
    const rec = this.records.get(key)
    if (rec?.state === 'sent') {
      const now = resolveSpeaker(item, null)
      rec.laterSpeaker = now !== rec.sentSpeaker ? (now ?? 'unknown') : undefined
    }
    this.changed()
    void this.pump()
  }

  /** Researcher sends a held/failed utterance explicitly (appended now, possibly out of order). */
  async sendNow(key: string, speaker: ChatSpeaker): Promise<void> {
    const item = this.items.get(key)
    const rec = this.records.get(key)
    if (!item || !rec || !(rec.state === 'held' || rec.state === 'failed')) return
    rec.state = 'sending'
    this.changed()
    const ok = await this.whenIdle(() => this.opts.send(speaker, item.text))
    Object.assign(rec, ok ? { state: 'sent', sentSpeaker: speaker, reason: 'manual' } : { state: 'failed', reason: 'send_failed' })
    this.changed()
  }

  private async whenIdle<T>(fn: () => Promise<T>): Promise<T> {
    while (!this.opts.canSend()) await new Promise<void>((r) => this.opts.schedule(r, this.opts.retryMs))
    return fn()
  }

  private async pump(): Promise<void> {
    if (this.busy) return
    while (this.queue.length) {
      const key = this.queue[0]
      const item = this.items.get(key)!
      const rec = this.records.get(key)!
      const speaker = resolveSpeaker(item, this.opts.fallbackSpeaker())
      if (speaker === null) {
        const waited = this.opts.now() - item.addedAt
        if (waited < this.opts.holdMs) {
          if (rec.state !== 'waiting_speaker') {
            rec.state = 'waiting_speaker'
            this.changed()
          }
          if (!this.timer) {
            this.timer = true
            this.opts.schedule(() => {
              this.timer = false
              void this.pump()
            }, this.opts.holdMs - waited)
          }
          return
        }
        Object.assign(rec, { state: 'held', reason: 'unknown_speaker' })
        this.queue.shift()
        this.changed()
        continue
      }
      this.busy = true
      rec.state = 'sending'
      this.changed()
      const ok = await this.whenIdle(() => this.opts.send(speaker, item.text))
      Object.assign(rec, ok ? { state: 'sent', sentSpeaker: speaker } : { state: 'failed', reason: 'send_failed' })
      this.queue.shift()
      this.busy = false
      this.changed()
    }
  }

  private changed(): void {
    for (const fn of this.listeners) fn()
  }
}
