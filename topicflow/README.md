# TopicFlow

한국어 멀티턴 대화를 실시간으로 분석해 **다음에 이야기하기 좋은 주제 1~3개**를 제안하는 모바일 웹앱 MVP (HCI Term Project 프로토타입).

- 두 사람(A/B)의 대화를 한 대의 휴대폰에서 텍스트로 입력
- 발화가 추가될 때마다 로컬 Ollama LLM이 대화 맥락을 분석해 추천 갱신
- 추천 유형: **심화(deepening) / 연결(bridging) / 전환(transition)**
- 외부 API, DB, STT 없음. 대화는 서버 메모리에만 저장되며 재시작 시 사라짐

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
│   │   └── ollama_client.py   # OllamaClient: /api/chat structured output, timeout, 동시성 제한
│   ├── tests/                 # 단위 테스트(Ollama mock) + 통합 테스트(-m integration)
│   ├── requirements.txt       # 직접 의존성 (버전 고정)
│   ├── requirements.lock      # 전체 의존성 lock (pip freeze)
│   └── requirements-dev.txt   # pytest, pip-audit
├── frontend/                  # React 19 + Vite + TypeScript
│   └── src/
│       ├── api/client.ts      # 백엔드 API 타입/클라이언트
│       ├── hooks/useConversation.ts  # 세션/발화/추천 상태 로직 (UI와 분리)
│       └── components/        # Header, ConversationView, TopicPanel, TurnInput, DebugPanel
└── scripts/ui_smoke.py        # (선택) Playwright 브라우저 스모크 테스트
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
# {"status":"ok","llm":"ok","model":"qwen2.5:7b-instruct","debug":true,...}
```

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
.venv/bin/python -m pytest -m integration -s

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

### 남은 위험 / 제한

- **인증 없음.** 반드시 loopback + SSH 터널 또는 사설 네트워크로만 접근. 외부 공개가 필요해지면 인증 게이트웨이를 먼저 둘 것
- 개발용 Vite 서버를 그대로 사용 중 (프로덕션 정적 빌드 + CSP는 미적용)
- LLM 프롬프트 인젝션은 완화했을 뿐 완전히 막을 수는 없음. 단, 모델 출력은 스키마 검증 후 짧은 텍스트로만 표시되며 실행되지 않음
- 요청 속도 제한(rate limit)은 없음. 동시 LLM 요청 수 제한과 세션/발화 상한으로 대체
- `TOPICFLOW_DEBUG=true`가 기본값(개발용). 일반 사용 시 `false`로 두면 reason·지연시간·OpenAPI 문서가 응답에서 제거됨

## 알려진 제한사항

- **추천 지연 6~9초:** 위 GPU 배치 문제 때문. 추천 생성 중에도 다음 발화를 입력할 수 있지만, 전송은 이전 요청이 끝날 때까지 막힘
- 7B 모델 품질 한계: bridging이 억지스럽거나, 주제 전환 직후 `current_topic`이 한 턴 늦게 바뀌는 경우가 있음
- 서버 재시작 시 모든 대화 삭제 (의도된 동작). 브라우저 탭을 새로고침하면 같은 세션을 이어서 불러옴(sessionStorage)
- 한국어 IME Enter 처리는 `isComposing`/`keyCode 229` 기반이며 headless 브라우저로 시뮬레이션만 검증함. 실제 iOS/Android 키보드에서는 아직 미검증

## Qwen3-ASR 연결 시 수정 지점

추천 로직(`recommender.py`)은 수정할 필요가 없습니다.

1. **입력 경로 추가:** ASR 결과를 `ConversationService.add_turn(session_id, speaker, text, source="asr")`로 전달 (`backend/app/conversation_service.py`). HTTP를 그대로 쓰면 기존 `POST /api/sessions/{id}/turns`에 `"source":"asr"`만 지정
2. **스트리밍이 필요하면:** `main.py`에 WebSocket 라우트를 추가하고, 확정된(final) 인식 결과만 `add_turn` 호출. 부분 인식 결과는 추천을 실행하지 않도록 할 것
3. **화자 분리 전:** 프론트엔드의 A/B 토글로 화자를 지정하고 `useConversation().submitTurn(speaker, text, 'asr')` 호출 (`frontend/src/hooks/useConversation.ts`)
4. **마이크 권한:** `getUserMedia`는 secure context(HTTPS 또는 localhost)가 필요 → 위 휴대폰 접속 방법 1/2 사용
5. ASR 오인식 대비: `normalize_text`(conversation_service.py)에 필러 제거 등 후처리 추가 가능
