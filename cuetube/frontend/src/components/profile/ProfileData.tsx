// 프로필 → 데이터·분석: Takeout upload (main input), YouTube account (extra), sources, analysis stages.

import type { ChangeEvent } from 'react'
import { AnalysisPanel } from './AnalysisPanel'
import { AnalysisModelChoice } from './AnalysisModelChoice'
import { YouTubeConnect } from './YouTubeConnect'
import type { TakeoutSummary, UserModelState } from '../../api/client'
import { coverageText } from '../../usermodel/view'
import { bi, koOf } from '../../i18n'
import { B, Tx } from '../Tx'
import { analysing, formatDate, enOf, type Ops, type Ask } from './profileShared'

const EXCLUDED_LABEL: Record<string, string> = { ad: bi('광고', 'ads'), out_of_range: bi('분석 기간 밖', 'outside the period'), unavailable: bi('삭제·비공개 영상', 'deleted / private videos') }

function TakeoutStatus({ t }: { t: TakeoutSummary }) {
  const excluded = (pick: (s: string) => string) => Object.entries(t.excluded).map(([k, n]) => `${EXCLUDED_LABEL[k] ? pick(EXCLUDED_LABEL[k]) : k} ${n}`).join(', ')
  const products = `YouTube ${(t.kept_by_product.youtube ?? 0).toLocaleString()}, YouTube Music ${(t.kept_by_product.youtube_music ?? 0).toLocaleString()}`
  const coverage = t.coverage_warnings.map(coverageText)
  return (
    <div className="pf-takeout">
      <dl className="pf-facts">
        <dt><B ko="올린 시각" en="Uploaded" /></dt><dd>{new Date(t.uploaded_at).toLocaleString('ko-KR', { hour12: false })}</dd>
        <dt><B ko="읽은 기록" en="Records read" /></dt><dd><Tx inline>{bi(
          `${t.parsed.toLocaleString()}개${t.failed > 0 ? ` (읽지 못함 ${t.failed})` : ''} · 파일 범위 ${formatDate(t.earliest)} ~ ${formatDate(t.latest)}`,
          `${t.parsed.toLocaleString()}${t.failed > 0 ? ` (${t.failed} unreadable)` : ''} · file covers ${formatDate(t.earliest)} – ${formatDate(t.latest)}`)}</Tx></dd>
        <dt><B ko="분석에 쓰는 기록" en="Records analysed" /></dt><dd><Tx inline>{bi(
          `${t.kept.toLocaleString()}개 — ${products}${excluded(koOf) && ` · 제외 ${excluded(koOf)}`}`,
          `${t.kept.toLocaleString()} — ${products}${excluded(enOf) && ` · excluded ${excluded(enOf)}`}`)}</Tx></dd>
      </dl>
      {coverage.length > 0 && <p className="pf-alert pf-alert--soft"><Tx>{bi(
        `기록이 분석 기간을 다 덮지 않아요 — ${coverage.map(koOf).join(' · ')}`,
        `The history doesn't cover the whole analysis period — ${coverage.map(enOf).join(' · ')}`)}</Tx></p>}
    </div>
  )
}

