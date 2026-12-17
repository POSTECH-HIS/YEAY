// Dashboard 진행 → live conversation, in two views (midterm feedback 2026-12-17: one screen held the topic, suggestions,
// flow, transcript, participants, status and model, too much for the two people looking at it):
//   참가자 화면  what the people need while they talk: the current topic and the cards, each with one short reason
//   운영자 화면  everything: round steps and times, the detailed reasons, topic flow, transcript, diagnostics

import { useEffect, useRef, useState } from 'react'
import type { RoundProgress, SharedSession } from '../../api/client'
import { cardView, num, personTags, progressSteps, roundPipeline, speakerLabel } from '../../term/model'
import { TopicRadar } from './Visuals'
import { B, Tx } from '../Tx'
import { Why } from './Why'
import { bi, plain, serverText } from '../../i18n'

const STEP_MARK = { done: '✓', active: '●', waiting: '○', skipped: '–' } as const

/** The latest round step by step with the measured times, so a demo shows what happens and how long it takes. */
function RoundPipeline({ p }: { p: RoundProgress | null }) {
  const [now, setNow] = useState(() => Date.now())
  const running = p?.stage === 'generating' || p?.stage === 'explaining'
  useEffect(() => {
    if (!running) return
    const id = window.setInterval(() => setNow(Date.now()), 500)
    return () => window.clearInterval(id)
  }, [running])
  const { steps, totalMs } = roundPipeline(p, now) // now only matters while a step runs (the timer above)
  return (
    <div className="pipe" aria-label={plain(bi('이번 추천 진행 단계', 'This round, step by step'))}>
      <ol className="pipe__steps">
        {steps.map((st) => (
          <li key={st.key} className={`pipe__step is-${st.state}`}>
            <span className="pipe__mark" aria-hidden>{STEP_MARK[st.state]}</span>
            <span className="pipe__label"><Tx inline>{st.label}</Tx></span>
            {st.detail && <span className="pipe__detail"><Tx inline>{st.detail}</Tx></span>}
          </li>
        ))}
      </ol>
      {totalMs != null && <p className="pipe__total"><Tx inline>{bi(`발화가 끝나고 카드가 뜨기까지 ${num(totalMs)}초`, `From the end of the turn to the cards: ${num(totalMs)} s`)}</Tx></p>}
    </div>
  )
}

export type LiveView = 'people' | 'operator'

function CurrentTopic({ s }: { s: SharedSession }) {
  const topic = s.context?.current_topic ?? s.current_topic
  return (
    <section className="now" aria-labelledby="now-title">
      <p id="now-title" className="now__label"><B ko="지금 대화 주제" en="Current topic" /></p>
      <p className={`now__topic ${topic ? '' : 'is-empty'}`}>{topic ?? <Tx>{bi('아직 정해지지 않았어요', 'Not decided yet')}</Tx>}</p>
    </section>
  )
}

/** The people's view: the current topic and the cards with one short reason each. Nothing to operate. */
export function LivePeople({ s }: { s: SharedSession }) {
  const tags = personTags(s.participants)
  return (
    <div className="live__main live__main--people">
      <CurrentTopic s={s} />
      <section className="recs recs--people" aria-labelledby="recs-title">
        <h3 id="recs-title"><B ko="이런 이야기는 어때요?" en="How about these?" /> {s.generating && <span className="chip chip--live"><B ko="고르는 중" en="Picking" inline /></span>}</h3>
        {s.suggestions.length ? (
          <ol className="recs__list">
            {s.suggestions.map((x) => {
              const c = cardView(x, tags)
              return (
                <li key={c.id ?? c.topic} className={`rec rec--${c.common ? 'common' : c.owner ?? 'conv'}`}>
                  <b className="rec__topic">{c.topic}</b>
                  <p className="rec__brief"><Tx>{c.brief}</Tx></p>
                </li>
              )
            })}
          </ol>
        ) : <p className="empty-line"><Tx>{s.recommendation?.message ? serverText(s.recommendation.message) : bi('대화가 조금 이어지면 이야깃거리가 나타나요.', 'Topics appear once you talk a little.')}</Tx></p>}
      </section>
    </div>
  )
}

