# 🚀 AI 쇼츠 자동화 프로젝트 진행 상황판

## 🛠️ Current Tech Stack & Configuration
- Backend: FastAPI (Python 3.12, Uvicorn, OpenAI, ElevenLabs, FFmpeg)
- Frontend: React (Vite, TypeScript, TailwindCSS v3)
- Env Check: OpenAI Key, ElevenLabs Key (수십 개 Voice IDS 쉼표 분리 처리 완료)
- FFmpeg: 자동 설치 완료 (~/ffmpeg/bin/ffmpeg.exe)

## 📌 현재 완료된 작업 (Done)
- [x] 프로젝트 초기 환경 설정 및 폴더 구조 생성
- [x] .env 환경 변수 설계 및 다중 보이스 ID 포맷 지정 (`ELEVENLABS_VOICE_IDS`)
- [x] JSON 데이터를 기반으로 한 이미지 생성 및 로컬 다운로드 모듈 구현 (1단계 완료)
  - `POST /api/generate/images` 엔드포인트 구현 및 테스트 완료
  - `gpt-image-2` 모델을 통한 9:16 비율 이미지 생성 연동 완료
  - 병렬 처리 및 로컬 다운로드 기능 구현 완료
- [x] TTS 오디오 생성 모듈 구현 (2단계 완료)
  - ElevenLabs `eleven_flash_v2_5` 모델 연동
  - 음성 ID 선택 기능 (voice_id 파라미터)
  - 오디오 길이 자동 측정 (mutagen MP3 + ffprobe 폴백)
  - 빈 나레이션 → 무음 파일 자동 생성 폴백 처리
- [x] FFmpeg 비디오 합성 파이프라인 구현 (3단계 완료)
  - Ken Burns (zoom-in/zoom-out) 효과 장면별 교차 적용
  - CJK 호환 자막 오버레이 (Malgun Gothic 폰트, 외곽선+그림자)
  - TTS 오디오 길이 기반 자동 노출시간 매칭
  - 개별 장면 클립 생성 → concat 최종 합성
  - 자막 에러 시 무자막 폴백 렌더링
- [x] 전체 파이프라인 오케스트레이션 구현
  - `POST /api/generate/stream` — 주제 입력 → 최종 MP4 (SSE 진행률)
  - `POST /api/generate/from-json` — JSON 대본 입력 → 최종 MP4 (SSE 진행률)
  - `GET /api/generate/voices` — 사용 가능한 보이스 목록 조회
  - CLI 실행기: `python run_pipeline.py --topic "주제" --lang ko`
- [x] 프론트엔드 프리미엄 UI 구현 (성우, BGM 및 전환 효과 선택 기능 고도화)
  - Tailwind CSS v3 & Glassmorphism 디자인 토큰 적용
  - 성우 ID 자동 조회 & 드롭다운 선택 기능 추가 (고급 옵션)
  - 배경음악(BGM) 선택 (베토벤 월광 소나타 및 무음 옵션) 및 전환 효과(교차 페이드 vs 컷 전환) 설정 폼 추가
  - 모바일 9:16 뷰포트 시뮬레이션 플레이어 설계
  - 실시간 대본/프롬프트 카드 및 생성된 이미지 실시간 렌더링
- [x] BGM 오디오 믹싱 (배경음악 합성) 및 크로스페이드 씬 전환 기능 구현 완료
  - FFmpeg `amix` 필터를 활용한 12% 최적의 음량 배경음악 루핑 합성 구현
  - 비디오 스트림을 재인코딩 없이 직접 복사(`-c:v copy`)하는 BGM 합성 고속 믹싱 구현
  - FFmpeg `xfade` 및 `acrossfade` 필터를 동적으로 구성하는 유동적 전환 그래프 자동화 구현
  - 페이드 타임이 개별 씬 길이보다 길어질 경우의 자동 안전 제약 조건(`safe_crossfade`) 적용
