# 설치와 설정 (SETUP)

서버 설치, `.env` 설정, 관심사 분석 모델, Google Takeout·OAuth(YouTube 데이터), 노트북·휴대폰 연결 방법입니다. 시연 순서는 [`DEMO.md`](DEMO.md),
구조는 [`ARCHITECTURE.md`](ARCHITECTURE.md)를 보세요.

## 1. 필요한 것

- Python 3.11, Node.js 20 이상
- NVIDIA GPU 드라이버 (시스템 CUDA 툴킷은 필요 없음. CUDA 라이브러리는 pip 휠로 설치)
- Ollama와 모델: `ollama pull qwen3:8b` (대화 추천과 추천 근거, YouTube 관심사 분석 모두. 2026-11-20부터 한 모델; `qwen2.5:7b-instruct`는 더 이상 쓰지 않음)
- GPU 메모리: STT 약 2.4 GB, 화자 분리 약 1.3 GB, (선택) 개인 LLM 인스턴스 약 6 GB

## 2. 설치

```bash
cd ~/projects/termproj/cuetube

# 1) 백엔드 (FastAPI, faster-whisper, Silero VAD)
python3 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements.lock -r backend/requirements-dev.txt
backend/.venv/bin/pip install -r backend/requirements-cuda.txt      # GPU 서버: CUDA 12 cuBLAS/cuDNN 휠

# 2) 화자 분리 워커 (NeMo/PyTorch는 이 venv에만. backend/.venv에는 절대 설치하지 않음)
python3 -m venv backend/.venv-diar
backend/.venv-diar/bin/pip install Cython packaging
backend/.venv-diar/bin/pip install -r backend/requirements-diar.txt --extra-index-url https://download.pytorch.org/whl/cu128

# 2b) 의미 기반 관심사 연결용 임베딩 모델 (한 번만, ~470 MB, 고정 버전; 없으면 단어 일치만 씀)
cd backend && .venv/bin/python ../scripts/fetch_embedder.py && cd ..

# 3) 프론트엔드
cd frontend && npm ci && npm run build && cd ..

# 4) 설정 (backend/.env는 git에 올리지 않음)
cp .env.example backend/.env
```

모델 파일은 첫 실행 때 Hugging Face에서 받고(약 2 GB), 이후에는 캐시에서 네트워크 없이 로드합니다.

## 3. `backend/.env` 핵심 설정

모든 키와 기본값은 `cuetube/.env.example`에 있습니다. 꼭 정할 것:

| 키 | 값 | 설명 |
|---|---|---|
| `CUETUBE_LOGIN_USERNAME`, `CUETUBE_LOGIN_PASSWORD_HASH` | `cd backend && .venv/bin/python -m app.login` (아이디·비밀번호를 묻고 해시만 `.env`에 저장) | 설정하면 노트북 화면이 토큰 대신 **아이디·비밀번호 로그인**을 띄웁니다. 로그인은 12시간 유지(`CUETUBE_LOGIN_TTL_H`), 상단 "로그아웃"으로 즉시 끝납니다. `CUETUBE_ACCESS_TOKEN`도 함께 있어야 합니다 |
| `CUETUBE_ACCESS_TOKEN` | `python3 -c "import secrets; print(secrets.token_urlsafe(32))"` | 실제 YouTube 데이터·프로필 기능은 이 값이 있을 때만 켜집니다. 노트북 브라우저에 한 번 붙여 넣습니다 (휴대폰은 QR 코드로 참여). 없으면 휴대폰 QR 연결도 꺼집니다 |
| `STT_DEVICE_INDEX` | 빈 GPU 번호 | 이 서버: `1` |
| `DIAR_DEVICE_INDEX` | 빈 GPU 번호 | 이 서버: `2` |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` (시스템) 또는 `http://127.0.0.1:11435` (개인 인스턴스) | 아래 4절 |
| `YOUTUBE_OAUTH_CLIENT_FILE` | 비워 두면 `cuetube/data/client_secret_*.json` 하나를 자동 사용 | 5절 |

