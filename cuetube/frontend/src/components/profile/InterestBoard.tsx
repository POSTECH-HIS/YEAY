// 프로필 → 관심사: the fixed five categories as a board (compact rows, one-click answers, state filter, add by hand).

import { useMemo, useState } from 'react'
import type { Category, InterestPatch, UserInterest, UserModelState } from '../../api/client'
import {
  CATEGORY_HINT,
  CATEGORY_LABEL,
  CATEGORY_ORDER,
  STATE_LABEL,
  STATE_ORDER,
  interestState,
  stateCounts,
  strengthDots,
  type InterestState,
} from '../../usermodel/view'
import { bi, plain } from '../../i18n'
import { B, Tx } from '../Tx'
import { editsLocked, type Ops } from './profileShared'

export function Dots({ n }: { n: number }) {
  return <span className="pf-dots" aria-label={`${plain(bi('근거 등급', 'Evidence level'))} ${n}/3`}>{[1, 2, 3].map((k) => <i key={k} className={k <= n ? 'on' : ''} />)}</span>
}

function QuickAnswer({ i, busy, onPatch }: { i: UserInterest; busy: boolean; onPatch: (p: InterestPatch) => void }) {
  const v = i.validation
  return (
    <span className="pf-quick" role="group" aria-label={`${i.canonical_name}: ${plain(bi('맞나요?', 'Is this right?'))}`} onClick={(e) => e.stopPropagation()}>
      {([['confirmed', bi('맞아요', "That's me")], ['unsure', bi('모름', 'Not sure')], ['rejected', bi('아니에요', 'Not me')]] as const).map(([val, label]) => (
        <button key={val} type="button" className={`pf-quick__${val} ${v === val ? 'is-on' : ''}`} aria-pressed={v === val} disabled={busy}
          onClick={() => onPatch({ validation: v === val ? 'clear' : val })}><Tx>{label}</Tx></button>
      ))}
    </span>
  )
}

function Row({ i, selected, busy, onSelect, onPatch }: { i: UserInterest; selected: boolean; busy: boolean; onSelect: () => void; onPatch: (p: InterestPatch) => void }) {
  const st = interestState(i)
  return (
    <li className={`pf-row pf-row--${st} ${selected ? 'is-selected' : ''}`}>
      <button type="button" className="pf-row__main" onClick={onSelect} aria-expanded={selected}>
        <span className="pf-row__name">{i.canonical_name}{(i.aliases ?? []).length > 0 && <small> {i.aliases!.slice(0, 2).join(', ')}</small>}</span>
        <Dots n={strengthDots(i)} />
      </button>
      {/* unanswered: answer right here; answered / hidden: the answer, changeable in the detail panel */}
      {st === 'unanswered' ? <QuickAnswer i={i} busy={busy} onPatch={onPatch} /> : <span className={`pf-state pf-state--${st}`}><Tx>{STATE_LABEL[st]}</Tx></span>}
    </li>
  )
}

export function Board({ state, ops, selected, onSelect }: { state: UserModelState; ops: Ops; selected: string | null; onSelect: (id: string | null) => void }) {
  const [filter, setFilter] = useState<InterestState | 'all'>('all')
  const interests = useMemo(() => state.model?.interests ?? [], [state.model])
  const counts = stateCounts(interests)
  const lock = ops.busy || editsLocked(ops)
  const shown = interests.filter((i) => filter === 'all' || interestState(i) === filter)
  return (
    <>
      <div className="pf-filter" role="radiogroup" aria-label={plain(bi('상태로 거르기', 'Filter by answer'))}>
        {(['all', ...STATE_ORDER] as const).map((f) => (
          <button key={f} type="button" role="radio" aria-checked={filter === f} className={filter === f ? 'is-on' : ''} onClick={() => setFilter(f)}>
            <Tx>{f === 'all' ? bi('전체', 'All') : STATE_LABEL[f]}</Tx> <span>{f === 'all' ? interests.length : counts[f]}</span>
          </button>
        ))}
      </div>
      <div className="pf-board">
        {CATEGORY_ORDER.map((c) => {
          const items = shown.filter((i) => i.categories[0] === c).sort((a, b) => (b.support_days ?? 0) - (a.support_days ?? 0) || b.confidence - a.confidence)
          return (
            <section key={c} className="pf-cat" aria-label={plain(CATEGORY_LABEL[c])}>
              <header className={`pf-cat__head pf-cat__head--${c}`}><h3><Tx>{CATEGORY_LABEL[c]}</Tx></h3><span>{items.length}</span></header>
              {items.length === 0 ? <p className="pf-empty"><Tx>{filter === 'all' ? CATEGORY_HINT[c] : bi('해당 없음', 'None')}</Tx></p> : (
                <ul className="pf-rows">
                  {items.map((i) => <Row key={i.interest_id} i={i} selected={selected === i.interest_id} busy={lock}
                    onSelect={() => onSelect(selected === i.interest_id ? null : i.interest_id)} onPatch={(p) => void ops.patch(i.interest_id, p)} />)}
                </ul>
              )}
            </section>
          )
        })}
      </div>
      <AddInterest busy={lock} onAdd={(name, cats, p) => void ops.add({ canonical_name: name, categories: cats, participation_confirmed: p })} />
    </>
  )
}


function AddInterest({ busy, onAdd }: { busy: boolean; onAdd: (name: string, cats: Category[], participation: boolean) => void }) {
  const [name, setName] = useState('')
  const [cat, setCat] = useState<Category>('hobbies_activities')
  const [participation, setParticipation] = useState(false)
  return (
    <form className="pf-add" onSubmit={(e) => { e.preventDefault(); if (name.trim()) { onAdd(name.trim(), [cat], participation); setName('') } }}>
      <input value={name} maxLength={40} placeholder={plain(bi('빠진 관심사 직접 추가 (예: 보드게임)', 'Add a missing interest (e.g. board games)'))} onChange={(e) => setName(e.target.value)} aria-label={plain(bi('추가할 관심사', 'Interest to add'))} />
      <select value={cat} onChange={(e) => setCat(e.target.value as Category)} aria-label={plain(bi('카테고리', 'Category'))}>
        {CATEGORY_ORDER.map((c) => <option key={c} value={c}>{plain(CATEGORY_LABEL[c])}</option>)}
      </select>
      <label className="pf-muted"><input type="checkbox" checked={participation} onChange={(e) => setParticipation(e.target.checked)} /> <B ko="직접 해요" en="I do it" inline /></label>
      <button type="submit" className="btn btn--small" disabled={busy || !name.trim()}><B ko="추가" en="Add" /></button>
    </form>
  )
}
