// Step 1 of the Explorer workflow: choose a conversation. Built-in Scenario Library, local file upload, pasted
// text, or the server's script folder. Uploads and pastes are parsed by the server (same parser as everything
// else) and shown as a preview first; a script with unreadable lines cannot be loaded.

import { useState, type ChangeEvent } from 'react'
import { MAX_SCRIPT_BYTES, readScriptFile } from '../../explore/upload'
import { sourceLabel, type LoadedScript, type ScenarioMeta, type ScriptFormat } from '../../explore/types'

type Tab = 'library' | 'upload' | 'paste' | 'server'


function roleText(roles: ScenarioMeta['roles']): string {
  return (['A', 'B'] as const).filter((k) => roles[k]).map((k) => `${k}: ${roles[k]}`).join(' · ')
}

function Preview({ p, onLoad, onDiscard }: { p: LoadedScript; onLoad: () => void; onDiscard: () => void }) {
  const counts = { A: p.turns.filter((t) => t.speaker === 'A').length, B: p.turns.filter((t) => t.speaker === 'B').length }
  const runs = p.turns.filter((t, i) => i > 0 && p.turns[i - 1].speaker === t.speaker).length
  const head = p.turns.slice(0, 6)
  return (
    <div className={`xl-preview${p.errors.length ? ' xl-preview--bad' : ''}`} aria-label="스크립트 미리보기">
      <div className="xl-preview__head">
        <b>{p.title || p.name}</b>
        <span className="hint">
          {sourceLabel(p)} · {p.turns.length}턴 (A {counts.A} / B {counts.B}){runs ? ` · 같은 화자 연속 ${runs}회` : ''}
        </span>
      </div>
      {p.errors.length > 0 && (
        <div className="xl-errors" role="alert">
          <b>읽을 수 없는 줄이 있어 불러올 수 없어요. 원본을 고친 뒤 다시 시도하세요 (빠진 줄이 있으면 이후 턴 번호가 모두 밀립니다).</b>
          <ul>
            {p.errors.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        </div>
      )}
      <ol className="xl-turns">
        {head.map((t) => (
          <li key={t.id}>
            <span className={`spk spk--${t.speaker} spk--confirmed`}>{t.speaker}</span> {t.text}
          </li>
        ))}
        {p.turns.length > head.length && <li className="hint">… 외 {p.turns.length - head.length}턴</li>}
      </ol>
      <div className="lab-row">
        <button type="button" className="btn btn--primary btn--small" onClick={onLoad} disabled={p.errors.length > 0}>
          이 스크립트 불러오기
        </button>
        <button type="button" className="btn btn--small btn--ghost" onClick={onDiscard}>
          취소
        </button>
      </div>
    </div>
  )
}

export function ScriptLoader(props: {
  library: ScenarioMeta[]
  scripts: { name: string }[]
  current: LoadedScript | null
  preview: LoadedScript | null
  disabled: boolean
  onScenario: (id: string) => void
  onServer: (name: string) => void
  onParse: (text: string, name: string, format: ScriptFormat | 'auto', source: 'upload' | 'paste') => void
  onConfirm: () => void
  onDiscard: () => void
  onError: (msg: string) => void
}) {
  const [tab, setTab] = useState<Tab>('library')
  const [pasted, setPasted] = useState('')
  const [pasteName, setPasteName] = useState('')
  const [pasteFormat, setPasteFormat] = useState<ScriptFormat | 'auto'>('auto')
  const tabs: [Tab, string][] = [['library', '시나리오 라이브러리'], ['upload', '파일 업로드'], ['paste', '붙여넣기'], ...(props.scripts.length ? [['server', '서버 폴더'] as [Tab, string]] : [])]

  const onFile = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = '' // the same file can be chosen again after fixing it
    if (!file) return
    const r = await readScriptFile(file)
    if (r.ok) props.onParse(r.text, r.name, r.format, 'upload')
    else props.onError(r.error)
  }

  return (
    <div className="xl">
      <div className="seg xl-tabs" role="tablist" aria-label="대화 불러오기 방법">
        {tabs.map(([k, label]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} className={`seg__btn${tab === k ? ' is-active' : ''}`} onClick={() => setTab(k)}>
            {label}
          </button>
        ))}
      </div>

      {tab === 'library' && (
        <div className="xl-cards">
          {props.library.length === 0 && <p className="hint">내장 시나리오가 없어요.</p>}
          {props.library.map((m) => (
            <button
              key={m.id}
              type="button"
              className={`xl-card${props.current?.scenario_id === m.id ? ' is-active' : ''}`}
              onClick={() => props.onScenario(m.id)}
              disabled={props.disabled}
            >
              <span className="xl-card__title">{m.title}</span>
              <span className="cue-chip cue-chip--cat">{m.category}</span>
              {m.description && <span className="xl-card__desc">{m.description}</span>}
              <span className="hint">
                {m.turns}턴 · {m.language.toUpperCase()}
                {roleText(m.roles) ? ` · ${roleText(m.roles)}` : ''}
              </span>
            </button>
          ))}
        </div>
      )}

      {tab === 'upload' && (
        <div className="xl-upload">
          <label className="btn btn--small">
            파일 선택 (.txt / .json / .csv)
            <input type="file" accept=".txt,.json,.csv,text/plain,application/json,text/csv" onChange={(e) => void onFile(e)} hidden disabled={props.disabled} />
          </label>
          <p className="hint">
            UTF-8, {MAX_SCRIPT_BYTES / 1024} KB·500턴 이하. 파일은 브라우저에서 읽어 해석만 하고 서버에 저장하지 않아요. 형식: <code>A: 발화</code> 한 줄에 하나(txt),{' '}
            <code>{'{"title": "...", "turns": [{"speaker": "A", "text": "..."}]}'}</code>(json), <code>speaker,text</code>(csv).
          </p>
        </div>
      )}

      {tab === 'paste' && (
        <form
          className="xl-paste"
          onSubmit={(e) => {
            e.preventDefault()
            if (pasted.trim()) props.onParse(pasted, pasteName, pasteFormat, 'paste')
          }}
        >
          <textarea value={pasted} onChange={(e) => setPasted(e.target.value)} rows={7} placeholder={'A: 안녕하세요.\nB: 반갑습니다.\nB: 오래 기다리셨죠?'} maxLength={MAX_SCRIPT_BYTES} />
          <div className="lab-row">
            <input value={pasteName} onChange={(e) => setPasteName(e.target.value)} placeholder="이름 (선택)" maxLength={60} />
            <select value={pasteFormat} onChange={(e) => setPasteFormat(e.target.value as ScriptFormat | 'auto')} aria-label="형식">
              <option value="auto">형식 자동 감지</option>
              <option value="txt">txt (A: …)</option>
              <option value="json">json</option>
              <option value="csv">csv</option>
            </select>
            <button type="submit" className="btn btn--small" disabled={!pasted.trim() || props.disabled}>
              해석하고 미리보기
            </button>
          </div>
        </form>
      )}

      {tab === 'server' && (
        <div className="lab-row">
          <select defaultValue="" onChange={(e) => e.target.value && props.onServer(e.target.value)} disabled={props.disabled} aria-label="서버 스크립트">
            <option value="">(서버 폴더의 스크립트 선택)</option>
            {props.scripts.map((o) => (
              <option key={o.name} value={o.name}>
                {o.name}
              </option>
            ))}
          </select>
          <span className="hint">EXPLORE_SCRIPT_DIR (git 제외 폴더)</span>
        </div>
      )}

      {props.preview && <Preview p={props.preview} onLoad={props.onConfirm} onDiscard={props.onDiscard} />}
    </div>
  )
}
