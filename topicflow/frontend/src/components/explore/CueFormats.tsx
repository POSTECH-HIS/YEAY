// Renderers for one social suggestion in each cue format. Pure presentation: all text is React text (never HTML);
// visuals are deterministic SVG built from validated structured output. A format that is invalid or not
// applicable shows its limitation instead of a picture (it is never silently replaced).

import { BUBBLE_ICON, iconFor } from '../../explore/icons'
import { DIAGRAM_H, DIAGRAM_W, layoutDiagram } from '../../explore/diagramLayout'
import type { DiagramFormat, FormatKey, IconFormat, PictorialFormat, Representations, Speaker, TextFormat } from '../../explore/types'

const ERROR_KO: Record<string, string> = {
  keyword_not_1_to_3_word_phrase: '1~3어절 명사구가 아님',
  short_text_not_2_to_8_words: '짧은 텍스트 길이 규칙 위반',
  short_text_is_a_sentence: '짧은 텍스트가 완성된 문장임',
  full_sentence_too_short: '문장이 너무 짧음',
  template_placeholder: '형식 틀(~, <…>)을 그대로 씀',
  empty_or_foreign_text: '비어 있거나 외국 문자 섞임',
  diagram_needs_2_to_5_unique_nodes: '노드 2~5개 규칙 위반',
  diagram_edge_to_unknown_node: '없는 노드를 잇는 연결',
  diagram_label_invalid: '노드 이름 오류',
}

export function Limitation({ title, detail }: { title: string; detail?: string | null }) {
  return (
    <div className="xf-limit" role="note">
      <b>{title}</b>
      {detail && <span>{detail}</span>}
    </div>
  )
}

function TextCue({ f, kind }: { f: TextFormat; kind: 'keyword' | 'short_text' | 'full_sentence' }) {
  return (
    <div className={`xf-text xf-text--${kind}${f.status === 'invalid' ? ' xf-text--invalid' : ''}`}>
      <p>{f.text}</p>
      {f.status === 'invalid' && <Limitation title="형식 규칙 위반 (그대로 표시)" detail={ERROR_KO[f.error ?? ''] ?? f.error} />}
    </div>
  )
}

function IconRow({ icons, size }: { icons: string[]; size: number }) {
  return (
    <div className="xf-icons" aria-hidden>
      {icons.map((id, i) => {
        const Icon = iconFor(id)
        return <Icon key={`${id}-${i}`} size={size} strokeWidth={1.8} />
      })}
    </div>
  )
}

function IconCue({ f, withLabel }: { f: IconFormat; withLabel: boolean }) {
  if (withLabel && f.status === 'not_provided') return <Limitation title="짧은 말이 생성되지 않음" detail="아이콘만 형식만 있음" />
  return (
    <div className="xf-iconcue" aria-label={`아이콘: ${f.icons.join(', ')}${withLabel && f.label ? `, ${f.label}` : ''}`}>
      <IconRow icons={f.icons} size={withLabel ? 34 : 42} />
      {withLabel && f.label && <span className="xf-iconcue__label">{f.label}</span>}
    </div>
  )
}

function DiagramCue({ f, assisted }: { f: DiagramFormat; assisted: Speaker }) {
  if (f.status === 'not_applicable') return <Limitation title="관계도로 표현하지 않음" detail={f.model_limitation} />
  const { nodes, edges } = layoutDiagram(f.nodes ?? [], f.edges ?? [])
  const partner = assisted === 'A' ? 'B' : 'A'
  const roleLabel = (role: string, label: string) =>
    role === 'user' && /^[AB]$/.test(label) ? `나 (${assisted})` : role === 'partner' && /^[AB]$/.test(label) ? `상대 (${partner})` : label
  return (
    <>
      <svg className="xf-diagram" viewBox={`0 0 ${DIAGRAM_W} ${DIAGRAM_H}`} role="img" aria-label="관계도 단서">
        <defs>
          <marker id="xf-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
            <path d="M0 0L10 5L0 10z" className="xf-diagram__arrow" />
          </marker>
        </defs>
        {edges.map((e, i) => (
          <g key={i}>
            <line x1={e.x1} y1={e.y1} x2={e.x2} y2={e.y2} className="xf-diagram__edge" markerEnd="url(#xf-arrow)" />
            {e.label && (
              <text x={(e.x1 + e.x2) / 2} y={(e.y1 + e.y2) / 2 - 5} textAnchor="middle" className="xf-diagram__elabel">
                {e.label}
              </text>
            )}
          </g>
        ))}
        {nodes.map((n) => (
          <g key={n.id} className={`xf-diagram__node xf-diagram__node--${n.role}`}>
            <rect x={n.x - n.w / 2} y={n.y - n.h / 2} width={n.w} height={n.h} rx={n.role === 'action' ? 14 : 7} />
            <text x={n.x} y={n.y} textAnchor="middle" dominantBaseline="central">
              {roleLabel(n.role, n.label)}
            </text>
          </g>
        ))}
      </svg>
      {f.status === 'invalid' && <Limitation title="관계도 구조 오류 (유효한 부분만 표시)" detail={ERROR_KO[f.error ?? ''] ?? f.error} />}
    </>
  )
}

