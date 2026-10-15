import { useSyncExternalStore } from 'react'
import { levelPercent, type LevelStore } from '../audio/levelStore'

/** Input level bar; re-renders on its own at the worklet's chunk rate (see audio/levelStore.ts). */
export function LevelMeter({ store, speech }: { store: LevelStore; speech: boolean }) {
  const { level } = useSyncExternalStore(store.subscribe, store.get, store.get) // 3rd: server/initial snapshot
  const pct = levelPercent(level)
  return (
    <div className="meter" aria-label={`입력 레벨 ${pct}%`}>
      <div className={`meter__bar ${speech ? 'is-speech' : ''}`} style={{ width: `${pct}%` }} />
    </div>
  )
}
