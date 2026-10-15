import { useEffect, useRef, useState } from 'react'
import type { Speaker } from '../api/client'
import { CHUNK_MS, useLiveVoice, type CorrectionLabel, type Utterance } from '../hooks/useLiveVoice'
import { ChatForwarder, type ChatSpeaker, type ForwardRecord } from '../voice/chatForwarder'
import { CuePanel } from './CuePanel'
import type { Language, VadParams } from '../voice/liveVoiceClient'

function audioTime(ms: number): string {
  const m = Math.floor(ms / 60000)
  const s = (ms % 60000) / 1000
  return `${String(m).padStart(2, '0')}:${s.toFixed(1).padStart(4, '0')}`
}

function val(v: unknown, unit = ''): string {
  if (v === null || v === undefined || v === '') return '—'
  return `${typeof v === 'number' ? Math.round(v * 1000) / 1000 : String(v)}${unit}`
}

const VAD_FIELDS: [keyof VadParams, string, number, number, number][] = [
  ['threshold', 'VAD_THRESHOLD', 0.1, 0.95, 0.05],
  ['min_speech_ms', 'MIN_SPEECH_DURATION_MS', 32, 2000, 32],
  ['min_silence_ms', 'MIN_SILENCE_DURATION_MS', 96, 3000, 32],
  ['speech_pad_ms', 'SPEECH_PADDING_MS', 0, 1000, 32],
  ['max_utterance_ms', 'MAX_UTTERANCE_DURATION_MS', 2000, 30000, 500],
]

const STATUS_KO: Record<string, string> = { confirmed: '확정', provisional: '잠정', unknown: '미확인' }
const REASON_KO: Record<string, string> = {
  pending: '화자 분석 대기',
  short: '짧은 발화',
  low_confidence: '낮은 확신',
  no_speaker_activity: '화자 근거 없음',
  multiple_speakers: '두 사람 섞임',
  unconfirmed_speaker: '새 목소리 확인 중',
  extra_speaker: '등록된 두 화자와 다른 목소리',
  diarization_failed: '화자 분석 중단',
  diarization_overloaded: '화자 분석 과부하',
}

function Metric({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="lab-metric" title={hint}>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  )
}

function spkClass(label: string | undefined | null): string {
  return label === 'A' || label === 'B' ? label : 'unknown'
}

function SpeakerChip({ u }: { u: Utterance }) {
  if (u.speakerId === undefined && !u.correctedSpeaker) return null
  const label = u.correctedSpeaker ?? u.speakerId ?? 'unknown'
  const status = u.correctedSpeaker ? 'corrected' : (u.speakerStatus ?? 'unknown')
  const title = [
    u.correctedSpeaker ? `연구자 수정 (모델: ${u.speakerId ?? '—'})` : STATUS_KO[status] ?? status,
    u.speakerReason ? REASON_KO[u.speakerReason] ?? u.speakerReason : null,
    u.speakerConfidence != null ? `confidence ${u.speakerConfidence}` : null,
  ]
    .filter(Boolean)
    .join(' · ')
  return (
    <span className={`spk spk--${spkClass(label)} spk--${status}`} title={title}>
      {label === 'unknown' ? '?' : label}
    </span>
  )
}

function forwardText(rec: ForwardRecord | undefined): string | null {
  if (!rec) return null
  switch (rec.state) {
    case 'sent':
      return `→ 대화 ${rec.sentSpeaker}${rec.laterSpeaker ? ` (전송 후 화자 변경: ${rec.laterSpeaker} — 대화 탭은 그대로)` : ''}`
    case 'waiting_speaker':
      return '→ 대화: 화자 확인 대기'
    case 'held':
      return '→ 대화: 보류 (화자 미확인)'
    case 'failed':
      return '→ 대화: 전송 실패'
    default:
      return '→ 대화: 전송 중'
  }
}

interface ForwardDeps {
  onSendToChat?: (speaker: Speaker, text: string) => Promise<boolean>
  canSendToChat?: () => boolean
  chatSpeaker: Speaker
  sendToChat: boolean
}