**GPU 배치 (이 서버)**: GPU 0은 다른 작업과 시스템 Ollama가 쓰고 있어 피합니다. GPU 1 = STT, GPU 2 = 화자 분리
(+ 여유가 있으면 추천용 개인 LLM). 시작 전에 `nvidia-smi`로 여유 메모리를 확인하세요.

## 3-1. (선택) Claude로 추천·근거 쓰기

`backend/.env`에 `CUETUBE_CLAUDE_API_KEY=...`(또는 `claude_api=...`)를 넣고 서버를 재시작하면, 대시보드 **새 세션** 창의
"추천·근거를 쓸 모델"에서 고를 수 있습니다. 고른 모델은 그 세션 동안 그대로 쓰이고 다음 새 세션의 기본값이 됩니다. 오늘 쓴
금액과 하루 한도가 같은 창에 보이고, 한도를 다 쓰면 그날 남은 추천은 자동으로 로컬 모델이 답합니다. 기본은 **로컬
qwen3:8b**이고, Claude를 고르기 전에는 외부로 아무것도 나가지 않습니다.
키가 있으면 `CUETUBE_ACCESS_TOKEN`도 반드시 있어야 합니다. 토큰 없이 키만 있으면 서버가 시작하지 않고 로그에
`Not starting: A Claude API key is set but CUETUBE_ACCESS_TOKEN is not`이 남습니다 (아무나 Claude 예산을 쓰지 못하게).

**프로필 분석**도 따로 고를 수 있습니다: **프로필 → 데이터·분석 → 분석 모델**. Claude를 고르면 다음 분석부터 시청 기록의
영상 제목·채널 이름·계정 기록이 Anthropic으로 전송되므로 두 사람의 동의를 받은 뒤 쓰세요. 비용은 같은 하루 한도
(`CUETUBE_CLAUDE_DAILY_BUDGET_USD`)에서 나가고, 한도에 닿으면 분석이 멈춥니다(완성된 프로필은 그대로).

| 선택 | 추천 1회 + 근거 (측정, 짧은 대화) | 비용 (100만 토큰당 입력 / 출력) |
|---|---|---|
| 로컬 qwen3:8b | 약 70–110초 (GPU가 차 있어 대부분 CPU) | 무료 |
| Claude Haiku 5.5 | 약 8초, 약 $0.001 | $0.10 / $0.50 |
| Claude Sonnet 5.5 | 약 8초, 약 $0.02 | $2 / $10 |

- **보내지는 것:** Claude를 고르면 최근 대화 발화와 추천에 쓰인 관심사 이름(근거에는 채널·아티스트 이름)이 Anthropic으로
  전송됩니다. 음성, 화자 구분, 관심사 프로필 분석은 계속 서버 안에서만 합니다.
- **하루 한도:** `CUETUBE_CLAUDE_DAILY_BUDGET_USD`(기본 $1). 오늘 쓴 금액이 한도에 닿으면 다음 날까지 로컬 모델이 답하고,
  대시보드에 사용 금액과 이유가 보입니다. Claude 호출이 실패해도 그 라운드는 로컬 모델이 답합니다.

## 4. (선택) 추천용 개인 LLM 인스턴스

시스템 Ollama(GPU 0)는 붐벼서 추천 한 번에 10–30 s가 걸립니다. GPU 2에 여유(약 6 GB)가 있으면 같은 모델 파일을 읽는
개인 인스턴스를 띄울 수 있습니다. 시스템 서비스는 건드리지 않습니다.

```bash
cd ~/projects/termproj/cuetube && scripts/run_llm.sh        # GPU 2, 127.0.0.1:11435, 포그라운드 (Ctrl-C로 종료)
# backend/.env: OLLAMA_BASE_URL=http://127.0.0.1:11435
```

스크립트는 시작 전에 포트, ollama, 모델 파일, GPU 여유 메모리를 확인합니다.

**관심사 분석(프로필 만들기)용 모델**: 팀원의 Interest Profiler 프롬프트가 `qwen3:8b`에 맞춰져 있어서 프로필 분석은 이 모델을
씁니다(대화 추천은 그대로 `OLLAMA_MODEL`). 같은 스크립트로 띄웁니다. 한 사람 분석에 모델 호출이 수십~100여 번이라 GPU에
다 올라가지 않으면(여유 6 GB 미만) 일부가 CPU에서 돌아 수십 분 걸립니다(측정값은 `TESTING.md`).