const MOUTH: Record<string, string> = {
  warm: 'M -7 4 Q 0 10 7 4',
  curious: 'M -4 6 Q 0 3 4 6',
  careful: 'M -6 6 L 6 6',
  neutral: 'M -6 5 Q 0 7 6 5',
}

function Person({ x, active, label, mood }: { x: number; active: boolean; label: string; mood: string }) {
  return (
    <g transform={`translate(${x} 0)`} className={`xf-pic__person${active ? ' is-active' : ''}`}>
      <circle cx={0} cy={118} r={20} />
      <circle cx={-7} cy={114} r={2} className="xf-pic__eye" />
      <circle cx={7} cy={114} r={2} className="xf-pic__eye" />
      <path d={MOUTH[active ? mood : 'neutral']} transform="translate(0 118)" className="xf-pic__mouth" />
      <path d="M -26 178 Q 0 140 26 178 Z" />
      <text x={0} y={196} textAnchor="middle" className="xf-pic__name">
        {label}
      </text>
    </g>
  )
}

function PictorialCue({ f, assisted }: { f: PictorialFormat; assisted: Speaker }) {
  if (f.status === 'not_applicable') return <Limitation title="그림으로 충실히 표현할 수 없음" detail={f.model_limitation} />
  const actor = f.actor ?? 'user'
  const bubbleX = actor === 'partner' ? 230 : actor === 'both' ? 170 : 110
  const BubbleIcon = f.bubble && f.bubble !== 'none' ? BUBBLE_ICON[f.bubble] : null
  const topic = (f.icons ?? []).slice(0, 3)
  const partner = assisted === 'A' ? 'B' : 'A'
  return (
    <svg className="xf-pic" viewBox="0 0 340 210" role="img" aria-label={`그림 단서: ${actor} ${f.bubble ?? ''} ${topic.join(', ')}`}>
      <rect x={120} y={160} width={100} height={10} rx={4} className="xf-pic__table" />
      <rect x={160} y={146} width={20} height={14} rx={3} className="xf-pic__cup" />
      <Person x={70} active={actor !== 'partner'} label={`나 (${assisted})`} mood={f.mood ?? 'neutral'} />
      <Person x={270} active={actor !== 'user'} label={`상대 (${partner})`} mood={f.mood ?? 'neutral'} />
      {f.bubble !== 'none' && (
        <g transform={`translate(${bubbleX - 85} 8)`}>
          <rect width={170} height={64} rx={14} className="xf-pic__bubble" />
          <path d={actor === 'partner' ? 'M 120 64 L 140 84 L 132 64 Z' : 'M 38 64 L 22 84 L 52 64 Z'} className="xf-pic__bubble" />
          {BubbleIcon && <BubbleIcon x={10} y={18} width={28} height={28} className="xf-pic__kind" />}
          {topic.map((id, i) => {
            const Icon = iconFor(id)
            return <Icon key={id} x={52 + i * 38} y={16} width={32} height={32} />
          })}
        </g>
      )}
    </svg>
  )
}

/** Renders one format of a representation set; `participant` hides everything except the cue itself. */
export function FormatView({ k, reps, assisted }: { k: FormatKey; reps: Representations; assisted: Speaker }) {
  switch (k) {
    case 'keyword':
    case 'short_text':
    case 'full_sentence':
      return <TextCue f={reps[k]} kind={k} />
    case 'icon_only':
      return <IconCue f={reps.icon_only} withLabel={false} />
    case 'icon_label':
      return <IconCue f={reps.icon_label} withLabel />
    case 'diagram':
      return <DiagramCue f={reps.diagram} assisted={assisted} />
    case 'pictorial':
      return <PictorialCue f={reps.pictorial} assisted={assisted} />
  }
}
