# TopicFlow

한국어 멀티턴 대화를 실시간으로 분석해 **다음에 이야기하기 좋은 주제 1~3개**를 제안하는 모바일 웹앱 MVP (HCI Term Project 프로토타입).

- 두 사람(A/B)의 대화를 한 대의 휴대폰에서 텍스트로 입력
- 발화가 추가될 때마다 로컬 Ollama LLM이 대화 맥락을 분석해 추천 갱신
- 추천 유형: **심화(deepening) / 연결(bridging) / 전환(transition)**
- **Live Voice Lab:** 노트북 마이크 → WebSocket → 서버 GPU의 로컬 음성 인식(faster-whisper)으로 실시간 전사 (아래 [Live Voice](#live-voice-lab) 참고)
- 외부 API 없음. 채팅 대화는 서버 메모리에만 저장되며 재시작 시 사라짐. 음성은 확정 전사만 로컬 SQLite에 저장(원본 음성은 저장하지 않음)

```
A: 요즘 주말에는 주로 뭐 하세요?
B: 저는 최근에 러닝을 시작했어요.
A: 오 저도 러닝 좋아해요. 어디서 뛰세요?
B: 주로 강변에서 뛰는데 여행 가서도 뛰어보고 싶어요.
→ 지금 이야기: 러닝과 여행
   [연결] 여행 러닝   [심화] 강변 러닝 팁   [전환] 러닝 후기 공유
```
(실제 모델 출력 예시. LLM 출력은 매번 조금씩 달라짐)

---

## 구조

```
topicflow/
├── .env.example               # 설정값 문서 (복사해서 backend/.env 로 사용, 커밋 금지)
├── backend/                   # FastAPI (Python 3.11)
│   ├── app/
│   │   ├── __main__.py        # 실행 진입점: python -m app (127.0.0.1 바인딩, access log 끔)
│   │   ├── main.py            # HTTP 라우트, 요청 크기 제한, CORS, 오류 매핑
│   │   ├── config.py          # 환경변수 설정
│   │   ├── schemas.py         # API Pydantic 스키마
│   │   ├── session_store.py   # SessionStore: 메모리 세션, 개수 상한, TTL 만료
│   │   ├── conversation_service.py  # ConversationService: 발화 처리 (입력 경로 무관)
│   │   ├── recommender.py     # TopicRecommendationService: 프롬프트, 검증, 필터링, 메트릭 로그
│   │   ├── ollama_client.py   # OllamaClient: /api/chat structured output, timeout, 동시성 제한
│   │   └── voice/             # Live Voice: 오디오 → VAD → STT → 이벤트
│   │       ├── protocol.py    # WebSocket 프로토콜 v1, UtteranceEvent (cue engine용 공통 스키마)
│   │       ├── routes.py      # /api/voice/ws (WebSocket), /api/voice/status
│   │       ├── session.py     # 연결 1개 = 세션 1개: 프레임 검증, 제한된 버퍼, partial/final 처리, 지표
│   │       ├── vad.py         # Silero VAD(ONNX, 스트리밍) + 발화 분할 상태 기계
│   │       ├── stt.py         # faster-whisper 엔진 (모델 1회 로드, 재사용)
│   │       ├── scheduler.py   # GPU 작업 직렬화: final 우선, partial 병합·폐기
│   │       ├── store.py       # SQLite: 세션·확정 전사·설정·지표·오류 (원본 음성 없음)
│   │       ├── bus.py         # on_final_utterance 구독 인터페이스
│   │       ├── service.py     # 엔진·스케줄러·저장소·세션 목록
│   │       └── diagnose.py    # 브라우저 없이 GPU 음성 인식 점검: python -m app.voice.diagnose
│   ├── tests/                 # 단위 테스트(mock) + 통합 테스트(-m integration: Ollama, GPU STT)
│   ├── requirements.txt       # 직접 의존성 (버전 고정)
│   ├── requirements.lock      # 전체 의존성 lock (pip freeze)
│   ├── requirements-cuda.txt  # (GPU 서버) CUDA 12 cuBLAS/cuDNN pip 휠
│   └── requirements-dev.txt   # pytest, pip-audit
├── frontend/                  # React 19 + Vite + TypeScript
│   ├── src/
│   │   ├── api/client.ts      # 백엔드 API 타입/클라이언트
│   │   ├── hooks/useConversation.ts  # 세션/발화/추천 상태 로직 (UI와 분리)
│   │   ├── hooks/useLiveVoice.ts     # Live Voice: 연결·마이크·전사·지표·이벤트 로그
│   │   ├── audio/             # pcm.ts(리샘플러·PCM16·청크), pcmCapture.worklet.ts(AudioWorklet), micCapture.ts
│   │   ├── voice/liveVoiceClient.ts  # WebSocket 프로토콜 클라이언트 (seq 헤더, backpressure)
│   │   └── components/        # Header, ConversationView, TopicPanel, TurnInput, DebugPanel, LiveVoiceLab
│   └── tests/                 # node --test (리샘플링, PCM, 마이크 수명주기, WebSocket 클라이언트)
├── scripts/ui_smoke.py        # (선택) Playwright 브라우저 스모크 테스트
└── scripts/fetch_voice_fixtures.py  # STT 통합 테스트용 공개 음성(ko/en) 내려받기 (git 제외 폴더)
```

## 모델

`qwen2.5:7b-instruct` (Q4_K_M) — 서버에 이미 설치된 유일한 모델이며 다음 이유로 적합합니다.

- Qwen2.5는 한국어 이해/생성이 가능한 다국어 instruct 모델이고, JSON 출력 지시를 잘 따름
- 7B 규모라 단일 GPU에서 실시간에 가까운 응답이 가능
- Ollama `format`(JSON Schema) 기반 structured output과 함께 사용

> **참고 (성능):** 이 서버의 시스템 Ollama 서비스는 `CUDA_VISIBLE_DEVICES=0`으로 고정되어 있고, GPU0이 다른 작업으로 거의 가득 차 있어 모델 대부분이 CPU에서 실행됩니다(VRAM 1.6GB / 5.4GB). 그 결과 추천 1회에 **약 6~9초**가 걸립니다. 기존 서비스 설정은 변경하지 않았습니다. 아래 "알려진 제한사항" 참고.

---

## 설치

사전 조건: Python 3.11+, Node.js 20+, 로컬 Ollama (`127.0.0.1:11434`)에 `qwen2.5:7b-instruct` 설치.

```bash
cd ~/projects/termproj/topicflow

# Backend
python3 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements.lock -r backend/requirements-dev.txt
# GPU 서버에서 Live Voice를 쓸 때 (시스템 CUDA 툴킷/cuDNN이 없어도 됨, NVIDIA 드라이버만 필요)
backend/.venv/bin/pip install -r backend/requirements-cuda.txt

# Frontend
cd frontend && npm ci && cd ..

# (선택) 설정 변경이 필요할 때만
cp .env.example backend/.env
```

## 실행

터미널 두 개를 사용합니다.

```bash
# 터미널 1 — Backend (http://127.0.0.1:8000)
cd ~/projects/termproj/topicflow/backend
.venv/bin/python -m app
```

```bash
# 터미널 2 — Frontend 개발 서버 (http://127.0.0.1:5173, /api 는 8000으로 프록시)
cd ~/projects/termproj/topicflow/frontend
npm run dev
```

상태 확인:

```bash
curl -s http://127.0.0.1:8000/api/health
# {"status":"ok","llm":"ok","model":"qwen2.5:7b-instruct","debug":true,"voice":true,...}
```

**포트 하나로 쓰기:** `cd frontend && npm run build` 후 백엔드만 실행하면 빌드된 웹앱도 `http://127.0.0.1:8000/`에서 함께 제공됩니다(`/api`가 항상 우선). SSH 터널도 8000 하나면 됩니다.

## 접속

### PC 브라우저

서버가 원격 머신이면, **내 PC에서** SSH 로컬 포트 포워딩 후 브라우저로 접속합니다.

```bash
ssh -N -L 5173:127.0.0.1:5173 <user>@<server>
```

→ http://localhost:5173 (서버에서 직접 브라우저를 쓰면 http://127.0.0.1:5173)

### 실제 휴대폰

모든 서버는 `127.0.0.1`에만 바인딩되어 있어 휴대폰에서 직접 접근할 수 없습니다(의도된 설정). 다음 중 하나를 사용하세요.

**방법 1 — 휴대폰 SSH 앱의 포트 포워딩 (권장, 추가 설치 없음)**

1. 휴대폰에 SSH 클라이언트 설치 (iOS/Android: Termius 등)
2. 서버 SSH 접속 정보를 등록하고 **Port Forwarding → Local** 규칙 추가
   - Local port `5173` → Destination `127.0.0.1:5173`
3. 포워딩을 켠 채로 휴대폰 브라우저에서 `http://localhost:5173` 접속

SSH 인증이 접근 제어 역할을 하고, 트래픽은 SSH로 암호화됩니다. `localhost`는 브라우저가 secure context로 취급하므로, 추후 마이크(음성 입력) API도 이 방식으로 사용할 수 있습니다.

**방법 2 — 비공개 HTTPS (예: Tailscale Serve)**

내 기기만 속한 사설 네트워크(tailnet) 안에서만 HTTPS로 공개하는 방식입니다. 서버와 휴대폰 모두 Tailscale 설치·로그인이 필요하며, 이 프로젝트에서는 **설정하지 않았습니다**.

```bash
# 서버에서 (tailnet 내부에만 노출, 공개 인터넷 노출 아님)
tailscale serve --bg 5173
```

- Vite는 알 수 없는 Host 헤더를 차단하므로 `frontend/vite.config.ts`의 `server.allowedHosts`에 `<machine>.<tailnet>.ts.net`을 추가해야 합니다.
- `tailscale funnel`(공개 인터넷 노출)은 **사용하지 마세요.** 인증이 없는 API가 인터넷에 노출됩니다.

**하지 말아야 할 것:** `TOPICFLOW_HOST=0.0.0.0`, `vite --host`, 공유기 포트포워딩, ngrok 등 공개 터널. 이 MVP에는 사용자 인증이 없으며 `session_id`는 인증 수단이 아닙니다.

---

## 사용법

1. 하단에서 발화자 **A/B**를 고르고 발화를 입력 → Enter 또는 **전송** (전송 후 발화자가 자동으로 바뀜)
2. 추천 패널에 "지금 이야기"(현재 주제)와 추천 카드 최대 3개가 표시됨
3. 대화가 1턴뿐이거나 인사만 오간 경우에는 추천하지 않음
4. **새 대화**: 현재 세션을 서버에서 삭제하고 새로 시작
5. **디버그** (서버 `TOPICFLOW_DEBUG=true`일 때만 버튼 노출, 기본 닫힘): 현재 주제, 추천 유형·근거(reason), 모델 지연시간, 컨텍스트 턴 수, request_id

## API

| Method | Path | 설명 |
|---|---|---|
| `GET` | `/api/health` | 서버/LLM 상태, 입력 제한값 |
| `POST` | `/api/sessions` | 세션 생성 (201) |
| `GET` | `/api/sessions/{id}` | 대화 + 추천 조회 |
| `POST` | `/api/sessions/{id}/turns` | 발화 추가 + 추천 실행. body: `{"speaker":"A","text":"...","source":"text"}` |
| `POST` | `/api/sessions/{id}/reset` | 세션 유지, 대화 초기화 |
| `DELETE` | `/api/sessions/{id}` | 세션 삭제 (204) |

디버그 모드에서는 `http://127.0.0.1:8000/api/docs`에서 OpenAPI 문서를 볼 수 있습니다.

LLM 실패(연결 실패, 타임아웃, 잘못된 출력) 시에도 발화 추가는 `200`으로 성공하고 발화는 저장됩니다. 이때 `recommendation.status="error"`, `error_type`, 사용자용 `message`가 반환되며 이전 추천은 유지됩니다.

## 추천 엔진 동작

- **컨텍스트:** 최근 12개 발화(`CONTEXT_WINDOW_TURNS`) + 최대 4,000자 예산. 이전 대화의 핵심 관심사(`interests`, 최대 12개)와 이미 추천한 주제(최근 15개)를 메타데이터로 함께 전달 → 전체 로그를 무제한으로 보내지 않음
- **프롬프트/데이터 분리:** 지침은 system 메시지에만. 대화는 `<conversation_data>` 안에 발화별 JSON으로 넣고 `<`, `>`는 전각 문자로 치환해 구분자 위조를 막음. 데이터 속 명령은 따르지 않도록 지시
- **Structured output:** Pydantic 모델(`interests → current_topic → should_suggest → suggestions[≤3]`)의 JSON Schema를 Ollama `format`으로 전달, 응답은 Pydantic으로 검증. 실패 시 1회 재시도(`OLLAMA_MAX_RETRIES`)
- **후처리 필터:** 최대 4어절·20자, 한자/가나 혼입 제거(Qwen 특성), 어순만 다른 중복 제거, 현재 주제와 동일한 추천 제거, 같은 주제는 세션당 최대 3회까지만 노출
- **짧은 문맥:** 발화 1개면 LLM을 호출하지 않음. 인사만 있으면 모델이 `should_suggest=false` 반환

## 테스트

```bash
cd ~/projects/termproj/topicflow/backend

# 단위 테스트 (Ollama mock, 수 초 이내)
.venv/bin/python -m pytest

# 실제 Ollama 모델 통합 테스트 (약 1.5분, -s 로 추천 결과 출력)
.venv/bin/python -m pytest -m integration -s tests/test_integration_ollama.py

# 실제 GPU 음성 인식 통합 테스트 (공개 음성 내려받기 1회 → WebSocket→VAD→faster-whisper)
.venv/bin/python ../scripts/fetch_voice_fixtures.py
.venv/bin/python -m pytest -m integration -s tests/test_integration_stt.py
.venv/bin/python -m app.voice.diagnose            # 모델별 속도/정확도/GPU 메모리 점검

# 실제 GPU 화자 분리 통합 테스트 (평가 음성 만들기 1회 → 실시간 청크 = NeMo 오프라인 스트리밍 확인 + 한국어 2인 정확도)
.venv-diar/bin/python -I ../scripts/fetch_diar_eval.py
.venv/bin/python -m pytest -m integration -s tests/test_integration_diar.py
.venv/bin/python -m app.voice.diar_eval           # 평가 음성 전체: DER, 발화별 화자 판정, 목소리 유사도

# 프런트엔드 단위 테스트 (Node 내장 테스트 러너, 추가 의존성 없음)
cd ../frontend && npm test && cd ../backend

# 의존성 취약점 점검
.venv/bin/pip-audit -r requirements.lock
cd ../frontend && npm audit && npm run build
```

통합 테스트 시나리오: (1) 러닝+여행 멀티턴, (2) 운동→여행 주제 전환, (3) 짧은 문맥/인사만, (4) 반복 주제, (5) Ollama 중단, (+) 프롬프트 인젝션.
LLM 출력은 비결정적이므로 통합 테스트는 구조와 느슨한 관련성만 검증하며, 품질은 `-s` 출력으로 직접 확인해야 합니다.

브라우저 스모크 테스트(선택): `scripts/ui_smoke.py` 상단 주석 참고.

---

## 보안

| 항목 | 적용 내용 |
|---|---|
| 네트워크 | FastAPI·Vite 모두 `127.0.0.1` 기본 바인딩. Ollama도 기존 설정대로 loopback 전용. 비-loopback 바인딩 시 경고 로그 |
| CORS | `TOPICFLOW_CORS_ORIGINS`에 명시된 Origin만 허용 (`*`는 무시), credentials 미허용 |
| 데이터 | 대화는 메모리에만 저장, 외부 API 전송 없음. 세션 상한 100개, 세션당 200발화, 1시간 비활성 시 만료 |
| 로그 | 대화 텍스트·session_id 미기록. uvicorn access log 끔(경로에 session_id 포함), httpx 로그 WARNING. 메트릭 로그는 `request_id`, 무작위 `trace_id`, 턴 수, 모델명, 지연시간, 추천 개수, error_type만 |
| 입력 검증 | 발화 500자, 요청 본문 16KB(413), speaker A/B, 추가 필드 거부, 제어문자 제거, session_id 형식 검사 |
| 출력 | React 텍스트 렌더링만 사용(`innerHTML`/`eval` 없음). 422/500 응답에 입력값·스택트레이스 미포함. `nosniff`, `no-store`, `no-referrer` 헤더 |
| LLM | 요청 타임아웃 60초, 동시 요청 2개, 프롬프트/데이터 분리, 스키마 검증 + 제한적 재시도 |
| 의존성 | 직접 의존성 버전 고정 + `requirements.lock`, `package-lock.json`. pip-audit / npm audit 결과 **알려진 취약점 0건** (2026-10-13 기준) |
| 비밀값 | `.env`는 `.gitignore`에 포함, `.env.example`만 커밋. 현재 비밀값 자체가 없음 |
| Live Voice | 음성 인식은 서버 GPU에서만(외부 API 없음). WebSocket은 같은 Origin(또는 CORS 허용 Origin)만 허용해 다른 사이트가 연결하지 못함. URL·로그에 자격 증명·음성·전사 원문 없음. 프레임 1초·대기열 5초·세션 4개·세션 2시간 상한. 원본 음성 저장 안 함, 확정 전사만 `backend/data/live_voice.db`(0600, git 제외) |

### 남은 위험 / 제한

- **인증 없음.** 반드시 loopback + SSH 터널 또는 사설 네트워크로만 접근. 외부 공개가 필요해지면 인증 게이트웨이를 먼저 둘 것
- 개발용 Vite 서버를 그대로 사용 중 (프로덕션 정적 빌드 + CSP는 미적용)
- LLM 프롬프트 인젝션은 완화했을 뿐 완전히 막을 수는 없음. 단, 모델 출력은 스키마 검증 후 짧은 텍스트로만 표시되며 실행되지 않음
- 요청 속도 제한(rate limit)은 없음. 동시 LLM 요청 수 제한과 세션/발화 상한으로 대체
- `TOPICFLOW_DEBUG=true`가 기본값(개발용). 일반 사용 시 `false`로 두면 reason·지연시간·OpenAPI 문서가 응답에서 제거됨
- Live Voice WebSocket도 인증이 없습니다(이 브랜치의 다른 API와 같은 정책). YouTube 개인화 브랜치의 `TOPICFLOW_ACCESS_TOKEN`과 합칠 때는 토큰을 URL이 아닌 `session.start` 메시지로 검사하도록 맞춰야 합니다

## 알려진 제한사항

- **추천 지연 6~9초:** 위 GPU 배치 문제 때문. 추천 생성 중에도 다음 발화를 입력할 수 있지만, 전송은 이전 요청이 끝날 때까지 막힘
- 7B 모델 품질 한계: bridging이 억지스럽거나, 주제 전환 직후 `current_topic`이 한 턴 늦게 바뀌는 경우가 있음
- 서버 재시작 시 모든 대화 삭제 (의도된 동작). 브라우저 탭을 새로고침하면 같은 세션을 이어서 불러옴(sessionStorage)
- 한국어 IME Enter 처리는 `isComposing`/`keyCode 229` 기반이며 headless 브라우저로 시뮬레이션만 검증함. 실제 iOS/Android 키보드에서는 아직 미검증
- **Live Voice: 실제 마이크·Chrome 캡처는 미검증.** 서버 쪽(실서버 + 실시간 WebSocket + GPU 인식)과 브라우저 오디오 코드(리샘플링·마이크 수명주기, Node 단위 테스트)는 검증했지만, 이 서버에는 헤드리스 Chrome용 시스템 라이브러리가 없어 브라우저 안의 AudioWorklet 실행은 확인하지 못함 → 위 수동 확인 절차로 확인 필요
- 화자는 자동으로 A/B를 붙이지만(아래 "자동 화자 구분"), 겹쳐 말하거나 빠르게 주고받으면 한 발화에 두 사람이 섞이고 이 경우 `unknown`으로 표시됨(텍스트를 화자별로 나누지는 않음)
- partial은 첫 1초 정도에서 부정확할 수 있음(짧은 버퍼를 greedy로 인식). 끝부분 반복은 잘라 내지만 내용이 틀린 partial은 다음 갱신/최종에서 바뀜
- GPU 작업자 1개를 모든 세션이 공유: final이 partial보다 우선이지만 이미 시작된 추론은 멈출 수 없어 final이 최대 partial 1회분(약 0.2 s) 기다릴 수 있음(`queue_ms`로 표시)
- 대화 탭으로 보내기는 추천 생성이 끝날 때까지 기다렸다가 순서대로 보냄(건너뛰지 않음). 화자를 모르는 문장은 보류됨

## Live Voice Lab

노트북 Chrome 마이크 → 서버 GPU 로컬 음성 인식 → 실시간 전사 대시보드. 추천·cue 생성은 하지 않습니다(범위 밖).

```
Chrome: getUserMedia → AudioWorklet(모노, 48k/44.1k → 16k 윈도우드-싱크 리샘플, PCM16, 40 ms 청크)
   │  WebSocket /api/voice/ws  (같은 Origin, [uint32 seq][PCM16] 바이너리 프레임)
FastAPI: 프레임 검증 → 제한된 대기열(5 s) → Silero VAD(32 ms 창, CPU) → 발화 분할
   │  partial: 말하는 중 0.7 s마다 현재 발화 전체를 greedy로 재인식 (임시, 덮어씀)
   │  final:   발화 종료 시 beam 5로 1회 인식 → 정확히 한 번 확정 (SQLite + on_final_utterance)
faster-whisper(large-v3-turbo, float16, GPU 1개 작업자: final 우선, partial 병합/폐기)
   │  이벤트: session.ready, audio.status, vad.speech_start/end, transcript.partial/final/empty, session.error/stopped
Live Voice Lab: 연결/마이크/장치/언어, 실시간 전사(임시=회색 이탤릭), 오디오 상태, 성능 지표, 이벤트 로그, VAD 조정
```

faster-whisper에는 네이티브 스트리밍 디코더가 없습니다. 실시간 표시는 **버퍼링 + 주기적 재인식**으로 만든 것이며, 같은 발화 ID의 partial은 항상 발화 시작부터 다시 인식하므로 겹치는 창 때문에 문장이 중복되지 않습니다. faster-whisper 자체 VAD(`vad_filter`)는 끄고 Silero VAD 한 곳에서만 분할합니다.

### 실행 (서버)

```bash
cd ~/projects/termproj/topicflow
# backend/.env: 비어 있는 GPU를 지정 (nvidia-smi 확인). 이 서버는 GPU 0이 거의 차 있어 1을 사용
#   STT_DEVICE_INDEX=1      STT_MODEL=large-v3-turbo (기본값)
(cd frontend && npm run build)          # 대시보드를 :8000에서 제공
cd backend && .venv/bin/python -m app   # 시작 후 수 초 안에 "stt ready" 로그 (첫 실행은 모델 다운로드)
```

### 노트북에서 열기

```bash
ssh -N -L 8000:127.0.0.1:8000 ayoung-gpu     # 노트북 터미널
```

Chrome에서 **`http://localhost:8000/#voice`** (또는 상단 **Live Voice Lab** 버튼). `localhost`는 보안 컨텍스트라 마이크 권한을 요청할 수 있습니다. `127.0.0.1`로 열어도 되지만, 페이지 주소와 WebSocket 주소가 같은 호스트여야 합니다(같은 Origin 검사).

### 모델 선택 근거 (이 서버, GPU 1, 공개 음성 ko 3개 + en 3개, 5–12초)

| 모델 | final 평균 | partial(greedy) 평균 | CER ko / en | 언어 감지 | VRAM 증가 |
|---|---|---|---|---|---|
| small | 176 ms | 144 ms | 3.7% / 5.3% | 6/6 | ~0.9 GB |
| medium | 324 ms | 275 ms | 2.9% / 4.3% | 6/6 | ~2.2 GB |
| **large-v3-turbo (기본)** | **238 ms** | 225 ms | **2.9% / 4.3%** | 6/6 | ~2.4 GB |

large-v3-turbo가 medium과 같은 정확도에 약 25% 빠릅니다. `STT_MODEL=medium` 등으로 바꿀 수 있습니다. 측정 표본이 작고 깨끗한 낭독 음성이라, 실제 대화(잡음·겹침 발화)에서는 오류율이 더 높을 수 있습니다.

### 실측 지연 (실서버, 실시간 속도 스트리밍, ko→en 한 세션)

- VAD: 32 ms 창당 0.3 ms (CPU) · 프레임 드롭 0
- partial 갱신: 0.7 s 간격, 추론 약 200–230 ms
- 발화 종료 판정 후 final: 213–426 ms (추론 약 210–240 ms + partial이 GPU를 쓰는 중이면 대기 최대 약 190 ms)
- 발화 종료 판정 자체는 무음 `MIN_SILENCE_DURATION_MS`(기본 600 ms) 뒤에 일어나므로, "말을 멈춘 순간 → final 표시"는 대략 0.6 s + 위 값 + 네트워크

### 프로토콜 요약 (v1, 상세: `backend/app/voice/protocol.py`)

- 클라이언트 → 서버: 첫 메시지 `session.start` (언어 auto/ko/en, VAD 오버라이드), 이후 바이너리 프레임, `session.config`, `session.stop`
- 서버 → 클라이언트: 모든 이벤트에 `protocol`, `session_id`, `event_seq`, `server_time`. `*_ms`(접두어 없음)는 **오디오 시간**(수신 샘플 수 기준), `stt_ms`/`queue_ms`/`latency_ms`는 서버 단조 시계, `audio_seq`/`trigger_seq`로 브라우저가 자기 시계로 지연을 잼
- `transcript.partial`은 임시(같은 `utterance_id`에서 `revision`이 큰 것으로 교체), `transcript.final`은 발화당 정확히 한 번

### 다른 모듈에서 확정 발화 받기 (cue engine 준비)

```python
from app.voice.protocol import UtteranceEvent

async def on_final_utterance(event: UtteranceEvent) -> None:  # session_id, utterance_id, text, language,
    ...                                                       # audio_start_ms, audio_end_ms, event_time, source

app.state.voice.bus.subscribe(on_final_utterance)
# 텍스트 채팅 시뮬레이터도 같은 스키마로: bus.publish(text_utterance(session_id, "turn_1", "...", "ko"))
```

대시보드의 "확정 문장을 대화 탭으로 보내기"(기본 꺼짐)를 켜면 final이 기존 채팅 세션의 발화(`source: "asr"`)로 들어가 기존 추천이 실행됩니다. 화자 구분 세션에서는 화자가 자동으로 들어갑니다(아래 "자동 화자 구분" 참고). `UtteranceEvent`에는 `speaker`, `speaker_status`, `speaker_confidence`가 함께 오고, 화자 수정은 `bus.subscribe_revisions(handler)`로 받습니다.

### 자동 화자 구분 (2인 diarization)

노트북 마이크 하나로 두 사람의 대화를 받아 각 확정 발화에 화자 **A / B**를 자동으로 붙입니다. 순서(번갈아 말하기)로 추정하지 않고 목소리로만 판단하며, 근거가 부족하면 `unknown`으로 남깁니다.

```text
브라우저 PCM ─▶ 세션 (같은 프레임, 같은 순서) ─┬─▶ Silero VAD ─▶ faster-whisper (GPU 1)
                                               └─▶ 화자 분리 워커 (별도 프로세스·venv, GPU 2)
                                                   Streaming Sortformer v2.1: 80 ms 프레임 × 4 모델 화자 확률
                                                   TitaNet: 모델 화자별 목소리 유사도 (임베딩은 워커 메모리 안에만)
세션의 화자 타임라인 (샘플 0 = 첫 오디오 프레임; VAD/STT와 같은 시간축) ─▶ SpeakerManager ─▶ A / B / unknown
```

**모델 선택**: `nvidia/diar_streaming_sortformer_4spk-v2.1` (NVIDIA Open Model License, 게이트 없음, 118M). 스트리밍 전용으로 설계되어 세션 내내 화자 캐시를 유지합니다. 모델 카드의 저지연 설정(청크 0.48 s + 오른쪽 문맥 0.56 s = 입력 지연 1.04 s)을 씁니다. 신원 보조 확인용으로 `nvidia/speakerverification_en_titanet_large` (CC BY 4.0)를 같은 워커에서 씁니다. `pyannote/speaker-diarization-community-1`은 HF 토큰과 약관 동의가 필요한 게이트 모델이고 스트리밍이 아니어서 쓰지 않았습니다.

**격리**: NeMo/PyTorch는 `backend/.venv-diar`에만 설치합니다. FastAPI 프로세스는 워커와 stdin/stdout 바이너리 프로토콜로만 통신하므로 STT 환경(CTranslate2 등)은 그대로입니다. 워커는 `CUDA_VISIBLE_DEVICES`로 GPU 하나에 고정됩니다. NeMo의 화자 캐시 코드가 *현재* CUDA 장치에 텐서를 만들기 때문에, `cuda:2`처럼 다른 인덱스를 직접 쓰면 첫 캐시 압축(~15 s)에서 "illegal memory access"로 죽습니다.

#### 설치 (서버, 1회)

```bash
cd ~/projects/termproj/topicflow/backend
python3 -m venv .venv-diar
.venv-diar/bin/pip install Cython packaging
.venv-diar/bin/pip install -r requirements-diar.txt --extra-index-url https://download.pytorch.org/whl/cu128
# backend/.env: STT와 다른 GPU (약 1.3 GB 필요). 이 서버: DIAR_DEVICE_INDEX=2
# 첫 실행 때 두 모델을 Hugging Face에서 받고(약 0.5 GB), 이후에는 캐시에서 네트워크 없이 로드
```

`.venv-diar`가 없거나 `DIAR_ENABLED=false`이면 화자 구분만 꺼지고 나머지는 그대로 동작합니다. 대시보드의 **자동 화자 구분** 체크박스로 세션별로 끌 수 있습니다(다음 Connect부터 적용).

#### 화자 라벨 유지 방식

- **등록**: 모델 화자가 다른 사람과 겹치지 않은 말소리를 `DIAR_REGISTER_MIN_MS`(1.2 s)만큼 모으면 라벨을 받습니다. 처음으로 확실해진 목소리가 A, 그다음이 B입니다. 라벨은 세션 동안 바뀌지 않습니다.
- **같은 목소리가 둘로 나뉠 때**: Sortformer는 새 화자의 첫 발화를 잠시 다른 내부 화자 번호로 내보내기도 합니다(실측: `ko_conv_1`에서 B의 첫 4.7 s). 워커는 깨끗한 1 s 이상 구간마다 TitaNet 임베딩을 계산해 모델 화자별 평균 목소리를 유지합니다. 새 모델 화자가 이미 있는 라벨과 코사인 유사도 0.6 이상이면 같은 라벨로 묶습니다(실측: 같은 사람 0.88–0.92, 다른 사람 −0.01–0.42). 세 번째 목소리는 새 라벨을 받지 않고 `unknown`(`extra_speaker`)이 됩니다.
- **발화 판정**: 발화 구간(VAD) 안의 모델 프레임으로 결정합니다. 한 화자가 화자 활동의 75% 이상이면 그 화자입니다. 그 화자의 말이 0.8 s 이상이고 확신(점유율×평균 확률)이 0.6 이상이면 `confirmed`, 짧으면 `provisional`(`short`)입니다. 두 사람이 각각 상당히 말했으면 `unknown`(`multiple_speakers`)이고, `speaker_segments`에 구간별 A/B가 함께 옵니다(나중에 발화를 화자별로 나눌 때 쓸 정보). "네", "맞아요" 같은 짧은 말은 순서로 추정하지 않으며, 근거가 없으면 `unknown`입니다.
- **긴 침묵**: 화자 캐시는 세션 내내 유지되므로 침묵 뒤에도 같은 라벨입니다(평가에서 10 s 침묵 포함).
- **수정 이벤트**: final은 화자 분석이 발화 끝을 덮을 때까지 최대 `DIAR_FINAL_WAIT_MS`(1.5 s) 기다립니다. 그 뒤에 근거가 바뀌면(덮지 못한 채 보냄, 새 목소리가 나중에 등록됨 등) 같은 `utterance_id`로 `speaker.revised`를 보냅니다. final을 다시 보내거나 조용히 바꾸지 않습니다. DB에는 커밋 당시 예측(`speaker_id`)과 최신 모델 값(`speaker_current`), 모든 수정 기록(`voice_speaker_revisions`)이 따로 남습니다.
- **재연결**: 새 WebSocket은 새 세션이고 화자 캐시도 새로 시작합니다. 먼저 확실해진 목소리가 다시 A가 되므로 이전 세션의 A/B와 같다는 보장이 없습니다. 임베딩은 저장하지도, 세션 간에 공유하지도 않습니다(세션 간 화자 식별 없음).
- **수동 수정**: 각 확정 문장의 `수정: A B ?` 버튼(`POST /api/voice/sessions/{sid}/utterances/{uid}/speaker`, 같은 Origin만 허용)입니다. `corrected_speaker`로 따로 저장되며 모델 예측과 세션의 화자 상태는 바꾸지 않습니다. `GET /api/voice/sessions/{sid}/utterances`로 예측·수정·수정 이력을 함께 내보낼 수 있습니다.

#### 대화 탭으로 보내기 (자동 화자)

"확정 문장을 대화 탭으로 보내기"를 켜면 화자 구분 세션에서는 화자를 자동으로 넣습니다.

- final만, 발화 순서대로, 발화마다 최대 한 번 보냅니다. partial은 보내지 않습니다. 한 번에 한 발화씩, 대화 쪽 처리가 끝난 뒤 보내므로 빠르게 이어진 final이 버려지거나 추천이 겹치지 않습니다.
- 화자는 연구자 수정(A/B)을 먼저, 없으면 모델 라벨(A/B, 확정·잠정)을 씁니다. `unknown`이면 A/B를 지어내지 않습니다. 4초 동안 `speaker.revised`나 수정을 기다리고, 그래도 모르면 **보류**하고 다음 발화로 넘어갑니다. 보류된 문장은 `A로 보내기`/`B로 보내기`로 연구자가 직접 보낼 수 있고, 이때는 대화 끝에 붙습니다.
- **일관성 정책**: 이미 보낸 뒤 화자가 수정되면 대화 턴과 그 턴으로 만든 추천은 그대로 둡니다(대화는 추가만 가능). 화면에 "전송 후 화자 변경"으로 표시하고, `bus.subscribe_revisions(...)`로 앞으로의 cue engine이 같은 사실을 받을 수 있습니다.
- 화자 구분이 꺼진 세션은 예전처럼 선택한 화자 하나로 보냅니다.

#### 평가 (실측)

```bash
cd backend
.venv-diar/bin/python -I ../scripts/fetch_diar_eval.py           # 평가 음성 만들기 (backend/data/diar_eval, git 제외)
.venv/bin/python -m app.voice.diar_eval                           # 모델 수준: DER + 참조 구간별 화자 판정
.venv/bin/python -m app.voice.diar_eval --e2e ws://localhost:8000/api/voice/ws data/diar_eval/ko_conv_1.wav   # 실행 중인 서버 전체 경로
.venv/bin/python -m pytest -m integration -s tests/test_integration_diar.py
```

평가 자료는 두 종류입니다. 같은 형식(`<이름>.wav` + `<이름>.json`)으로 동의받은 실제 녹음을 넣으면 같은 도구로 평가할 수 있습니다.
- `ko_conv_1..4`: Zeroth-Korean의 서로 다른 실제 화자 2명의 낭독 발화를 3분 대화 형태로 배치했습니다. 번갈아 말하기, 같은 사람 연속 발화, 짧은 조각, 빠른 전환, 겹침, 10 s 침묵을 포함합니다. 목소리는 진짜 서로 다른 사람이지만 **자연스러운 대화가 아니고**, 두 사람이 서로 다른 마이크로 녹음했습니다.
- `vox_1..3`: VoxConverse 테스트셋 중 화자가 정확히 2명인 실제 대화의 앞 5분입니다(주로 영어). VoxConverse는 이 모델의 학습 데이터 목록에 있어서(어느 분할인지는 명시 안 됨) 낙관적일 수 있습니다.

모델 수준 (GPU 2, 40 ms 프레임 스트리밍, collar 0.25 s, 겹침 포함):

| 파일 | DER | 전체 발화(turn) 정확도 | 겹침 turn | 짧은 조각 (0.4–0.8 s) |
|---|---|---|---|---|
| ko_conv_1 | 9.5% | 19/19 (모두 confirmed) | 1/1 | 0/7 판정 (전부 unknown) |
| ko_conv_2 | 4.8% | 18/18 | 1/1 | 4개 중 3 정답·1 오답 (모두 provisional) |
| ko_conv_3 | 7.2% | 17/17 | 2/2 | 2개 정답, 2 unknown |
| ko_conv_4 | 7.7% | 24/24 | 2/2 | 1개 정답, 2 unknown |
| vox_1 (실제 대화) | 1.7% | 44/52 판정 정답 (confirmed 35/39), 14개 `multiple_speakers` | — | — |
| vox_2 | 5.8% | 49/49 | — | — |
| vox_3 | 2.3% | 37/40 (confirmed 35/36) | — | — |

Sortformer 청크(0.48 s)당 GPU 처리 34–36 ms(RTF 0.07), GPU 메모리 약 1.3 GB(두 모델 + CUDA 컨텍스트). 한국어 DER은 모두 놓친 말소리(miss)이고 화자 혼동은 0–3%입니다.

전체 경로 (실행 중인 서버, 실시간 속도, VAD+STT+화자 분리, 확정 문장 단위; 참조 화자 하나가 80% 이상인 문장을 "한 사람 문장"으로 셈):

| 실행 | 한 사람 문장 정확도 | 두 사람이 섞인 문장 | final 지연 평균 / p95 | 화자 대기 평균 |
|---|---|---|---|---|
| ko_conv_1 (단독 세션) | 19/19 (모두 confirmed) | 1개 → unknown 1 | 536 / 769 ms | 258 ms |
| ko_conv_2 (3세션 동시) | 16/16 | 3개 → unknown 3 | 623 / 866 ms | 263 ms |
| ko_conv_3 (3세션 동시) | 19/19 (17 confirmed) | 1개 → unknown 1 | 554 / 875 ms | 204 ms |
| vox_1 (3세션 동시, 실제 대화) | 14/14 | **12개** → unknown 9, 우세 화자 3 | 734 / 1077 ms | 391 ms |

같은 픽스처(ko→en, 서로 다른 화자 2명)로 화자 분리를 끈 경우와 켠 경우를 비교했습니다. STT 추론 시간은 같습니다(final 약 250 ms, partial 약 220 ms). 발화 종료 판정에서 final까지는 **약 250 ms에서 약 560 ms**로 늘어납니다. final이 화자 분석이 발화 끝을 덮을 때까지 150–460 ms 기다리기 때문입니다. "말을 멈춘 순간부터 화자가 붙은 final"까지는 대략 무음 판정 0.6 s + 0.3–0.9 s입니다. 화자 라벨 안정화(발화 끝 판정에서 화자 판단 고정까지)는 평균 0.55–0.75 s였고, 이 실행들에서 `speaker.revised`는 0건이었습니다.

#### 남은 한계

- 실제 두 사람의 한국어 **자연 대화**, **노트북 마이크 하나**, 실제 방 소음 조건에서는 아직 측정하지 못했습니다(위 한국어 자료는 서로 다른 마이크로 녹음된 낭독 음성). 첫 실사용 세션을 녹음 없이 진행하고, 연구자 수정 기록(`corrected_speaker`)으로 정확도를 확인하는 것을 권합니다.
- 빠른 주고받기에서는 한 VAD 발화에 두 사람이 섞입니다(vox_1에서 26개 중 12개). 지금은 이런 발화를 `unknown`과 `speaker_segments`로 표시만 하고 텍스트를 화자별로 나누지는 않습니다. 단어 타임스탬프로 STT 결과를 구간별로 나누는 일은 다음 단계입니다.
- 0.4–0.8 s 짧은 조각("네")은 대부분 `unknown` 또는 `provisional`입니다. 판정한 것 중 오답이 1건 있었습니다(provisional).
- Sortformer는 주로 영어로 학습됐습니다(모델 카드). 한국어 결과는 위 표본에서만 확인했습니다.
- 세 번째 사람이 말하면 그 사람은 `unknown`입니다. 두 사람 중 한 명이 매우 짧게만 말하면 B 등록이 늦어지고, 그동안의 발화는 `unknown`이었다가 `speaker.revised`로 고쳐집니다.

### Chrome에서 마이크 수동 확인 절차

1. 서버에서 백엔드 실행, `stt ready` 로그 확인 → 노트북에서 SSH 터널 → `http://localhost:8000/#voice`
2. **Connect** → 이벤트 로그에 `websocket.open`, `session.ready` (STT 상태 `ready`)
3. **● Start Microphone** → 권한 팝업 허용 → `마이크 권한 granted`, `녹음 중`, `mic.started 48000 Hz → 16000 Hz`
4. 조용히 있을 때 레벨 바가 거의 0, VAD `silence` / 말하면 레벨 바가 초록, VAD `speech`
5. 한국어로 한 문장 → 말하는 동안 회색 이탤릭 partial이 바뀌다가, 멈추고 약 1초 안에 검은 글씨 final로 바뀌는지
6. 영어로 한 문장(언어 Auto) → 언어 `en`으로 final
7. 성능 지표: 입력 48000 Hz, 청크 실측 ~40 ms, 드롭/오버런 0, STT final 수백 ms
8. **■ Stop Microphone** → `mic.stopped`, `session.stopped`; 주소창의 마이크(녹음) 표시가 사라지는지 (MediaStream 해제 확인), WS `disconnected`
9. (선택) 녹음 중 USB 마이크 분리 → `mic.ended` 오류 표시 후 세션 종료 / 권한 거부 시 안내 문구

**두 사람 자동 화자 구분 확인** (두 사람이 노트북 앞에서 자연스럽게 대화)

1. 서버 로그에 `stt ready`와 `diarization ready ... on cuda:2`가 모두 보이는지 확인
2. Live Voice Lab에서 **자동 화자 구분 (A/B)** 체크 → **Connect** → "화자 구분" 패널에 `이 세션: 켜짐`, 이벤트 로그 `session.ready`
3. **Start Microphone** → 첫 사람이 한두 문장 → `speaker.registered A = model speaker 0`, 확정 문장 앞에 파란 **A**
4. 두 번째 사람이 말함 → `speaker.registered B`, 초록 **B**. 첫 문장은 잠깐 회색 `?`(새 목소리 확인 중)였다가 `speaker.revised`로 B가 될 수 있음
5. 같은 사람이 연달아 두세 번 말해도 같은 라벨인지, "네"/"맞아요" 같은 짧은 대답이 점선(잠정) 또는 `?`로 나오는지 확인 (순서대로 A/B를 붙이지 않는지)
6. 동시에 말하면 `겹침 … ms`가 표시되고, 한 발화 안에서 화자가 바뀌면 `?`(두 사람 섞임)와 구간 표시가 나오는지 확인
7. 지금 말하는 사람 표시와 A/B 활동 막대가 실제 화자를 따라가는지, "화자 대기"와 "화자 라벨 안정화"가 1 s 안팎인지 확인
8. 틀린 문장에서 `수정: B` → 칩에 주황 테두리, 이벤트 로그 `speaker.corrected`. 그 사람이 다시 말해도 모델 라벨은 그대로(수정은 상태를 바꾸지 않음)
9. 대화 탭에 보내기를 켜고 몇 문장 → 대화 탭에 A/B 말풍선으로 순서대로 한 번씩 들어가고 추천이 갱신되는지, `?` 문장이 "보류"로 남는지 확인
10. **Stop Microphone** → `session.stopped`; Disconnect 후 다시 Connect하면 라벨이 새로 시작됨(먼저 확실해진 목소리가 A)

## 대화 단서 엔진 (Cue Engine)

대면 대화 중 **지원 대상 한 사람(사용자)**에게 흘끗 볼 수 있는 짧은 단서를, 필요하다고 판단될 때만 보여 줍니다. 대신 말할 문장을 주지 않는 것이 연구 의도입니다. 사용자가 자기 말로 대화를 이어 가도록 돕습니다. **단서를 띄우지 않는 것도 정상적인 결정**입니다.

```text
확정 발화 (Live Voice: VAD→STT→화자 분리 / Cue Simulator: A/B 텍스트) ─▶ 같은 UtteranceEvent 스키마
   ─▶ 대화 상태 (최근 10발화 창 + 근거 발화 id가 붙은 주제·관심사·개념 요약, 관찰된 질문, 보여 준 단서)
   ─▶ 결정적 관문: 맥락 부족 / 단서 표시 중 / 쿨다운 / 사용자가 방금 질문하고 답을 기다리는 중
   ─▶ LLM 1단계 (WHEN): 상태 갱신 + NO_SUPPORT_NEEDED | HOLD_FOR_NEXT_TURN | SUPPORT_NOW | SUPPRESS_AS_REDUNDANT
   ─▶ LLM 2단계 (WHAT, SUPPORT_NOW일 때만): 한 가지 제안 = 키워드 + 짧은 문장 + 연결된 대화 개념
   ─▶ 엄격한 검증(자르지 않고 거부, 근거 id 확인) → (거의) 중복 억제 → 표시 → 만료/교체/지우기
```

- **입력 경로는 하나**입니다. 음성은 발화 버스에서, 시뮬레이터는 REST에서 같은 `CueEngine.ingest`로 들어갑니다. 판단은 확정 발화에서만 하고, partial 전사로는 하지 않습니다(나중에 조기 예측을 붙일 자리는 남겨 둠).
- **유형(잠정 연구 범주, `CUE_CATEGORIES`)**:
  - 개념 연결 (예: HCI + NLP → "Human-AI Interaction")
  - 비유·번역 ("추천 시스템처럼")
  - 관심 교차 ("AI 학습 인터페이스")
  - 질문 방향 ("참가자 모집 경험": 완성된 질문이 아니라 질문 주제)
  - 주제 전환 ("여행지 러닝")
- **표현 방식**:
  - 키워드(기본, 1~3어절)
  - 짧은 문장(비교 실험·디버깅용)
  - 관계도: 대화 개념 → 단서 개념. LLM이 준 구조에서 결정적으로 그린 SVG이며 이미지 생성은 쓰지 않음
  - 세 표현은 **같은 제안 하나**에서 만들어지므로 의미가 같습니다(관계도의 가운데 노드 = 키워드).
- **신선도:** 대화 상태에는 버전이 있습니다. 새 발화, 화자 수정·정정, 지원 대상 변경이 생기면 버전이 올라가고, 이전 버전으로 계산한 LLM 결과는 버립니다(stale). 세션마다 평가는 한 번에 하나만 돌고, 그 사이에 온 발화는 합쳐서 최신 맥락으로 한 번 더 평가합니다. LLM 요청은 1개씩, 시간 제한 안에서만 기다리므로 대기열이 무한히 쌓이지 않습니다.
- **근거:** 관심사·개념·단서는 실제 발화 id를 근거로 가져야 합니다. 관심사는 그 사람이 직접 한 말이어야 하고, 근거가 없는 항목과 단서는 버립니다. 모델의 `reason`은 연구자용 한 문장 요약이며, 단계별 추론은 요청하지도 보여 주지도 않습니다.

### LLM 설정 (GPU 배치)

시스템 Ollama 서비스(GPU 0 고정)는 그대로 두고, **단서 전용 개인 Ollama 인스턴스**를 GPU 2에 띄웁니다(같은 모델 파일, loopback 전용).

```bash
cd ~/projects/termproj/topicflow
scripts/run_cue_llm.sh            # GPU 2, 127.0.0.1:11435. 첫 요청은 약 1분(로드+CUDA 준비)
# backend/.env: CUE_OLLAMA_BASE_URL=http://127.0.0.1:11435
```

| 같은 단서 요청 (입력 ~400 토큰) | 처리 위치 | 생성 속도 | 응답 (warm) |
|---|---|---|---|
| 시스템 서비스 :11434 | 69% CPU / 31% GPU 0 | ~18 tok/s | ~1.8 s |
| 개인 인스턴스 :11435 | 100% GPU 2 | ~100 tok/s | ~0.34 s |

GPU 2에는 화자 분리(약 1.3 GB)와 이 모델(약 4.8 GB)이 함께 올라가 여유가 약 1.8 GB입니다(다른 작업이 GPU 2를 더 쓰면 부족할 수 있음, `nvidia-smi` 확인). 인스턴스가 꺼져 있으면 단서 판단만 `llm_unavailable` 오류로 기록되고, 전사·화자 분리·채팅은 그대로 동작합니다.

### 대시보드

- **Live Voice Lab**: 왼쪽 실시간 전사(현재 단서의 근거 발화 강조), 가운데 **F. 대화 단서**, 오른쪽 **단서 판단 · 대화 상태**입니다. 기존 오디오·화자·성능·VAD 패널은 아래 줄로 옮겼습니다.
  - 가운데: 현재 단서, 표현 선택, 유형, 남은 표시 시간, 근거 발화
  - 오른쪽: 최근 판단과 이유, 현재·이전 주제, 근거가 붙은 관심사, 개념, 관찰된 질문, 지연(판단/생성/발화→표시, 브라우저 측 확정 전사→단서), 토큰 수, 판단 기록, 단서 기록
- 조작: Cue Engine 켜기/끄기, **지원 대상 A/B**, 표현(키워드/짧은 문장/관계도), 자동/수동, **지금 판단(Manual Trigger)**, 단서 지우기, 단서 세션 초기화, **Force Generate(개발용, `TOPICFLOW_DEBUG=true`일 때만)**
  - Manual Trigger는 같은 판단을 지금 실행할 뿐이며, 필요 없다고 판단하면 단서를 만들지 않습니다.
  - Force Generate는 판단을 건너뛰고 렌더러 확인용 단서를 만듭니다(기록에 "강제 생성"으로 표시).
- **Cue Simulator** (상단 버튼, `#cue`): A/B/? 발화 직접 입력, 시나리오 불러오기, 한 턴 진행, 끝까지 자동 진행(턴 간격 = 실제 시간), 처음부터 다시(Replay). 같은 엔진·같은 패널을 써서 STT·화자 분리 오류 없이 단서 선택만 따로 볼 수 있습니다.
- 시나리오: `backend/app/cue/scenarios/*.json`. 직접 쓴 대화 8개(한국어 7, 영어 1)이며 각각 기대 동작이 적혀 있습니다. 실제 녹음이나 전사가 아닙니다.

### 평가와 측정

```bash
cd backend
.venv/bin/python -m app.cue.evaluate --gap 3               # 시나리오 전체를 실제 모델로 재생: 판단·이유·단서·지연 출력
.venv/bin/python -m pytest -m integration -s tests/test_integration_cue.py
```

실측 (2026-10-15, qwen2.5:7b-instruct, 개인 인스턴스 GPU 2, 시나리오 8개, 턴 간격 3 s, 표시·쿨다운 6 s로 단축):

| 시나리오 | 프롬프트 v1 | 현재(v3) |
|---|---|---|
| 01 인사·잡담 | 단서 없음 | 단서 없음 |
| 02 HCI × NLP | "대화 모델 관련 연구" (일반적) | **"Human-AI Interaction"** (개념 연결) |
| 03 참가자 모집 | "참가자 모집 경험" | "참가자 모집 경험" (사용자 질문 직후가 아니라 상대의 답 뒤에) |
| 04 러닝·여행 | "10킬로 대회" | "러닝+운동" → 이후 기호 키워드는 검증에서 거부하도록 수정 |
| 05 디자인 × 교육 AI | 단서 없음 | "피드백 시각화" (짧은 문장은 다른 제안을 말함: 한계) |
| 06 낯선 기법 | "학습 알고리즘", 시점이 뒤바뀐 안내 | "대조 학습처럼" (자기 자신에 빗댄 약한 비유) |
| 07 반복 | "캠핑 요리" | "캠핑 요리", 이후 같은 단서는 **중복으로 억제** |
| 08 English | 짧은 문장이 한국어로 나와 검증에서 거부 | "indoor navigation challenges" (영어) |

- 지연(v3): LLM 판단 0.6–1.2 s(중앙값), 단서 생성 0.7–1.1 s, **확정 발화 → 단서 표시 1.45–2.1 s**. v1은 1.8–3.3 s였습니다. 판단 출력의 JSON 들여쓰기를 없애 출력 토큰을 약 45% 줄였습니다(220–275 → 122–142).
- 실제 음성 경로: 2인 한국어 녹음 3분을 실시간으로 STT + 화자 분리 + 단서 엔진에 흘려보냈습니다.
  - 판단 18회(관문 2, LLM 16, 중앙값 0.82 s), 모두 `지원 불필요`였습니다(서로 관련 없는 낭독 문장이라 타당). 오류·폐기 0.
  - 같은 GPU 2에서도 화자 분리 계산은 37.5 ms/청크로 변화가 없었습니다. STT final도 중앙값 252 ms로 그대로입니다.
  - 음성 소켓으로 Force Generate를 보내면 실제 모델 단서가 852 ms 뒤에 표시됐습니다.
- 위 결과는 표본 8개를 사람이 읽고 판단한 것입니다. **JSON이 유효하다고 단서가 유용한 것은 아닙니다.** 실제 두 사람 대화에서의 유용성·타이밍은 아직 검증하지 않았습니다.

### 대화 단서 수동 확인 절차

1. 서버: `scripts/run_cue_llm.sh`(별도 터미널) → 백엔드 실행. `GET /api/cue/status`의 `llm`이 `ok`인지 확인
2. 먼저 **Cue Simulator**: "HCI 연구자와 NLP 연구자" 시나리오 → 끝까지 자동 진행(간격 4 s) → 판단 기록에 처음 두 턴 `맥락 부족`, 이후 `보류`/`지금 지원`, 단서(예: "Human-AI Interaction")가 뜨는지. 표현을 키워드/짧은 문장/관계도로 바꿔도 같은 제안인지
3. "인사·잡담만" 시나리오 → 단서가 하나도 뜨지 않는지 (모든 판단 이유 확인)
4. Live Voice Lab: 자동 화자 구분 켜기 → 지원 대상(예: A) 선택 → Connect → Start Microphone
5. 두 사람이 한국어로 자연스럽게 연구·관심사 이야기 → 판단 기록에 확정 발화마다 판단이 쌓이는지, 대부분은 단서 없이 지나가는지
6. 대화에 연결점이 생기면 가운데에 단서가 뜨고(근거 발화가 전사에서 강조), 20초 뒤 사라지는지. 지원 대상이 방금 질문했을 때는 `사용자가 질문하고 답을 기다리는 중`으로 보류되는지
7. "확정 전사 → 단서 (브라우저)"와 "발화 → 단서 표시 (서버)" 지연 확인
8. 단서 지우기 / 지원 대상 B로 바꾸기 / 수동 모드에서 지금 판단 → 각각 기록에 남는지
9. 백엔드나 LLM 인스턴스를 멈춰도 전사는 계속되고, 판단 기록에 오류만 남는지