export function DataView({ state, ops, ask }: { state: UserModelState; ops: Ops; ask: Ask }) {
  const running = analysing(ops)
  const anyBuilding = running || !!ops.jobState?.building_slot || state.profiles.some((p) => p.building)
  const lock = ops.busy || anyBuilding || !!state.live_conversation
  const onFile = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (file) void ops.uploadTakeout(file)
  }
  const model = state.model
  const takeout = state.inputs.takeout
  const slotName = state.profiles.find((p) => p.id === state.active_id)?.name
  const name = slotName ?? '이 프로필'
  const nameEn = slotName ?? 'this profile'
  const job = ops.job ?? state.job
  return (
    <div className="pf-data">
      <div className="pf-data__main">
        <AnalysisPanel state={state} job={job} jobState={ops.jobState} link={ops.link} busy={ops.busy}
          onCancel={() => void ask({
            title: bi('분석을 취소할까요?', 'Cancel the analysis?'), confirm: bi('분석 취소', 'Cancel analysis'),
            body: <Tx>{bi('진행 중인 모델 호출을 끊고 분석을 멈춰요.', 'Stops the model call in progress and halts the analysis.')}</Tx>,
            removes: [bi('이번 분석의 남은 진행', 'The rest of this analysis')],
            keeps: [model ? bi(`지금 프로필 v${model.revision} (그대로 대화 추천에 쓰여요)`, `Current profile v${model.revision} (still used for suggestions)`) : bi('저장된 기록', 'Saved records'),
              bi('지금까지 받은 모델 답 (다시 분석하면 다시 써요)', 'Model answers received so far (reused on the next analysis)')],
          }).then((ok) => ok && void ops.cancelBuild())}
          onRebuild={() => void ask({
            title: model ? bi('다시 분석할까요?', 'Analyse again?') : bi('분석을 시작할까요?', 'Start the analysis?'),
            confirm: model ? bi('다시 분석', 'Analyse again') : bi('분석 시작', 'Start analysis'),
            body: <Tx>{state.engine.external
              ? bi(`Claude(${state.engine.model ?? '—'})가 저장된 시청 기록${state.inputs.account_records ? '과 계정 기록' : ''}을 읽고 관심사를 찾아요. 영상 제목·채널 이름이 Anthropic으로 전송되고 비용이 들어요. 창을 닫아도 계속돼요.`,
                `Claude (${state.engine.model ?? '—'}) reads the saved watch history${state.inputs.account_records ? ' and account records' : ''} and finds interests. Video titles and channel names are sent to Anthropic, and it costs money. It continues if you close the window.`)
              : bi(`서버의 로컬 모델(${state.engine.model ?? '—'})이 저장된 시청 기록${state.inputs.account_records ? '과 계정 기록' : ''}을 읽고 관심사를 찾아요. 이 서버에서는 수십 분 걸릴 수 있고, 창을 닫아도 계속돼요.`,
                `The server's local model (${state.engine.model ?? '—'}) reads the saved watch history${state.inputs.account_records ? ' and account records' : ''} and finds interests. On this server it can take tens of minutes, and it continues if you close the window.`)}</Tx>,
            keeps: model ? [bi(`지금 프로필 v${model.revision} (새 분석이 끝날 때까지 쓰이고, 버전 기록에 남아요)`, `Current profile v${model.revision} (used until the new analysis ends, kept in Versions)`),
              bi('내 답·이름 수정·삭제한 관심사', 'Answers, renames and deleted interests')] : undefined,
          }).then((ok) => ok && void ops.rebuild())} />

        <section className="pf-sect" aria-labelledby="src-title">
          <h3 id="src-title"><B ko="분석하는 데이터" en="Data analysed" /></h3>
          <AnalysisModelChoice disabled={running} onChanged={() => void ops.refresh()} />
          <div className="pf-src">
            <div className="pf-src__head">
              <b><B ko="Google Takeout 시청 기록" en="Google Takeout watch history" /></b>
              <span className="pf-muted"><B ko="분석 기간" en="Analysis period" inline /> {state.engine.period ? `${state.engine.period[0]} ~ ${state.engine.period[1]}` : '—'}</span>
            </div>
            <p className="pf-muted"><B ko="YouTube API로는 시청 기록을 읽을 수 없어서, 본인이 Google Takeout에서 내려받은 시청 기록을 써요. 올린 파일은 읽은 직후 지우고, 분석 기간 안의 영상·채널·날짜만 저장해요." en="The YouTube API can't read watch history, so we use the watch history each person downloads from Google Takeout. The uploaded file is deleted right after reading; only videos, channels and dates inside the analysis period are kept." /></p>
            {takeout ? <TakeoutStatus t={takeout} /> : <p className="pf-muted"><B ko="아직 올린 시청 기록이 없어요." en="No watch history uploaded yet." /></p>}
            <div className="pf-actions">
              <label className={`btn ${takeout ? '' : 'btn--primary'} pf-upload ${lock ? 'is-disabled' : ''}`}>
                {takeout ? <B ko="새 파일로 바꾸기" en="Replace with a new file" /> : <B ko="Takeout 파일 올리기" en="Upload Takeout file" />}
                <input type="file" accept=".zip,.html,application/zip,text/html" onChange={onFile} disabled={lock} hidden />
              </label>
              <TakeoutGuide period={state.engine.period} />
            </div>
            {ops.busy && !running && <p className="pf-muted" role="status"><B ko="올리는 중… 파일을 읽고 분석 기간의 기록만 저장해요. 올린 뒤 분석이 바로 시작돼요." en="Uploading… The file is read and only records in the analysis period are kept. The analysis starts right after." /></p>}
          </div>
          <div className="pf-src">
            <div className="pf-src__head"><b><B ko="YouTube 계정 연결" en="YouTube account" /></b><span className="pf-muted"><B ko="선택 · 읽기 전용" en="Optional · read only" /></span></div>
            <YouTubeConnect slotId={state.active_id} returnTo="#operator/profile" />
            {state.inputs.account_records > 0 && <p className="pf-muted"><Tx>{bi(`계정에서 읽은 기록 ${state.inputs.account_records}개가 같은 분석에 함께 쓰여요.`, `${state.inputs.account_records} records read from the account are used in the same analysis.`)}</Tx></p>}
          </div>
        </section>
      </div>

      <aside className="pf-sect pf-privacy" aria-labelledby="priv-title">
        <h3 id="priv-title"><B ko="데이터와 개인정보" en="Data & privacy" /></h3>
        <ul className="pf-stored">
          <li><B ko={<><b>시청 기록</b> 분석 기간 안의 영상·채널·날짜만 이 서버에 저장해요. 올린 원본 파일은 바로 지워요.</>}
            en="Watch history: only videos, channels and dates inside the analysis period are stored on this server. The uploaded file is deleted at once." /></li>
          <li><B ko={<><b>관심사와 근거</b> 이 운영자 화면에서만 보여요. 숨기거나 ‘아니에요’로 답한 관심사는 추천에 쓰지 않아요.</>}
            en="Interests and evidence: shown only on this operator screen. Hidden interests and ones answered ‘Not me’ are not used for suggestions." /></li>
          <li><B ko={<><b>두 사람이 보는 휴대폰</b> 추천 주제와 그 이유(연결된 관심사 이름, 대화 문장)만 보여요. 관심사 목록과 시청 기록은 보이지 않아요.</>}
            en="The two people's phones: show only suggested topics and why (linked interest names, conversation lines). Interest lists and watch history are not shown." /></li>
          <li><B ko={<><b>YouTube 계정</b> 읽기 전용 권한(youtube.readonly)만 써요. 토큰은 이 서버의 비공개 파일에 있어요.</>}
            en="YouTube account: read-only permission (youtube.readonly) only. The token is in a private file on this server." /></li>
          <li><B ko={<><b>대화</b> 전사와 추천은 서버의 세션 기록에 남고, 음성 원본은 저장하지 않아요.</>}
            en="Conversation: transcripts and suggestions stay in the server's session history; raw audio is never stored." /></li>
        </ul>
        <h4><B ko="지우기" en="Delete" /></h4>
        <ul className="pf-deletes">
          <li>
            <div><b><B ko="시청 기록 삭제" en="Delete watch history" /></b><span><Tx>{bi(`저장된 시청 기록${takeout ? ` ${takeout.kept.toLocaleString()}개` : ''}과 모델 답 저장분을 지워요. 관심사와 내 답은 남아요.`,
              `Deletes the saved watch history${takeout ? ` (${takeout.kept.toLocaleString()} records)` : ''} and the saved model answers. Interests and answers stay.`)}</Tx></span></div>
            <button type="button" className="btn btn--small btn--danger" disabled={ops.busy || !takeout}
              onClick={() => void ask({
                title: bi('시청 기록을 삭제할까요?', 'Delete the watch history?'), confirm: bi('시청 기록 삭제', 'Delete watch history'), danger: true,
                removes: [bi('서버에 저장된 분석 기간의 시청 기록', 'The watch history for the analysis period stored on the server'), bi('모델 답 저장분(다음 분석은 처음부터)', 'Saved model answers (the next analysis starts from scratch)')],
                keeps: [bi('관심사, 근거 요약, 내 답', 'Interests, evidence summaries, answers'), bi('버전 기록', 'Version history'), bi('YouTube 계정 연결', 'YouTube account connection')],
                body: running ? <Tx>{bi('진행 중인 분석도 멈춰요.', 'The running analysis stops too.')}</Tx> : undefined,
              }).then((ok) => ok && void ops.deleteTakeout())}><B ko="삭제" en="Delete" /></button>
          </li>
          <li>
            <div><b><B ko="YouTube 연결 해제" en="Disconnect YouTube" /></b><span><B ko="위 ‘YouTube 계정 연결’에서 해요. 서버의 토큰을 지우고 Google에 권한 취소를 요청하며, Google의 답(취소됨 / 이미 만료 / 실패)을 따로 알려 드려요." en="Done under ‘YouTube account’ above. The server's token is deleted and Google is asked to revoke the permission; Google's answer (revoked / already expired / failed) is shown separately." /></span></div>
          </li>
          <li>
            <div><b><B ko="관심사 데이터 삭제" en="Delete interest data" /></b><span><Tx>{bi(`‘${name}’의 관심사·버전·시청 기록·계정 기록을 모두 지워요. 프로필 이름은 남아요.`, `Deletes all interests, versions, watch history and account records of ‘${nameEn}’. The profile name stays.`)}</Tx></span></div>
            <button type="button" className="btn btn--small btn--danger" disabled={ops.busy || (!model && !takeout && !state.inputs.account_records)}
              onClick={() => void ask({
                title: bi(`‘${name}’의 데이터를 삭제할까요?`, `Delete the data of ‘${nameEn}’?`), confirm: bi('데이터 삭제', 'Delete data'), danger: true,
                removes: [bi('관심사와 근거, 내 답', 'Interests, evidence and answers'), bi('모든 버전 기록', 'All version history'), bi('저장된 시청 기록과 계정 기록', 'Saved watch history and account records'), bi('모델 답 저장분, 관심사 지도 배치', 'Saved model answers, interest map layout')],
                keeps: [bi('프로필 이름', 'Profile name'), bi('YouTube 계정 연결 (따로 해제)', 'YouTube account connection (disconnect separately)'), bi('지난 대화 기록', 'Past conversation history')],
              }).then((ok) => ok && void ops.deleteData())}><B ko="삭제" en="Delete" /></button>
          </li>
          {state.active_id && (
            <li>
              <div><b><B ko="프로필 삭제" en="Delete profile" /></b><span><B ko="프로필과 그 데이터를 모두 지우고, 연결된 YouTube 권한 취소를 Google에 요청해요." en="Deletes the profile and all its data, and asks Google to revoke the connected YouTube permission." /></span></div>
              <button type="button" className="btn btn--small btn--danger" disabled={ops.busy}
                onClick={() => void ask({
                  title: bi(`‘${name}’ 프로필을 삭제할까요?`, `Delete the profile ‘${nameEn}’?`), confirm: bi('프로필 삭제', 'Delete profile'), danger: true,
                  removes: [bi('프로필과 그 모든 데이터', 'The profile and all its data'), bi('이 서버의 YouTube 토큰 (Google 권한 취소도 요청)', "This server's YouTube token (Google is asked to revoke too)")],
                  keeps: [bi('지난 대화 기록 (기록 탭에서 따로 삭제)', 'Past conversation history (delete it in the History tab)'), bi('다른 프로필', 'Other profiles')],
                }).then((ok) => ok && void ops.deleteSlot(state.active_id!))}><B ko="삭제" en="Delete" /></button>
            </li>
          )}
          <li>
            <div><b><B ko="대화 기록 삭제" en="Delete conversation history" /></b><span><B ko="기록 탭에서 세션마다 지워요 (전사, 추천, 그 세션의 휴대폰 연결)." en="Done per session in the History tab (transcript, suggestions, that session's phone links)." /></span></div>
            <a className="btn btn--small" href="#operator/history"><B ko="기록 탭" en="History tab" /></a>
          </li>
        </ul>
      </aside>
    </div>
  )
}

