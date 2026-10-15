// Live Voice Lab: automatic speaker detection status (who is talking, detected speakers, activity, latency).

import type { useLiveVoice } from '../hooks/useLiveVoice'
import { spkClass, val } from './labFormat'
import { Metric } from './labUi'

interface Props {
  v: ReturnType<typeof useLiveVoice>
  connected: boolean
  diarOnSession: boolean
  unknownCount: number
}

export function SpeakerPanel({ v, connected, diarOnSession, unknownCount }: Props) {
  const d = (v.server.diar ?? null) as Record<string, unknown> | null
  const activity = (d?.activity ?? {}) as Record<string, number>
  const ds = v.status?.diarization
  return (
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
  )
}
