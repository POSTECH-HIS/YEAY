// The phone's view of the transcript in progress (pure, unit-tested). Committed turns live in the shared session.

import type { ServerEvent } from './liveVoiceClient.ts'

export const MAX_UTTERANCES = 30 // the phone shows only the utterance in progress; keep memory flat in long conversations

export interface Utterance {
  key: string // session_id/utterance_id (utterance ids restart in every session)
  text: string
  final: boolean
  revision: number
}

/** Reducer for the transcript events the phone needs. */
export function applyTranscript(prev: Utterance[], e: ServerEvent): Utterance[] {
  switch (e.type) {
    case 'vad.speech_start':
      return [...prev, { key: `${e.session_id}/${e.utterance_id}`, text: '', final: false, revision: 0 }].slice(-MAX_UTTERANCES)
    case 'transcript.partial': // provisional: replace the text of this utterance; ignore late or stale revisions
      return prev.map((u) => (u.key === `${e.session_id}/${e.utterance_id}` && !u.final && e.revision > u.revision ? { ...u, text: e.text, revision: e.revision } : u))
    case 'transcript.final': {
      const key = `${e.session_id}/${e.utterance_id}`
      const done: Utterance = { key, text: e.text, final: true, revision: Number.MAX_SAFE_INTEGER }
      return (prev.some((u) => u.key === key) ? prev.map((u) => (u.key === key ? done : u)) : [...prev, done]).slice(-MAX_UTTERANCES)
    }
    case 'transcript.empty':
      return prev.map((u) => (u.key === `${e.session_id}/${e.utterance_id}` && !u.final ? { ...u, final: true, text: '' } : u))
    default:
      return prev
  }
}

