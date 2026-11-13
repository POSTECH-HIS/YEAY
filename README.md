# YEAY · TopicFlow

**두 사람의 YouTube 관심사 + 실시간 대화 맥락 → 개인화된 대화 주제 추천.**
CSED404 Mobile & Ubiquitous Computing 텀프로젝트입니다.

휴대폰 한 대가 마주 앉은 두 사람의 대화를 듣습니다. 서버가 실시간으로 전사하고, 누가 말했는지 자동으로 구분하고(처음
한 번 목소리 등록), 지금 대화와 각자의 YouTube 관심사가 이어지는 지점에서 다음에 이야기할 만한 주제를 1~3개 추천합니다.
노트북은 같은 세션을 받아 두 사람의 관심사 지도, 주제 흐름, 추천 근거를 보여 주는 진행·설명 화면입니다.

## 기능

| 영역 | 내용 |
|---|---|
| YouTube 연동 | Google OAuth 2.0(`youtube.readonly`)으로 참가자 A·B 각자 계정 연결 → 구독 채널·좋아요 영상·내 재생목록 수집 → 로컬 LLM으로 관심사 추론(근거 기록·신뢰도). Takeout 가져오기, 시연용 DEMO 데이터는 실제 데이터와 구분 표시 |
| 실시간 대화 | 휴대폰 마이크 → 실시간 STT(faster-whisper) → 자동 화자 분리(Streaming Sortformer) → A / B / 확인 불가(U) |
| 추천 | 대화 맥락 기반 + 두 사람의 관심사 중 지금 대화와 연결되는 것만 사용, 카드마다 근거(대화 발화·관심사·출처) 추적, 실시간 갱신 |
| 휴대폰 화면 `#phone` | 6자리 참여 코드로 참여, 대화 시작/중지, 간결한 추천 카드와 "왜 이 주제인지" |
| 노트북 화면 `#operator` | Interest Universe, Live Topic Radar, Dual-Person Reveal, 실시간 전사, 추천 근거, 참가자 데이터 연결 |
| 공유 세션 | 휴대폰과 노트북이 같은 세션 상태를 실시간으로 공유(생성·참여·종료·재접속) |

모든 음성 인식·화자 분리·언어 모델 추론은 연구실 GPU 서버 안에서만 실행됩니다. 원본 음성과 전사는 디스크에 저장하지
않습니다.

## 빠른 실행

이미 설치된 서버에서 (처음 설치는 [`docs/SETUP.md`](docs/SETUP.md)):

```bash
# 서버
cd ~/projects/termproj/topicflow/frontend && npm run build
cd ../backend && .venv/bin/python -m app            # 127.0.0.1:8000

# 노트북
ssh -N -L 8000:127.0.0.1:8000 <user>@<gpu-server>   # → Chrome http://localhost:8000 (접근 토큰 한 번 입력)

# 휴대폰 (안드로이드 USB)
adb reverse tcp:8000 tcp:8000                        # → http://localhost:8000/#phone (6자리 참여 코드 입력)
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
topicflow/
├── backend/app/     FastAPI: chat(공유 세션) · topics(추천·근거) · usermodel·profile(관심사) · youtube(OAuth) · voice(음성)
├── backend/diar/    화자 분리 워커 (backend/.venv-diar)
├── backend/tests/   단위 테스트 + 통합 테스트(-m integration: 실제 모델·GPU)
├── frontend/src/    React 19 + Vite + TypeScript (#phone, #operator, #profile)
├── scripts/         추천용 개인 LLM 실행, 평가 음성 내려받기, 음성 벤치마크, 추천 골든 회귀 테스트
└── tools/           Takeout 추출기 (참가자 본인 컴퓨터에서 실행)
```

이 저장소의 예전 연구용 기능(대화 단서 엔진, Cue/Evolution Explorer, Live Voice Lab 등)은 브랜치
`research/topicflow-full`(태그 `archive/research-full-2026-11-13`)에 그대로 보존되어 있습니다.