```bash
LLM_MODEL=qwen3:8b LLM_NICE=10 scripts/run_llm.sh              # GPU 2, 127.0.0.1:11435, 낮은 CPU 우선순위
LLM_MODEL=qwen3:8b LLM_GPU=1,2 scripts/run_llm.sh              # GPU 1+2에 나눠 올림: 3.6~4.7배 빠름 (아래 주의)
# backend/.env: PROFILE_OLLAMA_BASE_URL=http://127.0.0.1:11435  (비우면 OLLAMA_BASE_URL을 씀)
```

분석 시간의 92%는 모델이 글자를 생성하는 시간이고, 그 속도는 GPU에 올라간 비율로 정해집니다(측정: GPU 2만 쓰면
23,520개 기록에 약 24분, GPU 1+2에 나누면 약 7분, 품질 지표는 같음 — `TESTING.md` §7). `LLM_GPU=1,2`는 **음성 스택(STT가
GPU 1 사용)이 꺼져 있을 때만** 쓰고, 분석이 끝나면 Ctrl-C로 꺼서 GPU 1을 비워 주세요. 더 작은 `qwen3:4b`는 지금 프롬프트에서
분석이 실패하므로 쓰지 않습니다. `PROFILE_LLM_CONCURRENCY`(기본 1)는 이 서버에서는 빨라지지 않았습니다.

| 키 | 기본값 | 뜻 |
|---|---|---|
| `PROFILE_MODEL` | `qwen3:8b` | 관심사 분석 모델 (로컬만. 외부 AI API는 쓰지 않음) |
| `PROFILE_OLLAMA_BASE_URL` | (비움) | 분석 모델 주소. 비우면 `OLLAMA_BASE_URL` |
| `PROFILE_PERIOD_START` / `PROFILE_PERIOD_END` | `2026-07-13` / `2026-10-13` | 분석할 시청 기록 기간(팀 합의, 한국 시간, 끝 날 포함). 바꾸면 Takeout을 다시 올려야 함 |
| `TAKEOUT_MAX_UPLOAD_BYTES` | 268435456 (256 MB) | 올리는 Takeout 파일 최대 크기 |

예전 키 `PROFILE_MAX_UPLOAD_BYTES`는 더 이상 쓰지 않습니다(있어도 무시).

**분석 모델 배치 (2026-11-19 측정, `TESTING.md` §3).** 이 서버의 GPU 세 장은 다른 사용자 작업이 각각 약 20 GB를 쓰고 있어
남는 메모리가 GPU마다 1.5~3 GB뿐입니다. 시스템 Ollama는 `override.conf`로 GPU 0만 보도록 고정돼 있어 qwen3:8b 37층 중 8층만
GPU에 올라가고 나머지는 CPU로 계산합니다(샘플 1: 526초). 남는 메모리를 모두 쓰도록 분석 전용 인스턴스를 GPU 0·1·2에 띄우면
19~22층이 올라가 336초가 걸렸습니다.

```bash
LLM_MODEL=qwen3:8b LLM_GPU=0,1,2 LLM_PORT=11436 scripts/run_llm.sh   # 분석 전용 (시연 전에 켜고, 분석이 끝나면 Ctrl-C)
# backend/.env: PROFILE_OLLAMA_BASE_URL=http://127.0.0.1:11436
```

운영 규칙: 프로필 분석은 시연 **전에** 끝내 둡니다. 같은 모델 서버에서는 분석이 한 번에 하나만 돌고(다른 화면·테스트 서버의
분석은 "대기 중"으로 기다림), 녹음이 시작되면 진행 중이던 모델 호출을 끊고 분석 모델을 GPU에서 내려 음성 인식·화자 분리에
메모리를 돌려줍니다(녹음이 끝나면 약 10초 걸려 다시 올리고 이어서 분석). GPU 메모리가 더 비는 시간(다른 작업이 적을 때)에는
같은 명령으로 더 많은 층이 올라가 훨씬 빨라집니다(오전 측정: 34/37층, 샘플 2 400초).

