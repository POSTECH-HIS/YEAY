# 설치와 설정 (SETUP)

서버 설치, `.env` 설정, Google OAuth(YouTube 계정 연결), 노트북·휴대폰 연결 방법입니다. 시연 순서는 [`DEMO.md`](DEMO.md),
구조는 [`ARCHITECTURE.md`](ARCHITECTURE.md)를 보세요.

## 1. 필요한 것

- Python 3.11, Node.js 20 이상
- NVIDIA GPU 드라이버 (시스템 CUDA 툴킷은 필요 없음. CUDA 라이브러리는 pip 휠로 설치)
- Ollama와 모델: `ollama pull qwen2.5:7b-instruct`
- GPU 메모리: STT 약 2.4 GB, 화자 분리 약 1.3 GB, (선택) 추천용 개인 LLM 약 6 GB

## 2. 설치

```bash
cd ~/projects/termproj/topicflow

# 1) 백엔드 (FastAPI, faster-whisper, Silero VAD)
python3 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements.lock -r backend/requirements-dev.txt
backend/.venv/bin/pip install -r backend/requirements-cuda.txt      # GPU 서버: CUDA 12 cuBLAS/cuDNN 휠

# 2) 화자 분리 워커 (NeMo/PyTorch는 이 venv에만. backend/.venv에는 절대 설치하지 않음)
python3 -m venv backend/.venv-diar
backend/.venv-diar/bin/pip install Cython packaging
backend/.venv-diar/bin/pip install -r backend/requirements-diar.txt --extra-index-url https://download.pytorch.org/whl/cu128

# 3) 프론트엔드
cd frontend && npm ci && npm run build && cd ..

# 4) 설정 (backend/.env는 git에 올리지 않음)
cp .env.example backend/.env
```

모델 파일은 첫 실행 때 Hugging Face에서 받고(약 2 GB), 이후에는 캐시에서 네트워크 없이 로드합니다.

## 3. `backend/.env` 핵심 설정

모든 키와 기본값은 `topicflow/.env.example`에 있습니다. 꼭 정할 것:

| 키 | 값 | 설명 |
|---|---|---|
| `TOPICFLOW_ACCESS_TOKEN` | `python3 -c "import secrets; print(secrets.token_urlsafe(32))"` | 실제 YouTube 데이터·프로필 기능은 이 값이 있을 때만 켜집니다. 노트북 브라우저에 한 번 붙여 넣습니다 (휴대폰은 기기 연결 코드 사용) |
| `STT_DEVICE_INDEX` | 빈 GPU 번호 | 이 서버: `1` |
| `DIAR_DEVICE_INDEX` | 빈 GPU 번호 | 이 서버: `2` |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` (시스템) 또는 `http://127.0.0.1:11435` (개인 인스턴스) | 아래 4절 |
| `YOUTUBE_OAUTH_CLIENT_FILE` | 비워 두면 `topicflow/data/client_secret_*.json` 하나를 자동 사용 | 5절 |

**GPU 배치 (이 서버)**: GPU 0은 다른 작업과 시스템 Ollama가 쓰고 있어 피합니다. GPU 1 = STT, GPU 2 = 화자 분리
(+ 여유가 있으면 추천용 개인 LLM). 시작 전에 `nvidia-smi`로 여유 메모리를 확인하세요.

## 4. (선택) 추천용 개인 LLM 인스턴스

시스템 Ollama(GPU 0)는 붐벼서 추천 한 번에 10–30 s가 걸립니다. GPU 2에 여유(약 6 GB)가 있으면 같은 모델 파일을 읽는
개인 인스턴스를 띄울 수 있습니다. 시스템 서비스는 건드리지 않습니다.

```bash
cd ~/projects/termproj/topicflow && scripts/run_llm.sh        # GPU 2, 127.0.0.1:11435, 포그라운드 (Ctrl-C로 종료)
# backend/.env: OLLAMA_BASE_URL=http://127.0.0.1:11435
```

스크립트는 시작 전에 포트, ollama, 모델 파일, GPU 여유 메모리를 확인합니다.

## 5. Google OAuth (YouTube 계정 연결)

프로젝트 `postech-404-yeay`의 Google Cloud Console에서 합니다. 클라이언트 JSON은 `topicflow/data/`에 두면 서버가 자동으로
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
7. 시청 기록은 YouTube API로 읽을 수 없습니다. 필요하면 **관심사 프로필**(대시보드 **프로필** 탭) 화면에서 같은 프로필에 Takeout 추출
   파일을 추가로 가져옵니다 (`tools/takeout_extract.py`를 **본인 컴퓨터에서** 실행해 최소 정보만 추출).

## 6. 실행

```bash
# (이미 실행 중인지 먼저 확인: 남의 인스턴스는 끄지 않습니다)
ss -ltnp | grep -E ':8000|:11435'

cd ~/projects/termproj/topicflow/backend && .venv/bin/python -m app
# 로그에서 "stt ready ... cuda:1", "diarization ready ... cuda:2" 확인
```

- 포트가 이미 쓰이면 다른 포트를 씁니다: `TOPICFLOW_PORT=8001 .venv/bin/python -m app` (아래 터널도 8001로).
- 상태 확인: `curl -s localhost:8000/api/health`
- 개발 서버(선택): `cd frontend && npm run dev` → http://127.0.0.1:5173 (`/api`와 WebSocket은 8000으로 프록시)

