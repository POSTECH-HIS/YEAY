// 프로필 → 버전: every build / edit, never overwritten.

import { useEffect } from 'react'
import { bi } from '../../i18n'
import { B, Tx } from '../Tx'
import type { Ops } from './profileShared'

const ACTION_LABEL: Record<string, string> = {
  build: bi('분석', 'Analysis'), migrated: bi('이전 형식에서 옮김', 'Moved from old format'), patch: bi('답·수정', 'Answer / edit'),
  add: bi('직접 추가', 'Added by hand'), remove: bi('삭제', 'Delete'), describe: bi('설명 추가', 'Descriptions added'),
}

export function Versions({ current, ops }: { current: number; ops: Ops }) {
  const { versions, loadVersions } = ops
  useEffect(() => {
    void loadVersions()
  }, [loadVersions, current])
  return (
    <section className="pf-card">
      <h3><B ko="프로필 버전" en="Profile versions" /></h3>
      <p className="pf-muted"><B ko="분석하거나 답을 바꿀 때마다 새 버전이 저장되고 이전 버전은 덮어쓰지 않아요. 추천마다 그때 쓴 버전이 기록돼요." en="Every analysis or answer change saves a new version; earlier versions are never overwritten. Each suggestion records the version it used." /></p>
      {!versions ? <p className="pf-muted"><B ko="불러오는 중…" en="Loading…" /></p> : (
        <table className="pf-table">
          <thead><tr><th><B ko="버전" en="Version" /></th><th><B ko="시각" en="Time" /></th><th><B ko="무엇" en="What" /></th><th><B ko="관심사" en="Interests" /></th><th><B ko="답한 것" en="Answered" /></th><th><B ko="추론" en="Inference" /></th></tr></thead>
          <tbody>
            {versions.map((v) => (
              <tr key={v.revision} className={v.revision === current ? 'is-current' : ''}>
                <td>v{v.revision}{v.revision === current && <> · <B ko="지금" en="current" inline /></>}</td><td>{new Date(v.at).toLocaleString('ko-KR', { hour12: false })}</td>
                <td><Tx inline>{ACTION_LABEL[v.action] ?? v.action}</Tx></td><td>{v.interest_count}</td><td>{v.validated_count}</td>
                <td>{v.engine ?? <B ko="예전 방식" en="Old method" inline />}{v.model ? ` · ${v.model}` : ''}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}