**대화 중에는 분석하지 않습니다.** GPU 0이 거의 차 있어 대화 추천 모델(qwen3:8b)도 대부분 CPU에서 돌고, 프로필 분석까지
겹치면 추천이 60초 제한에 걸립니다(측정). 그래서 휴대폰 마이크가 세션에 연결되어 있는 동안에는 서버가 분석 시작을
거절하고(대시보드에 안내), 이미 돌던 분석은 모델 호출 사이에서 잠시 멈췄다가 녹음이 끝나면 이어서 하며, 계정 동기화는
대화가 끝날 때까지 기다립니다. 분석은 대화 전에 끝내 두세요.
대화 직전까지 끝나지 않으면 대시보드 **프로필 → 데이터·분석**의 **분석 취소**로 멈출 수 있습니다(이전 버전 유지).

## 5. Google OAuth (YouTube 계정 연결)

프로젝트 `postech-404-yeay`의 Google Cloud Console에서 합니다. 클라이언트 JSON은 `cuetube/data/`에 두면 서버가 자동으로
찾습니다 (git 제외, 권한 600). 비밀 값은 서버만 읽고 브라우저로 보내지 않습니다.

1. **API 및 서비스 → 라이브러리 → "YouTube Data API v3" 사용 설정** (안 하면 연결 후 "API가 사용 설정되어 있지 않아요").
2. **Google 인증 플랫폼(OAuth 동의 화면)**: 사용자 유형 **외부**, 게시 상태 **테스트**. 앱 이름·지원 이메일·개발자 연락처 입력.
3. **데이터 액세스(범위)**: `https://www.googleapis.com/auth/youtube.readonly` 하나만 추가.
4. **대상(테스트 사용자)**: 참가자 A·B가 로그인할 **Google 계정 이메일을 모두 추가**. 추가하지 않은 계정은 "액세스 차단됨".
5. **클라이언트**: **데스크톱 앱** 유형이면 Redirect URI를 따로 등록하지 않아도 `http://localhost:8000/api/oauth/youtube/callback`
   (루프백)을 받아 줍니다. `redirect_uri_mismatch`가 뜨면 **웹 애플리케이션** 유형 클라이언트를 새로 만들고 "승인된 리디렉션
   URI"에 위 주소를 정확히 넣은 뒤 그 JSON으로 교체하세요 (`data/`에 하나만 두거나 `YOUTUBE_OAUTH_CLIENT_FILE`로 지정).
6. 알아 둘 점: 테스트 상태 앱은 로그인 때 "Google에서 확인하지 않은 앱" 경고가 나옵니다(**계속** 선택). **새로고침 토큰이
   7일 후 만료**되어 그 뒤엔 다시 연결해야 합니다. 기본 할당량은 하루 10,000 단위, 한 사람 전체 읽기에 약 70 단위.
7. 계정 연결로 읽는 것은 **구독 채널·좋아요 영상·내 재생목록**뿐입니다(읽기 전용 권한 하나). 시청 기록·검색 기록·나중에 볼
   동영상은 YouTube API로 읽을 수 없습니다. 그래서 관심사의 **주 데이터는 Google Takeout 시청 기록**이고(5-1절), 계정 연결은
   보조 데이터로 같은 분석에 함께 들어갑니다. 토큰은 서버의 프로필 폴더에만(0600) 저장되고 화면·로그에 나오지 않습니다.
   **연결 해제**는 서버의 토큰을 지우고 Google에 권한 취소를 요청합니다. **해제하고 기록 삭제**는 계정으로 읽은 기록까지
   지웁니다. 화면에 Google의 답이 따로 표시됩니다: "권한도 취소했어요"(성공), "이미 만료되었거나 취소된 상태"(이미 없음),
   "확인하지 못했어요"(네트워크 오류 등 — 이때는 myaccount.google.com/permissions에서 직접 해제). 프로필 삭제도 같습니다.

## 5-1. Google Takeout 시청 기록 (관심사의 주 데이터)

참가자가 **본인 PC**에서 받아 대시보드 **프로필** 탭에 올립니다(화면에 같은 안내가 있습니다).