export function Live({ s }: { s: SharedSession }) {
  const bottom = useRef<HTMLLIElement | null>(null)
  const count = s.turns.length
  useEffect(() => { bottom.current?.scrollIntoView({ block: 'nearest' }) }, [count])
  const topic = s.context?.current_topic ?? s.current_topic
  return (
    <div className="live__main">
      <section className="now" aria-labelledby="now-title">
        <p id="now-title" className="now__label"><B ko="지금 대화 주제" en="Current topic" /></p>
        <p className={`now__topic ${topic ? '' : 'is-empty'}`}>{topic ?? <Tx>{bi('아직 정해지지 않았어요', 'Not decided yet')}</Tx>}</p>
        {s.context && <p className="now__meta">{s.context.topic_transition}{s.context.conversation_direction ? ` · ${s.context.conversation_direction}` : ''}</p>}
      </section>
      <section className="recs" aria-labelledby="recs-title">
        <h3 id="recs-title"><B ko="추천 주제" en="Suggested topics" /> {s.generating && <span className="chip chip--live"><B ko="고르는 중" en="Picking" inline /></span>}</h3>
        <RoundPipeline p={s.progress ?? null} />
        {s.suggestions.length ? (
          <ol className="recs__list">
            {s.suggestions.map((x) => {
              const c = cardView(x, personTags(s.participants))
              return (
                <li key={c.id ?? c.topic} className={`rec rec--${c.common ? 'common' : c.owner ?? 'conv'}`}>
                  <div className="rec__top"><b>{c.topic}</b><span className="rec__owner"><Tx inline>{c.ownerLabel}</Tx></span>
                    {c.feedback && <span className="chip"><Tx inline>{c.feedback === 'talked' ? bi('얘기함', 'Talked') : bi('넘김', 'Skipped')}</Tx></span>}</div>
                  <p className="rec__brief"><Tx>{c.brief}</Tx></p>
                  <p><Tx>{c.explanation}</Tx></p>
                  <Why why={c.why} compact />
                </li>
              )
            })}
          </ol>
        ) : <p className="empty-line"><Tx>{s.recommendation?.status === 'error'
          ? bi('이번에는 추천을 만들지 못했어요. 이유는 오른쪽 ‘상태’에 있어요.', 'No suggestions this time. See ‘Status’ on the right for why.')
          : s.recommendation?.message ? serverText(s.recommendation.message) : bi('대화가 조금 이어지면 추천이 나타나요.', 'Suggestions appear once you talk a little.')}</Tx></p>}
      </section>
      <section className="flow" aria-label={plain(bi('대화 흐름', 'Conversation flow'))}><TopicRadar s={s} /></section>
      <section className="tr" aria-labelledby="tr-title">
        <h3 id="tr-title"><B ko="전사" en="Transcript" /> <span className="tr__hint"><B ko="자동 전사 · 자동 화자 구분" en="Auto transcript · auto speakers" inline /></span></h3>
        {s.turns.length === 0 ? <p className="empty-line"><B ko="아직 발화가 없어요." en="No turns yet." /></p> : (
          <ol className="tr__list">
            {s.turns.map((t, i) => {
              const l = speakerLabel(t, personTags(s.participants))
              return (
                <li key={t.utterance_id ?? i} ref={i === s.turns.length - 1 ? bottom : undefined}>
                  <span className={`ph-spk ph-spk--${l.tone}`}><Tx inline>{l.text}</Tx></span>
                  <span className="tr__text">{t.text}</span>
                  {t.source === 'asr' && l.detail ? <span className="tr__meta"><Tx inline>{l.detail}</Tx></span> : null}
                </li>
              )
            })}
          </ol>
        )}
      </section>
      <details className="diag">
        <summary><B ko="진단 정보" en="Diagnostics" inline /></summary>
        <ul>
          {progressSteps(s).map((st) => <li key={st.key}>{st.done ? '✓' : '·'} <Tx inline>{st.label}</Tx>: <Tx inline>{st.detail}</Tx></li>)}
          <li><B ko="트리거" en="Trigger" inline />: {s.recommendation?.trigger ?? '—'} · <B ko="개인화" en="Personalisation" inline />: {s.recommendation?.personalization ?? '—'}</li>
          <li><B ko="사용한 프로필 버전" en="Profile versions used" inline />: {Object.entries(s.recommendation?.model_versions ?? {}).map(([sp, v]) => `${sp} ${v.kind}${v.revision != null ? ` v${v.revision}` : ''}`).join(' · ') || '—'}</li>
          <li><B ko="세션 버전" en="Session version" inline /> {s.version} · id {s.session_id.slice(0, 8)}…</li>
        </ul>
      </details>
    </div>
  )
}