function TakeoutGuide({ period }: { period: string[] | null }) {
  const range = period ? `${period[0]} ~ ${period[1]}` : ''
  return (
    <details className="pf-guide">
      <summary><B ko="파일 받는 방법" en="How to get the file" inline /></summary>
      <ol>
        <li><B ko={<><b>takeout.google.com</b>에 본인 계정으로 로그인 (분석 기간 {range}에 쓴 계정, 시청 기록 ‘사용’ 상태).</>}
          en={`Sign in to takeout.google.com with your own account (the one used during the analysis period ${range}, with watch history turned on).`} /></li>
        <li><B ko={<><b>모두 선택 해제</b> → <b>YouTube 및 YouTube Music</b>만 체크 → <b>포함된 모든 YouTube 데이터</b>에서 <b>기록</b>만 → 형식 <b>HTML</b>.</>}
          en="Deselect all → check only YouTube and YouTube Music → in All YouTube data included, keep only history → format HTML." /></li>
        <li><B ko={<><b>내보내기 생성</b>(이메일 링크, 1회, .zip) — 몇 분~몇 시간.</>} en="Create export (email link, once, .zip) — takes minutes to hours." /></li>
        <li><B ko={<>zip을 <b>풀지 말고</b> 올려요. 풀렸다면 <code>시청 기록.html</code> / <code>watch-history.html</code>.</>}
          en="Upload the zip without unzipping it. If it was unzipped, upload 시청 기록.html / watch-history.html." /></li>
      </ol>
    </details>
  )
}