/** The forwarder lives as long as the view; it reads the latest props from `deps` (a stable holder object
 *  updated after each render) only when it sends. */
function createForwarder(deps: ForwardDeps): ChatForwarder {
  return new ChatForwarder({
    send: (speaker: ChatSpeaker, text: string) => deps.onSendToChat?.(speaker, text) ?? Promise.resolve(false),
    canSend: () => deps.canSendToChat?.() ?? true,
    fallbackSpeaker: () => deps.chatSpeaker,
  })
}

interface Props {
  /** Optional bridge to the chat view: committed finals become conversation turns. */
  onSendToChat?: (speaker: Speaker, text: string) => Promise<boolean>
  canSendToChat?: () => boolean
}

export function LiveVoiceLab({ onSendToChat, canSendToChat }: Props) {
  const [sendToChat, setSendToChat] = useState(false)
  const [chatSpeaker, setChatSpeaker] = useState<Speaker>('A')
  const [deps] = useState<ForwardDeps>(() => ({ chatSpeaker: 'A', sendToChat: false }))
  useEffect(() => {
    Object.assign(deps, { onSendToChat, canSendToChat, chatSpeaker, sendToChat })
  }, [deps, onSendToChat, canSendToChat, chatSpeaker, sendToChat])
  const [forwarder] = useState(() => createForwarder(deps))
  const [, setForwardVersion] = useState(0)
  useEffect(() => forwarder.onChange(() => setForwardVersion((x) => x + 1)), [forwarder])

  const v = useLiveVoice(
    (u: Utterance) => {
      if (deps.sendToChat && deps.onSendToChat && u.text) forwarder.add({ key: u.key, text: u.text, speakerId: u.speakerId ?? null, correctedSpeaker: null })
    },
    (u: Utterance) => forwarder.update(u.key, { speakerId: u.speakerId ?? null, correctedSpeaker: u.correctedSpeaker ?? null }),
  )
  const [vadDraft, setVadDraft] = useState<VadParams | null>(null)
  const [follow, setFollow] = useState(true)
  const transcriptRef = useRef<HTMLDivElement>(null)
  const logRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (follow) transcriptRef.current?.scrollTo({ top: transcriptRef.current.scrollHeight })
  }, [v.utterances, follow])
  useEffect(() => {
    logRef.current?.scrollTo({ top: logRef.current.scrollHeight })
  }, [v.log])

  const s = v.server
  const d = (s.diar ?? null) as Record<string, unknown> | null
  const activity = (d?.activity ?? {}) as Record<string, number>
  const stt = v.status?.stt
  const ds = v.status?.diarization
  const vad = vadDraft ?? v.vad
  const levelPct = Math.min(100, Math.round(Math.sqrt(v.level.level) * 140))
  const finals = v.utterances.filter((u) => u.final && u.text).length
  const busy = v.conn === 'connecting' || v.conn === 'stopping' || v.mic === 'starting'
  const connected = v.conn !== 'disconnected'
  const diarOnSession = v.diar?.enabled === true && connected
  const autoSpeaker = connected ? diarOnSession : v.diarWanted && ds?.available !== false
  const unknownCount = v.utterances.filter((u) => u.final && u.text && (u.correctedSpeaker ?? u.speakerId) === 'unknown').length

  const correct = (u: Utterance, label: CorrectionLabel) => void v.correctSpeaker(u, label)
  // voice utterance ids cited as evidence by the visible cue (highlighted in the transcript)
  const evidenceIds = new Set(
    (v.cue.current?.evidence_utterance_ids ?? []).map((id) => v.cue.utterances.find((x) => x.id === id)?.source_id).filter((x): x is string => !!x),
  )

  return (
    <div className="lab">
      {v.error && (
        <div className="alert" role="alert">
          <span>{v.error}</span>
          <button type="button" className="alert__close" onClick={v.dismissError} aria-label="닫기">
            ×
          </button>
        </div>
      )}
      {v.status && !v.status.available && (
        <p className="alert">서버에서 음성 인식을 사용할 수 없어요 ({v.status.reason}). backend 의존성과 VOICE_ENABLED 설정을 확인해 주세요.</p>
      )}

      {/* A. Connection controls */}
      <section className="lab-panel" aria-label="연결">
        <h2>A. 연결</h2>
        <div className="lab-row">
          {v.conn === 'disconnected' ? (
            <button type="button" className="btn" onClick={() => void v.connect()} disabled={busy}>
              Connect
            </button>
          ) : (
            <button type="button" className="btn" onClick={() => void v.disconnect()}>
              Disconnect
            </button>
          )}
          {v.mic === 'on' ? (
            <button type="button" className="btn btn--danger" onClick={() => void v.stopMic()}>
              ■ Stop Microphone
            </button>
          ) : (
            <button type="button" className="btn btn--primary" onClick={() => void v.startMic()} disabled={busy || v.status?.available === false}>
              ● Start Microphone
            </button>
          )}
          <span className={`pill pill--${v.conn === 'connected' ? 'ok' : v.conn === 'disconnected' ? 'off' : 'warn'}`}>WS {v.conn}</span>
          <span className={`pill pill--${v.permission === 'granted' ? 'ok' : v.permission === 'denied' ? 'bad' : 'off'}`}>마이크 권한 {v.permission}</span>
          <span className={`pill pill--${v.mic === 'on' ? 'rec' : 'off'}`}>{v.mic === 'on' ? '녹음 중' : v.mic === 'starting' ? '시작 중' : '마이크 꺼짐'}</span>
        </div>
        <div className="lab-row lab-row--fields">
          <label>
            입력 장치
            <select value={v.deviceId} onChange={(e) => v.setDeviceId(e.target.value)} disabled={v.mic !== 'off'}>
              <option value="">기본 마이크</option>
              {v.devices.map((dev, i) => (
                <option key={dev.deviceId || i} value={dev.deviceId}>
                  {dev.label || `마이크 ${i + 1} (권한 허용 후 이름 표시)`}
                </option>
              ))}
            </select>
          </label>
          <label>
            언어
            <select value={v.language} onChange={(e) => v.setLanguage(e.target.value as Language)}>
              <option value="auto">Auto</option>
              <option value="ko">Korean</option>
              <option value="en">English</option>
            </select>
          </label>
          <span className="lab-kv">
            STT <b>{stt ? `${stt.model} · ${stt.device} · ${stt.compute_type}` : '—'}</b> ({stt?.state ?? '연결 안 됨'}
            {stt?.state === 'loading' ? ' — 모델 로딩 중' : ''})
          </span>
          {v.sessionId && <span className="lab-kv">session <code>{v.sessionId}</code></span>}
        </div>
        <label className="lab-check" title="한 세션은 하나의 화자 모델 상태를 유지해요. 바꾸면 다음 Connect부터 적용돼요.">
          <input type="checkbox" checked={v.diarWanted} disabled={connected || ds?.available === false} onChange={(e) => v.setDiarWanted(e.target.checked)} />
          자동 화자 구분 (A/B)
          <span className="hint">
            {ds?.available === false
              ? `사용 불가: ${ds.reason ?? '—'}`
              : connected
                ? diarOnSession
                  ? '이 세션: 켜짐'
                  : `이 세션: 꺼짐${v.diar?.reason && v.diar.reason !== 'off' ? ` (${v.diar.reason})` : ''}`
                : '다음 연결부터 적용'}
          </span>
        </label>
        {onSendToChat && (
          <div className="lab-check">
            <label className="lab-check lab-check--inline">
              <input type="checkbox" checked={sendToChat} onChange={(e) => setSendToChat(e.target.checked)} />
              확정 문장을 대화 탭으로 보내기 (기본 꺼짐, 추천 기능이 실행됨)
            </label>
            {autoSpeaker ? (
              <span className="hint">화자: 자동(A/B). 화자를 모르는 문장은 잠시 기다린 뒤 보내지 않고 보류해요.</span>
            ) : (
              <label className="lab-check lab-check--inline">
                화자
                <select value={chatSpeaker} onChange={(e) => setChatSpeaker(e.target.value as Speaker)}>
                  <option value="A">A</option>
                  <option value="B">B</option>
                </select>
                (자동 화자 구분이 꺼진 세션)
              </label>
            )}
          </div>
        )}
      </section>

      <div className="lab-grid3">
        {/* B. Live transcript */}
        <section className="lab-panel lab-panel--transcript" aria-label="실시간 전사">
          <div className="lab-panel__bar">
            <h2>B. 실시간 전사</h2>
            <label className="lab-check">
              <input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} /> 자동 스크롤
            </label>
            <button type="button" className="btn btn--ghost btn--small" onClick={v.clearDisplay} title="화면만 지웁니다. 서버에 저장된 확정 전사와 화자 수정은 지워지지 않아요.">
              화면 지우기
            </button>
          </div>
          <div className="transcript" ref={transcriptRef} aria-live="polite">
            {v.utterances.length === 0 && <p className="empty">Start Microphone을 누르고 말해 보세요. 말하는 동안 회색 임시 전사가, 말이 끝나면 확정 전사가 표시돼요.</p>}
            {v.utterances.map((u) => {
              const rec = forwarder.records.get(u.key)
              const label = u.correctedSpeaker ?? u.speakerId
              return (
                <div key={u.key} className={`utt ${u.final ? (u.text ? 'utt--final' : 'utt--empty') : 'utt--partial'} utt--spk-${spkClass(label)}${u.sessionId === v.sessionId && evidenceIds.has(u.id) ? ' utt--evidence' : ''}`}>
                  <span className="utt__time">[{audioTime(u.startMs)}]</span>
                  <span className="utt__body">
                    <SpeakerChip u={u} />
                    <span className="utt__text">{u.final ? u.text || `(인식된 말 없음: ${u.empty})` : u.text || '…'}</span>
                  </span>
                  <span className="utt__meta">
                    {u.id}
                    {u.language ? ` · ${u.language}` : ''}
                    {!u.final && ` · partial r${u.revision}`}
                    {u.speakerStatus && ` · 화자 ${STATUS_KO[u.speakerStatus]}${u.speakerConfidence != null ? ` ${Math.round(u.speakerConfidence * 100)}%` : ''}`}
                    {u.speakerReason && ` (${REASON_KO[u.speakerReason] ?? u.speakerReason})`}
                    {u.overlapMs ? ` · 겹침 ${u.overlapMs} ms` : ''}
                    {u.final && u.text && ` · stt ${u.sttMs} ms · 서버 ${u.serverLatencyMs} ms${u.clientLatencyMs != null ? ` · 브라우저 ${u.clientLatencyMs} ms` : ''}`}
                    {u.diarWaitMs ? ` · 화자 대기 ${u.diarWaitMs} ms` : ''}
                  </span>
                  {(u.revisedFrom || u.correctedSpeaker || (u.speakerReason === 'multiple_speakers' && u.segments?.length)) && (
                    <span className="utt__meta utt__meta--spk">
                      {u.revisedFrom && `↺ 모델이 화자 수정: ${u.revisedFrom.speakerId}/${STATUS_KO[u.revisedFrom.status]} → ${u.speakerId}/${STATUS_KO[u.speakerStatus ?? 'unknown']} `}
                      {u.correctedSpeaker && `✎ 연구자 수정: ${u.correctedSpeaker} (모델 예측 ${u.speakerId ?? '—'}) `}
                      {u.speakerReason === 'multiple_speakers' &&
                        `구간: ${u.segments!.map((g) => `${g.speaker} ${audioTime(g.start_ms)}–${audioTime(g.end_ms)}`).join(' · ')}`}
                    </span>
                  )}
                  {u.final && u.text && (u.speakerId !== undefined || rec) && (
                    <span className="utt__meta utt__actions">
                      {u.speakerId !== undefined && (
                        <>
                          수정:
                          {(['A', 'B', 'unknown'] as const).map((lab) => (
                            <button
                              key={lab}
                              type="button"
                              className={`spk-btn spk-btn--${spkClass(lab)}${u.correctedSpeaker === lab ? ' is-active' : ''}`}
                              onClick={() => correct(u, lab)}
                              title={lab === 'unknown' ? '화자 미확인으로 표시' : `${lab}로 수정`}
                            >
                              {lab === 'unknown' ? '?' : lab}
                            </button>
                          ))}
                          {u.correctedSpeaker && (
                            <button type="button" className="spk-btn" onClick={() => correct(u, null)} title="수정 취소 (모델 예측으로)">
                              ↶
                            </button>
                          )}
                        </>
                      )}
                      {rec && <span className={`fwd fwd--${rec.state}`}>{forwardText(rec)}</span>}
                      {rec && (rec.state === 'held' || rec.state === 'failed') && (
                        <>
                          {(['A', 'B'] as const).map((lab) => (
                            <button key={lab} type="button" className="spk-btn" onClick={() => void forwarder.sendNow(u.key, lab)} title="이 문장을 지금 대화 탭에 추가 (순서가 뒤로 밀릴 수 있어요)">
                              {lab}로 보내기
                            </button>
                          ))}
                        </>
                      )}
                    </span>
                  )}
                </div>
              )
            })}
          </div>
        </section>

        {/* F. Conversational cues (center: cue, right: decision / state / evidence / latency) */}
        <CuePanel
          model={v.cue}
          unavailable={connected && !v.cue.available ? '서버에서 꺼짐' : null}
          onConfig={v.cueConfig}
          onTrigger={() => v.cueAction('cue.trigger')}
          onForce={v.cue.timing?.allow_force ? () => v.cueAction('cue.force') : undefined}
          onDismiss={() => v.cueAction('cue.dismiss')}
          onReset={() => v.cueAction('cue.reset')}
          busy={v.cue.metrics.busy === true}
          clientDisplayMs={v.cueClientMs}
          note={connected ? undefined : '설정은 다음 Connect에 함께 보내요. 단서는 확정 발화가 들어올 때 판단해요.'}
        />
      </div>

      <div className="lab-cols">
        <div className="lab-side">
          {/* C. Audio status */}
          <section className="lab-panel" aria-label="오디오 상태">
            <h2>C. 오디오 상태</h2>
            <div className="meter" aria-label={`입력 레벨 ${levelPct}%`}>
              <div className={`meter__bar ${s.vad_state === 'speech' ? 'is-speech' : ''}`} style={{ width: `${levelPct}%` }} />
            </div>
            <dl className="lab-metrics">
              <Metric label="음성 활동 (VAD)" value={`${val(s.vad_state)} (p=${val(s.vad_prob)})`} />
              <Metric label="버퍼 길이" value={val(s.buffer_ms, ' ms')} hint="서버 수신 대기열 + 현재 발화 + 32 ms 미만 잔여" />
              <Metric label="현재 발화 길이" value={val(s.utterance_ms, ' ms')} />
              <Metric label="확정 발화 수" value={String(finals)} hint={`서버 집계: ${val(s.finalized)} (빈 결과 ${val(s.empty_finals)})`} />
            </dl>
          </section>

          {/* Speakers (diarization) */}
          <section className="lab-panel" aria-label="화자 구분">
            <h2>화자 구분 (Diarization)</h2>
            {!diarOnSession ? (
              <p className="hint">
                {connected
                  ? `이 세션은 자동 화자 구분이 꺼져 있어요${v.diar?.reason && v.diar.reason !== 'off' ? ` (${v.diar.reason})` : ''}.`
                  : ds?.available
                    ? `${ds.model} · ${ds.device}${ds.embed_model ? ` + ${ds.embed_model.split('/').pop()}` : ''} 준비됨. 연결하면 시작해요.`
                    : `사용 불가 (${ds?.reason ?? ds?.state ?? '—'})`}
              </p>
            ) : (
              <>
                {v.diarFailed && <p className="alert">화자 분석이 중단됐어요 ({v.diarFailed}). 이후 화자는 미확인으로 표시돼요.</p>}
                <div className="spk-now">
                  <span className="hint">지금 말하는 사람</span>
                  <span className={`spk spk--${spkClass(d?.current as string)} spk--confirmed spk--big`}>{(d?.current as string) ?? '—'}</span>
                  <span className="hint">감지된 화자 {v.speakers.length}/2</span>
                  {v.speakers.map((sp) => (
                    <span key={sp.label} className={`spk spk--${spkClass(sp.label)} spk--confirmed`} title={`모델 화자 ${sp.modelSpeakers.join(', ')} · ${(sp.atMs / 1000).toFixed(1)} s에 등록`}>
                      {sp.label}
                    </span>
                  ))}
                </div>
                <div className="spk-bars">
                  {['A', 'B', 'unknown'].map((lab) => (
                    <div key={lab} className="spk-bar">
                      <span>{lab === 'unknown' ? '?' : lab}</span>
                      <div className="meter">
                        <div className={`meter__bar spk-fill--${spkClass(lab)}`} style={{ width: `${Math.round((activity[lab] ?? 0) * 100)}%` }} />
                      </div>
                    </div>
                  ))}
                </div>
                <dl className="lab-metrics">
                  <Metric label="모델 처리 시간" value={val(d?.compute_ms_avg, ` ms / ${v.diar?.chunk_ms ?? 480} ms 청크`)} hint="Sortformer 한 청크 추론 (GPU, 평균)" />
                  <Metric label="화자 타임라인 지연" value={val(d?.lag_ms, ' ms')} hint={`받은 오디오 중 아직 화자 분석이 안 된 길이. 모델 구조상 ${v.diar?.input_latency_ms ?? 1040} ms 안팎은 정상`} />
                  <Metric label="final의 화자 대기" value={val(d?.final_wait_ms_avg, ' ms (평균)')} hint="STT가 끝난 뒤 화자 분석이 발화 끝까지 따라올 때까지 기다린 시간" />
                  <Metric label="화자 라벨 안정화" value={val(d?.label_latency_ms_avg, ' ms (평균)')} hint="VAD가 발화 끝을 판정한 시점 → 그 발화의 화자 판단이 더 바뀌지 않게 된 시점" />
                  <Metric label="화자 전환 / 모델 수정" value={`${val(d?.changes)} / ${val(d?.revisions)}`} />
                  <Metric label="미확인 발화" value={String(unknownCount)} />
                  <Metric label="모델이 본 화자 수" value={val(d?.model_speakers_seen)} hint="Sortformer 내부 화자 수 (같은 목소리가 둘로 나뉘면 목소리 유사도로 같은 라벨에 묶어요)" />
                  <Metric label="모델 / 장치" value={`${v.diar?.model ?? '—'} / ${v.diar?.device ?? '—'}`} />
                </dl>
              </>
            )}
          </section>

          {/* D. Performance metrics */}
          <section className="lab-panel" aria-label="성능 지표">
            <h2>D. 성능 지표</h2>
            <dl className="lab-metrics">
              <Metric label="WebSocket" value={v.conn} />
              <Metric label="입력 샘플레이트" value={val(v.client.inputSampleRate, ' Hz')} hint="AudioContext 샘플레이트 (브라우저)" />
              <Metric label="전송 샘플레이트" value="16000 Hz PCM16 mono" />
              <Metric label="청크 간격 (설정/실측)" value={`${CHUNK_MS} / ${val(v.client.sendIntervalMs && Math.round(v.client.sendIntervalMs), ' ms')}`} hint="브라우저 전송 간격 EWMA" />
              <Metric label="서버 수신 간격" value={val(s.frame_interval_ms, ' ms')} />
              <Metric label="서버 대기열" value={`${val(s.queue_frames)} 프레임 / ${val(s.queue_ms, ' ms')}`} />
              <Metric label="VAD 처리 시간" value={val(s.vad_ms_per_window, ' ms/32ms 창')} />
              <Metric label="STT 추론 (final 최근/평균)" value={`${val(s.stt_last_final_ms, ' ms')} / ${val(s.stt_final_ms_avg, ' ms')}`} />
              <Metric label="STT 추론 (partial 최근)" value={val(s.stt_last_partial_ms, ' ms')} />
              <Metric label="발화 종료 판정 → final" value={val(s.final_latency_ms_avg, ' ms (평균, 서버)')} hint="VAD가 발화 끝을 판정한 프레임 수신 → final 전송 (서버 단조 시계, 화자 대기 포함)" />
              <Metric label="종료 프레임 전송 → final 수신" value={val(v.client.lastFinalClientMs, ' ms (최근, 브라우저)')} hint="종료를 판정하게 한 프레임을 보낸 시각 → final 수신 (이 브라우저 시계, 네트워크 포함)" />
              <Metric label="partial 갱신 지연" value={`${val(v.client.lastPartialClientMs, ' ms')} (서버 ${val(v.client.lastPartialServerMs, ' ms')})`} hint="partial에 포함된 마지막 프레임 전송 → partial 수신" />
              <Metric label="드롭/오버런" value={`브라우저 ${v.client.framesDropped} · 서버 감지 ${val(s.dropped_frames)} · 오버런 ${val(s.overruns)}`} />
              <Metric label="STT 대기 작업" value={`${val(s.stt_pending)}${s.stt_busy ? ' (추론 중)' : ''} · 건너뛴 partial ${val(s.stt_skipped_partials)}`} />
              <Metric label="모델 / 장치" value={stt ? `${stt.model} / ${stt.device}` : '—'} hint={stt ? `로드 ${val(stt.load_ms, ' ms')}, 워밍업 ${val(stt.warmup_ms, ' ms')}` : undefined} />
            </dl>
          </section>

          {/* VAD tuning */}
          {vad && (
            <section className="lab-panel" aria-label="VAD 설정">
              <h2>VAD 설정 (이 세션)</h2>
              <div className="vad-form">
                {VAD_FIELDS.map(([key, label, min, max, step]) => (
                  <label key={key}>
                    <span>{label}</span>
                    <input type="number" min={min} max={max} step={step} value={vad[key]} onChange={(e) => setVadDraft({ ...vad, [key]: Number(e.target.value) })} />
                  </label>
                ))}
              </div>
              <div className="lab-row">
                <button
                  type="button"
                  className="btn btn--small"
                  disabled={!vadDraft}
                  onClick={() => {
                    if (vadDraft) v.applyVad(vadDraft)
                    setVadDraft(null)
                  }}
                >
                  적용
                </button>
                <span className="hint">연결 중이면 바로, 아니면 다음 연결부터 적용돼요.</span>
              </div>
            </section>
          )}
        </div>
      </div>

      {/* E. Debug event log */}
      <section className="lab-panel" aria-label="이벤트 로그">
        <h2>E. 이벤트 로그</h2>
        <div className="evlog" ref={logRef}>
          {v.log.length === 0 && <p className="empty">이벤트가 여기에 시간순으로 표시돼요. 음성·전사 원문은 남기지 않고 길이와 수치만 보여 줘요.</p>}
          {v.log.map((e, i) => (
            <div key={i} className={`evlog__row evlog__row--${e.level}`}>
              <span className="evlog__time">{e.at}</span>
              <span className="evlog__type">{e.type}</span>
              <span className="evlog__ids">
                {e.sessionId ?? ''}
                {e.utteranceId ? ` ${e.utteranceId}` : ''}
              </span>
              <span className="evlog__detail">{e.detail}</span>
            </div>
          ))}
        </div>
      </section>
    </div>
  )
}
