# YEAY · CueTube

(2026-12-17까지의 이름은 TopicFlow였습니다. 이전 설치를 업데이트할 때는 [`docs/SETUP.md`](docs/SETUP.md) 6-1절.)

**두 사람의 YouTube 관심사 + 실시간 대화 맥락 → 개인화된 대화 주제 추천.**
CSED404 Mobile & Ubiquitous Computing 텀프로젝트입니다.

휴대폰 한 대가 마주 앉은 두 사람의 대화를 듣습니다. 서버가 실시간으로 전사하고, 누가 말했는지 자동으로 구분하고(목소리
등록은 선택), 지금 대화와 각자의 YouTube 관심사가 이어지는 지점에서 다음에 이야기할 만한 주제를 1~3개 추천합니다.
노트북은 같은 세션을 받아 두 사람의 관심사 지도, 주제 흐름, 추천 근거를 보여 주는 진행·설명 화면입니다.

## 기능

| 영역 | 내용 |
|---|---|
| YouTube 관심사 | 각자의 **Google Takeout 시청 기록**(주 데이터) + Google OAuth 2.0(`youtube.readonly`) 계정 연결(구독·좋아요·내 재생목록, 보조) → 팀원의 **Interest Profiler**(채널·영상·YouTube Music 아티스트를 본 날 수로 집계, 로컬 `qwen3:8b`로 추론, 같은 대상 합치기, 문화권 묶음)로 관심사 프로필 생성. 관심사마다 실제 근거 기록(본 날 수·횟수·링크)과 근거 등급. |
| 관심사 확인 | 각자 추론된 관심사마다 **맞아요 / 아니에요 / 잘 모르겠어요** (+ **숨기기**) — 저장되고 언제든 바꿀 수 있으며, "아니에요"·숨긴 관심사는 추천에 쓰지 않음. 분석·수정마다 새 프로필 버전(이전 버전 보존), 추천마다 사용한 버전 기록 |
| 실시간 대화 | 휴대폰 마이크 → 실시간 STT(faster-whisper) → 자동 화자 분리(Streaming Sortformer) → A / B / 확인 불가(U) |
| 추천 | 대화 맥락 기반 + 두 사람의 관심사 중 지금 대화와 연결되는 것만 사용, 카드마다 근거(대화 발화·관심사·출처) 추적, 실시간 갱신 |
| 휴대폰 `#phone` | 대시보드의 **QR 코드를 스캔**해 그 세션 하나에만 참여 → **대화**(시작/일시정지, 현재 주제, 추천 카드 최대 3개와 한 줄 이유·"왜?", 카드마다 "이 얘기 했어요 / 넘길게요") · **기록**(그 세션). 운영자 화면·다른 세션·프로필은 서버가 막음 |
| 대시보드 `#operator` | **프로필**(데이터·분석: Takeout·YouTube 연결 → 관심사 확인 → **관심사 지도**: 분류별 구역·관심사별 칸·실제 재생 기록 점·확대·검색 → 버전) · **진행**(**참가자 화면**: 지금 주제와 카드만 / **운영자 화면**: 개요·**📱 휴대폰 연결**(QR)·실시간 전사·주제 흐름·추천) · **기록** · **기기** (주소 `#operator`는 진행 탭을 엽니다) |
| 세션 | 서버 DB에 영구 저장. 휴대폰과 대시보드가 같은 현재 세션을 실시간 공유하고, 새로고침·재접속·서버 재시작 뒤에도 그대로. 새 세션은 직접 만들 때만 |

모든 음성 인식·화자 분리·언어 모델 추론은 연구실 GPU 서버 안에서만 실행됩니다. 원본 음성과 목소리 특징은 저장하지
않습니다. 확정된 전사와 추천은 서버의 비공개 DB(`backend/data/cuetube.db`)에만 저장되고 세션별로 삭제할 수 있습니다.

## 빠른 실행

이미 설치된 서버에서 (처음 설치는 [`docs/SETUP.md`](docs/SETUP.md)):

```bash
# 서버
cd ~/projects/termproj/cuetube/frontend && npm run build
cd ../backend && .venv/bin/python -m app            # 127.0.0.1:8000

# 노트북
ssh -N -L 8000:127.0.0.1:8000 <user>@<gpu-server>   # → Chrome http://localhost:8000 (접근 토큰 한 번 입력)

# 휴대폰 (안드로이드: USB로 한 번 연결한 뒤 선을 뽑고 Wi-Fi로. 자세히는 SETUP 7절)
adb tcpip 5555                                       # USB 연결 상태에서
adb connect <휴대폰 Wi-Fi IP>:5555                   # 그다음 USB 선을 뽑아도 됨
adb reverse tcp:8000 tcp:8000                        # → 대시보드 '📱 휴대폰 연결'의 QR을 휴대폰 카메라로 스캔
```

## 문서

| 문서 | 내용 |
|---|---|
| [`docs/SETUP.md`](docs/SETUP.md) | 설치, `.env`, Google OAuth, 서버 실행, 노트북·휴대폰 연결, 문제 해결 |
| [`docs/DEMO.md`](docs/DEMO.md) | 최종 시연 순서 |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | 시스템 구조, 모듈, API, 데이터 흐름, 보안, 설계 결정 (영문) |
| [`docs/TESTING.md`](docs/TESTING.md) | 검증 방법과 결과 (영문) |
| [`CLAUDE.md`](CLAUDE.md) | 개발 규칙 (Claude Code용) |

## 저장소 구조

```
cuetube/
├── backend/app/     FastAPI: chat(공유 세션) · topics(추천·근거) · profiler(관심사 추론) · usermodel·profile(관심사 프로필) · youtube(OAuth) · voice(음성)
├── backend/diar/    화자 분리 워커 (backend/.venv-diar)
├── backend/tests/   단위 테스트 + 통합 테스트(-m integration: 실제 모델·GPU)
├── frontend/src/    React 19 + Vite + TypeScript (#phone, #operator, #profile)
└── scripts/         개인 LLM 실행, 평가 음성 내려받기, 음성 벤치마크, 추천 골든 회귀 테스트, 시연 영상 제작(demo_video/)
```

예전 연구용 기능(대화 단서 엔진, Cue/Evolution Explorer, Live Voice Lab 등)과 그 보존용 `archive/*` 태그는 2026-11-20에
삭제했습니다(사용자 결정). 텀프로젝트 앱에 필요 없는 코드는 저장소에 남기지 않습니다.
브랜치는 `main`(안정)과 `feat/term-refactor`(작업 중) 두 개만 씁니다. 팀원 브랜치 `feat/interest-profiler`의 관심사 추론 엔진은
`backend/app/profiler/`로 옮겨 기존 YouTube 관심사 구현을 대체했습니다(2026-11-18).