## 7. 노트북·휴대폰 연결

서버는 `127.0.0.1`에만 열립니다. **사용자 인증이 없으므로** 포트 포워딩으로만 접근합니다. `0.0.0.0` 바인딩, `vite --host`,
공유기 포트포워딩, ngrok·`tailscale funnel` 같은 공개 터널은 쓰지 마세요.

**노트북 (진행 화면)**

```bash
ssh -N -L 8000:127.0.0.1:8000 <user>@<gpu-server>
```

Chrome에서 **http://localhost:8000** → "접근 토큰 필요" 화면에 `TOPICFLOW_ACCESS_TOKEN` 값을 한 번 붙여 넣습니다
(VS Code 터미널에서 `grep TOPICFLOW_ACCESS_TOKEN ~/projects/termproj/topicflow/backend/.env`로 확인. 채팅·문서에 붙여 넣지 마세요).

**휴대폰 (참가자 화면)** — 마이크는 `localhost` 주소에서만 켜집니다.

- 안드로이드 (USB): 휴대폰 USB 디버깅 켜기 → 노트북에서 `adb reverse tcp:8000 tcp:8000`
- 아이폰·아이패드: SSH 앱(Termius 등)의 Local Port Forwarding `8000 → 127.0.0.1:8000`

휴대폰 브라우저 주소창에 **`http://localhost:8000/#phone`** 을 직접 입력합니다(`http://` 필수). 처음 한 번만
**기기 연결**을 합니다: 노트북 대시보드 **기기** 탭 → **연결 코드 만들기** → 휴대폰에 6자리 코드 입력. 이후 이 휴대폰은
새로고침·화면 잠금·서버 재시작 뒤에도 연결된 상태로 남습니다(대시보드 **기기** 탭에서 해제 가능). 접근 토큰은 휴대폰에
입력하지 않습니다.

## 8. 세션과 기록

- 세션은 서버 DB(`backend/data/topicflow.db`, 권한 0600, git 제외)에 저장됩니다: 확정 전사, 추천과 그 근거, 세션 기록.
  원본 음성과 목소리 특징은 저장하지 않습니다.
- 휴대폰과 대시보드는 항상 서버의 **현재 세션**을 보여 줍니다. 새로고침·재접속·서버 재시작으로 세션이 바뀌지 않고,
  **새 세션** 버튼을 눌렀을 때만 바뀝니다(이전 세션은 끝난 기록으로 남음).
- 서버를 다시 시작하면 마이크 연결과 목소리 등록만 다시 하면 됩니다(휴대폰에서 "대화 이어가기" → A·B 목소리 등록).
- 기록 삭제: 대시보드 **기록** → 세션 → **완전히 삭제**(되돌릴 수 없음). 다른 DB 파일을 쓰려면 `SESSION_DB_PATH`.

## 9. 문제 해결

| 증상 | 원인과 해결 |
|---|---|
| 휴대폰에서 페이지가 안 열리고 서버 로그에 `Invalid HTTP request received` | 브라우저가 `https://`로 접속함. `http://localhost:8000/#phone`을 직접 입력. 안드로이드 Chrome "항상 보안 연결 사용", Safari "HTTPS 우선" 설정을 끔 |
| 노트북에 "접근 토큰 필요"가 반복됨 | 6자리 코드가 아니라 `.env`의 `TOPICFLOW_ACCESS_TOKEN` 값을 넣어야 함 |
| 휴대폰에 "이 휴대폰 연결하기"가 다시 나옴 | 대시보드에서 연결을 해제했거나 브라우저 데이터가 지워짐. **기기** 탭에서 새 코드를 만들어 입력 |
| "연결 코드가 맞지 않거나 만료" | 코드는 10분, 한 번만 유효. 새 코드를 만들어 입력 |
| "잘못된 코드가 너무 많이 입력됐어요" | 1분에 20번 넘게 틀림. 1분 뒤 다시 시도 |
| "진행 중인 대화가 없어요" | 현재 세션이 없음(끝났거나 아직 없음). **새 세션 만들기**, 또는 **기록**에서 끝나지 않은 세션을 **이어가기** |
| 휴대폰 상태가 "일시정지" | 마이크 연결이 끊김(화면 잠금, 새로고침, 서버 재시작). **대화 이어가기**를 누르고 목소리를 다시 등록 |
| 마이크가 켜지지 않음 | `localhost`가 아닌 주소로 접속했거나 권한 거부. 브라우저 사이트 설정에서 마이크 허용 |
| 화자가 계속 `확인 불가` | 목소리 등록 전이거나 두 사람이 겹쳐 말함. 휴대폰에서 A, B 목소리 등록을 다시 함 (음성 연결이 새로 시작되면 다시 등록 필요) |
| 추천이 느림 (20–30 s) | 시스템 Ollama가 GPU 0에서 붐빔. 4절의 개인 인스턴스 사용 |
| YouTube 연결 후 "액세스 차단됨" | 그 계정이 OAuth 테스트 사용자 목록에 없음 (5절 4) |
| `redirect_uri_mismatch` | 5절 5 |
