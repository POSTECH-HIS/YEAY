// Formatting helpers shared by Live Voice Lab, its speaker panel and the Cue Simulator.

export function val(v: unknown, unit = ''): string {
  if (v === null || v === undefined || v === '') return '—'
  return `${typeof v === 'number' ? Math.round(v * 1000) / 1000 : String(v)}${unit}`
}

/** CSS modifier for a speaker label: A / B, anything else (unknown, overlap, missing) is "unknown". */
export function spkClass(label: string | undefined | null): string {
  return label === 'A' || label === 'B' ? label : 'unknown'
}