- [x] 모든 입력 주제의 고유 본질 분석 및 도메인 고증 (Topic Essence & Domain Fidelity) 기능 고도화 완료
  - 대본 작성 전 사전, 뉴스, 교과서, 유튜브, 인터넷, 성경, 잡지, 책 등 다각적인 정보 도메인 조사 시뮬레이션 적용
  - 성경/역사 인물(다윗, 사도 바울 등), 만화/애니메이션/캐릭터 IP(개구리 왕눈이, 드래곤볼 등), 문학, 과학 등 모든 분야에 도메인 가이드 강제화
  - 단순 키워드 대입을 통한 가짜 이야기(소설/우화) 창작 행위를 차단하고, 대상의 실제 행적, 줄거리, 사실에 기반한 대본 작성 제약 필드 도입
- [x] 엔드투엔드(E2E) 파이프라인 통합 테스트 및 검증 완료
  - UI 및 CLI를 통해 성경주제 '다윗' 및 애니메이션주제 '개구리 왕눈이'(데메탄, 라나의 원작 플롯)에 대하여 면밀한 고증 분석 및 대본 생성 정상 작동 검증 완료
  - BGM 미적용 및 컷 전환 모드(Fallback) 테스트 성공 완료
- [x] 시각적 연속성 및 시간적 캐릭터 일관성 시스템 구현 (Visual State Continuity & Temporal Coherence)
  - `script_generator.py` SYSTEM_PROMPT에 5단계 시각 연속성 규칙 강화:
    1. SCENE-LEVEL CHARACTER ISOLATION: 씬별 캐릭터 연령 격리 (소년/청년/노인 동시 등장 금지)
    2. CUMULATIVE VISUAL STATE TRACKING: 누적 시각 상태 추적 (열매→가지→줄기→그루터기 순차 변화 반영)
    3. EXPLICIT NEGATIVE DESCRIPTIONS: 부재 항목 명시 ("NO fruits", "NO branches" 등 부정 표현 의무화)
    4. MANDATORY SCENE META-TAGS: `[CHARACTERS_IN_SCENE]`, `[VISUAL_STATE]` 메타태그 필수화
    5. SCENE-TO-SCENE VISUAL DIFF CHECKLIST: 씬 간 시각적 변화 점검 체크리스트
  - `image_generator.py`에 씬별 캐릭터 필터링 시스템 도입:
    - `_extract_scene_meta_tags()`: image_prompt에서 메타태그 파싱 및 제거
    - `_extract_life_stage_description()`: character_sheet에서 특정 연령대 설명만 추출
    - 전체 character_sheet 대신 씬별 생애 단계 설명만 DALL-E에 전달 (다중 연령 렌더링 방지)
  - character_sheet 포맷: `[AS_CHILD]`, `[AS_YOUNG_MAN]`, `[AS_OLD_MAN]` 라벨 도입
  - 검증 완료: "아낌없이 주는 나무" 주제로 스크립트 생성 테스트 → 10개 씬 모두 메타태그 포함, 연령 격리 및 시각 상태 추적 정상 작동 확인

## 📋 앞으로 해야 할 작업 (Todo)
- [ ] 파이프라인 성능 모니터링 및 추가 배경음악(BGM) 에셋 다각화

## ⚠️ 알려진 이슈 및 특이사항 (Issues & Notes)
- 네트워크 fetch 지연이나 타임아웃 발생 가능성이 있으므로 미디어 생성 작업은 스텝별로 쪼개서 검증할 것.
- OpenAI 이미지 생성 시 브랜드명(Pixar, DreamWorks 등)이 포함되면 Moderation Block이 발생하여 400 에러를 반환하는 문제가 확인되었습니다. 이를 해결하기 위해 `image_generator.py` 서비스 레이어에서 상표권 명칭을 일반 명사(`3D animation`)로 자동 치환(Sanitize)하는 우회 로직을 도입했습니다.
- FFmpeg는 Windows에서 자동 설치됩니다 (`app/utils/ffmpeg_installer.py`). 수동 설치 불필요.