1. `takeout.google.com`에 본인 계정으로 로그인 → **모두 선택 해제** → **YouTube 및 YouTube Music**만 체크.
2. **포함된 모든 YouTube 데이터** → **기록**만 체크. 형식이 **HTML**인지 확인(JSON은 읽을 수 없음).
3. **내보내기 생성**(이메일 링크, 1회, .zip). 분석 기간(`PROFILE_PERIOD_*`)에 쓴 계정이어야 하고 시청 기록이 켜져 있어야 합니다.
4. 받은 zip을 **풀지 말고** 올립니다(풀렸다면 `시청 기록.html` / `watch-history.html`).

서버는 zip에서 시청 기록 파일만 읽고, 업로드 파일은 파싱이 끝나면 바로 지웁니다. **분석 기간 안의 기록**의 최소 정보(영상
제목·영상 ID·채널 이름/주소·시각·YouTube/Music 구분)만 프로필 DB에 저장하고, 광고·삭제된 영상·기간 밖 기록은 버립니다.
"저장된 시청 기록 삭제"로 이 기록만 지울 수 있습니다(관심사와 답은 남음). 예전 `tools/takeout_extract.py` 추출 JSON은 더 이상
받지 않습니다.

## 6. 실행

```bash
# (이미 실행 중인지 먼저 확인: 남의 인스턴스는 끄지 않습니다)
ss -ltnp | grep -E ':8000|:11435'

cd ~/projects/termproj/cuetube/backend && .venv/bin/python -m app
# 로그에서 "stt ready ... cuda:1", "diarization ready ... cuda:2" 확인
```

- 포트가 이미 쓰이면 다른 포트를 씁니다: `CUETUBE_PORT=8001 .venv/bin/python -m app` (아래 터널도 8001로).
- 상태 확인: `curl -s localhost:8000/api/health`
- 개발 서버(선택): `cd frontend && npm run dev` → http://127.0.0.1:5173 (`/api`와 WebSocket은 8000으로 프록시)

### 6-1. 이름 변경 뒤 처음 업데이트할 때 (TopicFlow → CueTube, 2026-12-17)

코드 폴더가 `topicflow/`에서 `cuetube/`로 바뀌었습니다. `git pull`은 git이 관리하는 파일만 옮기므로, `.env`, `.venv`,
`.venv-diar`, `backend/data/`(세션 DB·프로필), `data/`(OAuth 클라이언트), `node_modules`, `dist`는 스크립트로 옮깁니다.
파일 이름만 바꾸고(복사 없음) 덮어쓰지 않습니다. 양쪽에 다 있는 항목은 `topicflow/`에 남기고 목록으로 알려 줍니다.

```bash
pkill -u "$USER" -f "^.venv/bin/python -m app$"                      # 서버부터 끄기
cd ~/projects/termproj && git pull --ff-only origin feat/term-refactor
python3 cuetube/scripts/move_from_topicflow.py --dry-run              # 무엇을 옮길지 보기만
python3 cuetube/scripts/move_from_topicflow.py                        # 옮기기 (다 옮기면 topicflow/는 사라짐)
cd cuetube/frontend && npm run build
cd ../backend && nohup .venv/bin/python -m app > server.log 2>&1 &
```

- `.env`의 예전 이름(`TOPICFLOW_...`)도 그대로 읽습니다. 둘 다 있으면 새 이름(`CUETUBE_...`)이 이깁니다. 바꾸려면
  `sed -i 's/^TOPICFLOW_/CUETUBE_/' backend/.env`. `python -m app.login`은 예전 이름의 줄을 새 이름으로 고쳐 씁니다.
- 세션 DB는 `backend/data/cuetube.db`가 없고 `topicflow.db`만 있으면 `topicflow.db`를 그대로 씁니다(옮기지 않음).
  `.env`에 `SESSION_DB_PATH`를 적어 두었다면 그 경로를 그대로 씁니다.
- 브라우저 로그인과 휴대폰 연결은 유지됩니다(예전 저장 이름을 새 이름으로 옮김).
- 옮긴 venv는 `.venv/bin/python -m ...`으로 실행하면 됩니다. `pip`·`pytest` 같은 bin 스크립트에는 예전 경로가 남아
  있으니 `.venv/bin/python -m pip`처럼 쓰세요.

## 7. 노트북·휴대폰 연결

