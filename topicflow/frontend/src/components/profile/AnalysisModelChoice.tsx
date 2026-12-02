import { useEffect, useState } from 'react'
import { api, errorMessage, type LlmStatus } from '../../api/client'
import { B, Tx } from '../Tx'
import { bi, plain, serverText } from '../../i18n'

const usd = (x: number | undefined, digits: number) => `$${(x ?? 0).toFixed(digits)}`

/** Which model the interest-profile analysis uses (backend llm_router profile_choice): local by default; Claude only
 *  when chosen here. Separate from the suggestion model. A build reads the choice when it starts. */
export function AnalysisModelChoice({ disabled = false, onChanged }: { disabled?: boolean; onChanged?: () => void }) {
  const [st, setSt] = useState<LlmStatus | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    let live = true
    api.llmStatus().then((x) => { if (live) setSt(x) }).catch(() => undefined)
    return () => { live = false }
  }, [])
  if (!st?.routed) return null
  const chosen = st.profile_choice ?? 'local'
  const pick = async (choice: string) => {
    setBusy(true)
    setErr(null)
    try {
      setSt(await api.setProfileLlm(choice))
      onChanged?.()
    } catch (e) {
      setErr(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const current = st.choices.find((c) => c.id === chosen)
  return (
    <div className="pf-src llm-choice">
      <div className="pf-src__head"><b><B ko="분석 모델" en="Analysis model" /></b><span className="pf-muted"><B ko="다음 분석부터 적용" en="Applies from the next analysis" /></span></div>
      <div className="seg" role="radiogroup" aria-label={plain(bi('프로필 분석 모델 선택', 'Profile analysis model'))}>
        {st.choices.map((c) => (
          <button key={c.id} type="button" role="radio" aria-checked={c.id === chosen} className={c.id === chosen ? 'is-on' : ''}
            disabled={busy || disabled || !c.available}
            title={c.external ? plain(bi(`100만 토큰당 입력 ${usd(c.price_in, 2)} · 출력 ${usd(c.price_out, 2)}`, `${usd(c.price_in, 2)} in · ${usd(c.price_out, 2)} out per 1M tokens`)) : undefined}
            onClick={() => void pick(c.id)}>{c.label}</button>
        ))}
      </div>
      {current?.external
        ? <p className="pf-muted" role="note"><B ko="이 모델을 고르면 분석할 때 시청 기록의 영상 제목·채널 이름과 계정 기록이 Anthropic으로 전송돼요. 두 사람에게 알리고 동의를 받은 뒤 쓰세요. 비용은 추천과 같은 하루 한도에서 나가고, 한도에 닿으면 분석이 멈춰요(완성된 프로필은 그대로)."
          en="With this model, the analysis sends watch-history video titles, channel names and account records to Anthropic. Tell both people and get their consent first. Cost comes out of the same daily limit as suggestions; at the limit the analysis stops (the finished profile stays)." /></p>
        : <p className="pf-muted"><B ko="로컬 모델은 이 서버에서만 분석해요 (아무것도 밖으로 나가지 않음)." en="The local model analyses on this server only (nothing leaves it)." /></p>}
      {st.claude_configured
        ? <p className="pf-muted"><Tx>{bi(`오늘 Claude 사용 ${usd(st.spent_today_usd, 3)} / 한도 ${usd(st.budget_usd, 2)}`, `Claude today ${usd(st.spent_today_usd, 3)} of ${usd(st.budget_usd, 2)}`)}</Tx></p>
        : <p className="pf-muted"><B ko="Claude를 쓰려면 서버 backend/.env에 TOPICFLOW_CLAUDE_API_KEY를 넣고 재시작하세요." en="To use Claude, set TOPICFLOW_CLAUDE_API_KEY in backend/.env and restart." /></p>}
      {err && <p className="pf-muted" role="alert"><Tx>{serverText(err)}</Tx></p>}
    </div>
  )
}
