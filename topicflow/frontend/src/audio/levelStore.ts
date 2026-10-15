// Microphone level for the meter. The AudioWorklet reports a level with every 40 ms chunk (25/s); keeping it in
// React state re-rendered the whole Live Voice Lab (transcript, cue panel, metrics, log) 25 times a second.
// This store lets only the meter component subscribe (useSyncExternalStore); the update rate is unchanged.

export interface Level {
  level: number // RMS of the last chunk, 0..1
  peak: number
}

export class LevelStore {
  private value: Level = { level: 0, peak: 0 }
  private listeners = new Set<() => void>()

  get = (): Level => this.value

  set(level: number, peak: number): void {
    this.value = { level, peak }
    for (const fn of this.listeners) fn()
  }

  subscribe = (fn: () => void): (() => void) => {
    this.listeners.add(fn)
    return () => this.listeners.delete(fn)
  }
}

/** Meter width in percent (perceptual scaling, same formula the dashboard always used). */
export function levelPercent(level: number): number {
  return Math.min(100, Math.round(Math.sqrt(level) * 140))
}