서버는 `127.0.0.1`에만 열립니다. **사용자 인증이 없으므로** 포트 포워딩으로만 접근합니다. `0.0.0.0` 바인딩, `vite --host`,
공유기 포트포워딩, ngrok·`tailscale funnel` 같은 공개 터널은 쓰지 마세요.

**노트북 (진행 화면)**

```bash
ssh -N -L 8000:127.0.0.1:8000 <user>@<gpu-server>
```

Chrome에서 **http://localhost:8000** → 로그인 계정을 설정했다면 아이디·비밀번호로 로그인합니다. 설정하지 않았다면 "접근 토큰 필요" 화면에 `CUETUBE_ACCESS_TOKEN` 값을 한 번 붙여 넣습니다
(VS Code 터미널에서 `grep CUETUBE_ACCESS_TOKEN ~/projects/termproj/cuetube/backend/.env`로 확인. 채팅·문서에 붙여 넣지 마세요).

**휴대폰 (참가자 화면)** — 마이크는 `localhost` 주소에서만 켜집니다.

- 안드로이드: 아래 **안드로이드 연결**대로 USB로 한 번 연결한 뒤 선을 뽑고 Wi-Fi로 씁니다.
- 아이폰·아이패드: SSH 앱(Termius 등)의 Local Port Forwarding `8000 → 127.0.0.1:8000` (아이폰에는 adb가 없어 USB 방식이 안 됨)

**안드로이드 연결 (USB로 시작 → 선 뽑기)**

`adb reverse`는 휴대폰의 `localhost:8000`을 노트북의 `localhost:8000`(= SSH 터널 → 서버)으로 이어 줍니다. USB 선 위에서만
동작하므로, 처음에 USB로 adb를 Wi-Fi 모드로 바꾼 뒤 선을 뽑고 Wi-Fi 위에서 다시 `adb reverse`를 겁니다.

준비(한 번만): 휴대폰 **설정 → 휴대전화 정보 → 소프트웨어 정보 → 빌드번호**를 7번 눌러 개발자 옵션을 켜고,
**개발자 옵션 → USB 디버깅**을 켭니다. 노트북에는 adb가 필요합니다(macOS: `brew install android-platform-tools`).

1. 노트북과 휴대폰을 **같은 Wi-Fi**에 연결하고, 노트북의 SSH 터널(`ssh -N -L 8000:127.0.0.1:8000 …`)을 켜 둡니다.
2. USB 선으로 연결 → 휴대폰의 "USB 디버깅을 허용할까요?"에서 **허용**(이 컴퓨터 항상 허용 체크).
3. 노트북에서:
   ```bash
   adb devices                              # 휴대폰이 device로 보이는지
   adb shell ip -f inet addr show wlan0     # 휴대폰 Wi-Fi IP (inet 192.168.x.x). 설정 → Wi-Fi → 연결된 네트워크에서도 보임
   adb tcpip 5555                           # adb를 Wi-Fi 모드로
   adb connect <휴대폰 IP>:5555
   ```
4. **USB 선을 뽑습니다.** `adb devices`에 `<휴대폰 IP>:5555  device` 한 줄만 남았는지 확인.
5. `adb reverse tcp:8000 tcp:8000` (선을 뽑은 **뒤**, Wi-Fi 연결 위에서 실행)
6. 대시보드 **📱 휴대폰 연결** QR을 휴대폰 카메라로 스캔.

- 다시 USB가 필요한 때: 휴대폰 재부팅, USB 디버깅을 껐다 켬 → 2~5단계를 다시. Wi-Fi가 잠깐 끊긴 정도면
  `adb connect <휴대폰 IP>:5555` 후 `adb reverse tcp:8000 tcp:8000`만 다시 하면 됩니다(IP가 바뀌었으면 새 IP로).
- USB가 아예 없을 때(안드로이드 11 이상): **개발자 옵션 → 무선 디버깅 → 페어링 코드로 기기 페어링** → `adb pair <IP>:<페어링 포트>`
  → `adb connect <IP>:<무선 디버깅 화면의 포트>` → 5단계부터 같음.
- 보안: Wi-Fi 모드의 adb는 이미 "허용"한 컴퓨터만 받지만, 공용 Wi-Fi에서는 쓰지 말고 시연이 끝나면 USB 디버깅을 끄세요
  (또는 `adb usb`). 서버는 여전히 `127.0.0.1`에만 열려 있고 노트북도 아무 포트를 열지 않습니다.
- 확인: `adb reverse --list`에 `tcp:8000 tcp:8000`이 보이면 정상. 휴대폰 Chrome에서 `http://localhost:8000/#phone`이 열리면 통로가 살아 있는 것.

포워딩을 켠 뒤, 노트북 대시보드 **진행** 탭의 세션 칸에서 **📱 휴대폰 연결**을 누르면 큰 QR 코드가 뜹니다. 휴대폰 카메라로
스캔해 링크를 열면 바로 그 세션의 대화 화면이 열립니다(주소 입력 불필요). QR이 안 되면 QR 아래 6자리 코드를 휴대폰
`http://localhost:8000/#phone`에 입력해도 됩니다.

- QR은 **5분 동안 한 번만** 유효합니다(`MOBILE_JOIN_TTL_S`). **새 QR**을 누르거나 창을 닫으면 이전 QR은 바로 무효가 됩니다.
- 휴대폰은 **그 세션 하나에만** 연결됩니다(대화 시작/일시정지, 음성, 주제·추천 카드, "왜?", 그 세션 기록). 대시보드, 세션 목록,
  새 세션, 프로필, YouTube 근거 기록, 기기 관리는 서버가 거부합니다(403). 관심사 확인·YouTube 연결은 노트북 **프로필** 탭에서 합니다.
- 연결은 새로고침·화면 잠금·서버 재시작 뒤에도 같은 세션으로 돌아옵니다. 12시간 뒤 만료되고(`MOBILE_ACCESS_TTL_S`), 대시보드
  세션 칸이나 **기기** 탭의 **연결 해제**로 즉시 끊을 수 있습니다(열려 있던 화면과 마이크도 바로 끊김).
- 대시보드에서 **새 세션**을 만들면 휴대폰은 이전 세션(끝난 기록)에 남습니다. 새 세션의 QR을 다시 스캔하세요.
- 접근 토큰은 휴대폰에 입력하지 않습니다. 이전 6자리 "기기 연결"로 연결했던 휴대폰은 QR을 한 번 다시 스캔해야 합니다.

**QR 주소와 네트워크**: QR에는 대시보드를 연 주소(`http://localhost:8000`)가 들어갑니다. 휴대폰은 위의 `adb reverse`(USB 또는 Wi-Fi adb)
(또는 SSH 앱 포워딩)로 같은 `localhost:8000`에 닿고, 브라우저는 `localhost`를 보안 컨텍스트로 보므로 마이크가 켜집니다.
같은 Wi-Fi의 노트북 IP(`http://192.168.x.x`)는 마이크가 막히고(HTTPS 필요) 서버를 네트워크에 노출하므로 기본값으로 쓰지 않습니다.
HTTPS 리버스 프록시나 터널을 쓰려면 먼저 보안 검토와 승인을 받은 뒤 `MOBILE_BASE_URL=https://…`로 QR 주소를 바꿉니다.

## 8. 세션과 기록

- 세션은 서버 DB(`backend/data/cuetube.db`, 권한 0600, git 제외)에 저장됩니다: 확정 전사, 추천과 그 근거, 세션 기록.
  원본 음성과 목소리 특징은 저장하지 않습니다.
- 휴대폰과 대시보드는 항상 서버의 **현재 세션**을 보여 줍니다. 새로고침·재접속·서버 재시작으로 세션이 바뀌지 않고,
  **새 세션** 버튼을 눌렀을 때만 바뀝니다(이전 세션은 끝난 기록으로 남음).
- 서버를 다시 시작하면 마이크 연결만 다시 하면 됩니다(휴대폰에서 "대화 이어가기"). 목소리 등록은 선택이에요(추천은
  등록 없이도 두 프로필을 씀). 새 세션은 지난번 두 사람의 프로필로 시작합니다.
- 기록 삭제: 대시보드 **기록** → 세션 → **완전히 삭제**(되돌릴 수 없음). 다른 DB 파일을 쓰려면 `SESSION_DB_PATH`.

## 9. 문제 해결

| 증상 | 원인과 해결 |
|---|---|
| 휴대폰에서 페이지가 안 열리고 서버 로그에 `Invalid HTTP request received` | 브라우저가 `https://`로 접속함. `http://localhost:8000/#phone`을 직접 입력. 안드로이드 Chrome "항상 보안 연결 사용", Safari "HTTPS 우선" 설정을 끔 |
| 서버가 바로 꺼지고 로그에 `Not starting: A Claude API key is set but CUETUBE_ACCESS_TOKEN is not` | `.env`에 Claude 키만 있고 접근 토큰이 없음. `CUETUBE_ACCESS_TOKEN`을 넣거나(§3-1) 키를 지움 |
| 노트북에 "접근 토큰 필요"가 반복됨 | 6자리 코드가 아니라 `.env`의 `CUETUBE_ACCESS_TOKEN` 값을 넣어야 함 |
| QR을 스캔했는데 페이지가 안 열림 | 휴대폰의 `adb reverse tcp:8000 tcp:8000`(또는 SSH 앱 포워딩)이 꺼져 있음. 켠 뒤 다시 스캔 |
| 선을 뽑았더니 휴대폰 화면이 끊김 | `adb reverse`를 USB 연결 위에서 걸었음. `adb connect <휴대폰 IP>:5555` 후 선을 뺀 상태에서 `adb reverse tcp:8000 tcp:8000`을 다시 |
| `adb connect`가 `failed to connect` / `unable to connect` | 휴대폰이 재부팅됐거나 다른 Wi-Fi. 같은 Wi-Fi인지 확인하고 USB로 다시 꽂아 `adb tcpip 5555`부터. 학교·공용 Wi-Fi는 기기끼리 통신을 막을 수 있음 → 노트북 핫스팟에 휴대폰을 연결 |
| `adb devices`에 같은 휴대폰이 두 줄 (USB + IP) | 선이 아직 꽂혀 있음. 선을 뽑거나 `adb -s <휴대폰 IP>:5555 reverse tcp:8000 tcp:8000` |
| 휴대폰에 "노트북 화면의 QR 코드를 스캔하세요"가 다시 나옴 | 대시보드에서 연결을 해제했거나, 12시간이 지나 만료됐거나, 브라우저 데이터가 지워짐. 새 QR을 스캔 |
| "QR 코드가 만료" / "이미 사용한 QR" | QR은 5분, 한 번만 유효. 대시보드에서 **새 QR** |
| "잘못된 QR·코드 시도가 너무 많아요" | 1분에 20번 넘게 틀림. 1분 뒤 다시 시도 |
| 휴대폰에 "이 대화는 노트북에서 끝났어요" | 대시보드에서 세션을 끝내거나 새 세션을 만듦. 새 세션의 QR을 스캔 |
| "진행 중인 세션이 없어요" (대시보드) | 현재 세션이 없음(끝났거나 아직 없음). **새 세션 만들기**, 또는 **기록**에서 끝나지 않은 세션을 **이어가기** |
| 휴대폰 상태가 "일시정지" | 마이크 연결이 끊김(화면 잠금, 새로고침, 서버 재시작). **대화 이어가기**(목소리 등록은 필요하면 다시) |
| 마이크가 켜지지 않음 | QR 주소가 `https`도 `localhost`도 아님(`MOBILE_BASE_URL` 확인), 또는 권한 거부. 브라우저 사이트 설정에서 마이크 허용 |
| 화자가 계속 `확인 불가` / "화자 1·2" | 목소리 등록 전이거나 두 사람이 겹쳐 말함. 휴대폰에서 목소리 등록, 또는 대시보드 **상태 → 목소리**에서 **목소리 1 → (이름)** (음성 연결이 새로 시작되면 다시) |
| 추천이 느림 (20–30 s) | 시스템 Ollama가 GPU 0에서 붐빔. 4절의 개인 인스턴스 사용 |
| YouTube 연결 후 "액세스 차단됨" | 그 계정이 OAuth 테스트 사용자 목록에 없음 (5절 4) |
| `redirect_uri_mismatch` | 5절 5 |
