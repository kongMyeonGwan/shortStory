# 작업 내역 (Work History) — Story Engine Generic화 & 모델 회복탄력성

> 세션 간 컨텍스트 복원용 기록. 최신 항목이 위로 오도록 유지.
> **커밋 규칙: 사용자가 명시할 때만 커밋.** 지금까지 전 작업 미커밋 상태.
> 관련 설계 문서:
> - [F4pre_model_resilience_plan.md](F4pre_model_resilience_plan.md) — 모델 회복탄력성 (진행 중)
> - [F4_retry_isolation_plan.md](F4_retry_isolation_plan.md) — 재시도·격리 (계획만)

---

## 현재 위치 (한눈에)

| 트랙 | 상태 |
|---|---|
| F1 blueprint events | ✅ 완료 (이전 세션) |
| F2 scene_importance generic화 | ✅ 완료 |
| F3 emotion_curve generic화 + 관측성 | ✅ **동결** |
| Generic Readiness Audit | ✅ 완료 (감사만, 코드 미변경) |
| **F4-pre 모델 회복탄력성** | 🔄 **진행 중 — Step 1·2·3 + generate_script 이관 + mock 정책 강화 + MODEL_NOT_FOUND rename 완료, 나머지 호출부 대기** |
| F4 재시도·격리 | ⬜ 계획만 |
| F5~F8 | ⬜ 미착수 (감사 §10 로드맵) |
| **제품 품질 트랙 (E2E 산출물)** | 🔄 **진행 중 — 이미지 시네마틱 스타일↑ + distinct-events QA 완화 완료, 자막 노랑/박스는 이미 정상(실측). 웹 E2E 재검증 대기. 아래 전용 섹션 참조** |

**테스트 기준선(현재):** 494 passed / 11 failed / **NEW_FAILURES=0** (xfailed=0)
CURRENT_FAILURES=11 · KNOWN_BASELINE_FAILURES=11 · RESOLVED_BASELINE=0
(11개 실패가 baseline 집합과 정확히 일치함을 차집합으로 검증, [known_baseline_failures.py](../tests/known_baseline_failures.py))
**아직 커밋하지 않음** (전 작업 미커밋 상태 유지).

**환경 주의:**
- 테스트는 반드시 `backend/.venv`로 실행. 시스템 Python 3.9엔 `pydantic_settings` 없음.
  실행: `cd backend && PYTHONPATH=. .venv/Scripts/python.exe -m pytest tests/ -q -p no:cacheprovider`
- **[정정 2026-07-11]** 이전 기록의 "키 없음"은 **오류**였음. 실제로는 `backend/.env`에
  `OPENAI_API_KEY`(len=164)·`ELEVENLABS_API_KEY`(len=51)가 **둘 다 존재**하며,
  `backend/`를 CWD로 실행하면 `Settings()`가 정상 로드함(실증 완료).
  혼동 원인: (a) 루트 `.env`는 0바이트 빈 파일 (b) 셸 환경변수엔 export 안 됨.
  `config.py`의 `env_file=".env"`는 **상대 경로** → 실행 CWD 기준. `backend/`에서 실행할 것.
- 접근 가능 모델 목록은 아직 미검증. `cd backend && PYTHONPATH=. .venv/Scripts/python.exe
  scripts/smoke_model_access.py`로 확정 가능(실제 API 호출·소량 과금 발생).

---

## 제품 품질 트랙 (E2E 산출물 개선) — 🔄 진행 중, 미커밋

> 목표: "인프라 실험"이 아니라 **어떤 주제든 일정 품질 이상의 숏폼을 무인 생성**하는 실제 제품.
> 원칙: **스토리(오디오)가 길이를 정하고, 이미지는 스토리 상태를 따른다.** 값 추정 말고
> **실제로 렌더/생성해서 눈으로 확인**한다. 레퍼런스: `now.mp4`(자막 톤), 이미지 1·2번(디테일).
> **서버 재기동 필수:** 코드 변경 후 반드시 uvicorn 재시작해야 웹(:3000→:8000)에 반영됨.

### 이 세션(2026-07-11~13) 작업 요약

1. **이미지 스타일 강화 — 시네마틱 3D로 (완료·실측 확인)**
   - 파일: [image_generator.py](../app/services/image_generator.py) `is_animation` 분기 (약 795~825행)의 `style_prefix`/`style_suffix`.
   - **문제:** 기존 프리픽스가 `"cute 3D cartoon style, smooth simplified skin, large expressive cartoon eyes, stylized features"` →
     밋밋·단순한 결과(사용자 지칭 "3·4번" 수준). 목표는 디테일·시네마틱("1·2번" 수준).
   - **수정:** `"premium cinematic 3D animated feature-film render ... highly detailed, richly textured (metal/cloth/skin/hair), physically-based materials, soft volumetric lighting, subsurface scattering, cinematic depth of field"` +
     suffix `"masterpiece quality, ultra-detailed, dramatic lighting, golden-hour, volumetric light rays, sharp focus, 8k"`.
     "cute/simplified/flat cartoon" 금지 문구 추가. **품질 등급은 medium 유지**(비용 그대로, 키워드로만 품질↑).
   - 이 프리픽스가 실제 최종 프롬프트 앞뒤에 붙는 경로 확인: `prompt_sources.append(PromptSource("Style Prompt", 20/80, ...))` (약 883·914행).
   - **실측:** 기존 job(outputs/b8b1b281) 프롬프트로 medium 이미지 재생성 → 황금 왕자상이 금속 재질감·배경 DoF·볼류메트릭 조명까지 확연히 개선됨을 **직접 확인**. 목표 방향 부합.

2. **Duration Structure QA — distinct-events 경계 완화 (완료·실측 확인)**
   - 파일: [duration_scaling_engine.py](../app/services/duration_scaling_engine.py) `_min_distinct_events` (약 638행).
   - **문제:** 60초 요청도 `voice_speed_factor`(>1.0)로 effective가 66~78초가 되는데, 기존 밴드가
     `≤65s→5`, `≤95s→8`로 **65초 경계에서 5→8 급점프** → effective 72초가 8개를 요구.
     하지만 잘 만들어진 7-beat 60초 스토리의 distinct event **종류**는 5~7개(장면이 이벤트 재사용).
     실패: `duration_insufficient_distinct_events`, observed count=7 vs expected ≥8.
   - **수정:** 밴드를 완만히 램프. `≤85s→6`, `≤120s→8`, `≤180s→12`, else 15. scene_count cap 유지.
   - **실측:** `build_story_blueprint(60, ..., voice_speed_factor=1.0~1.3)` → `qa_expectations.min_distinct_events`가
     전부 **6** → 7개 이벤트 스토리 통과 확인. NEW_FAILURES=0.

3. **자막 노란 강조 + 넓은 반투명 박스 — 이미 반영됨을 실측 확인 (수정 불필요)**
   - 파일: [ffmpeg_helpers.py](../app/utils/ffmpeg_helpers.py) `_highlight_one_core_keyword`(532),
     `_apply_ass_highlight`(498), `write_ass_file`(672→747에서 카드마다 호출), `build_subtitle_box_filters`(864).
   - **사용자 요청:** 상단 "도움이 필요한"(노랑 없음·좁은 박스)을 하단 "나무는 기뻤어요"(핵심어 노랑·넓은 반투명 박스)처럼.
   - **조사 결과:** 현재 코드는 이미 카드마다 핵심어 1개를 노랑(`&H0000D4FF` 골드)으로 태깅하고,
     drawbox로 넓은 반투명 박스(`black@0.62`, 폭 690px)를 그림. "도움이 필요한" → "도움"이 노랑.
   - **실측:** 왕자 이미지 위에 실제 ffmpeg 합성 1프레임 렌더 → "도움" 노랑 + 넓은 반투명 박스로
     **원하는 하단 스타일과 동일**하게 나옴을 직접 확인. **즉 코드는 이미 정상.**
   - **결론:** 사용자 스크린샷 상단은 **이 수정들이 반영되기 전 서버로 만든 구버전 영상**. 최신 코드로 서버
     재기동 완료 → 웹에서 새로 만들면 하단 스타일로 나옴. (만약 새 영상에도 노랑이 없으면 웹이
     `write_ass_file`이 아닌 다른 자막 경로를 타는 것 → 그 경로 추적 필요.)

### 재개 시 다음 할 일 (권장 순서)
- [ ] 웹(:3000)에서 60초 영상 **새로 생성**해 3가지(이미지 디테일·distinct QA 통과·자막 노랑/박스) E2E 검증.
- [ ] 이미지 눈 스타일이 여전히 "cute cartoon eyes" 느낌이면 프리픽스에서 `expressive stylized` 톤 추가 조정.
- [ ] **커밋 분리(미실행, 사용자 승인 필요):** 이번 품질 변경 3건 + 기존 F1~F4 변경 대량 미커밋 상태.
      plumbing(git apply --cached / 임시 GIT_INDEX_FILE)로 독립성 검증 후 승인받고 커밋. **손으로 patch 재조립 금지.**

### 상태·비용 메모
- **이미지 품질 등급: medium** 확정(사용자 선택). 60초 1편 실측 비용 ≈ 551~968원(Character Consistency
  QA ×10 vision + 재시도 포함). 초기 435원 추정은 vision QA/재시도 누락으로 **과소평가였음**.
- **미커밋 상태 유지**(사용자 미승인). 이 세션 변경 파일: image_generator.py, duration_scaling_engine.py.

---

## F4-pre: 모델 회복탄력성 (진행 중)

**목표:** OpenAI/ElevenLabs 모델 폐기·장애에도 파이프라인이 (a) 원인 정확 식별
(b) 폴백 모델로 계속 (c) 안 되면 명확히 신호. 2~3년 무인 운영의 최우선(Critical).

**승인된 아키텍처:**
- 상위 `AIClient` → capability별 `ChatProvider` / `ImageProvider` / `TTSProvider` 분리.
- 모델 ID는 **환경변수만**(하드코딩 금지). Resolver가 role별 `(provider, model)` 후보를
  **결정적**으로 반환.
- Circuit Breaker: error_class별 차별 정책, **랜덤 jitter 금지**.
- Metrics: JSON 로그 + job report, 15개 필수 필드, 프롬프트/키/PII 제외, best-effort.
- **F4 경계:** F4-pre = 예외분류·resolver·fallback·breaker·metrics·`AllProvidersExhausted`
  신호까지. 격리 큐·알림·배치 재시도는 F4 본체.

**구현 순서:** errors → breaker → metrics → resolver/provider/client →
chat 1곳 시범 이관 → 테스트 → 나머지 chat → image → TTS.

### Step 1 — errors.py (✅ 완료, 승인됨)
- 신규: [app/services/llm/errors.py](../app/services/llm/errors.py), [__init__.py](../app/services/llm/__init__.py),
  [scripts/smoke_model_access.py](../scripts/smoke_model_access.py)
- 표준 `ErrorClass` 6등급: MODEL_NOT_FOUND / RATE_LIMITED / AUTH / TRANSIENT / BAD_REQUEST / UNKNOWN.
  (원래 `MODEL_RETIRED`였으나 실측 후 `MODEL_NOT_FOUND`로 rename — Step 3.3 참조.)
- `ProviderCallError`, `AllProvidersExhausted` 신호.
- **타입 우선 분류**(문자열 매칭 폐기). OpenAI/ElevenLabs `classify_*`.
- **Step 1 당시 정책(→ Step 3.3에서 실측으로 개정됨):**
  1. (당시) 404는 구조화 body=model_not_found일 때만 MODEL_RETIRED, 맨 404는 UNKNOWN.
     **→ Step 3.3에서 폐기.** 실측상 맨 404가 정상이므로 이제 404/NotFoundError = MODEL_NOT_FOUND.
  2. UNKNOWN은 F4-pre에서 retry 암묵 결정 안 함 → 상위(F4) 위임. (유지)
- 테스트: [tests/test_llm_errors.py](../tests/test_llm_errors.py).
- 감사에서 실증한 구멍(모델 폐기 404를 기존 문자열 매처가 0히트로 놓침)을 메움.

### Step 2 — breaker.py + metrics.py (✅ 완료, 보고함)
- 신규: [app/services/llm/breaker.py](../app/services/llm/breaker.py),
  [metrics.py](../app/services/llm/metrics.py)
- **Circuit Breaker 정책:**
  | ErrorClass | scope | 동작 |
  |---|---|---|
  | TRANSIENT | provider+model | 연속 3회 → OPEN, cooldown 120s |
  | MODEL_NOT_FOUND | provider+model | 첫 감지 즉시 제외(매우 긴 cooldown) |
  | AUTH | provider | 즉시 차단 |
  | RATE_LIMITED | provider | cooldown 차단 |
  | BAD_REQUEST / UNKNOWN | — | breaker 안 열림 |
  - monotonic clock 주입, 랜덤 없음. CLOSED→OPEN→HALF_OPEN→복구/재개방.
  - 이중 스코프(provider + provider_model) 가용성 판정.
- **Metrics 15필드:** job_id, request_id, role, capability, provider, model, attempt,
  candidate_index, fallback_count, latency_ms, http_status, exception_type,
  error_class, breaker_state, outcome. JSON 로그 + job sink. 화이트리스트만 emit
  (PII/키/프롬프트 차단), best-effort(기록 실패가 호출 안 깨뜨림).
- 테스트: [tests/test_llm_breaker.py](../tests/test_llm_breaker.py) 12개,
  [tests/test_llm_metrics.py](../tests/test_llm_metrics.py) 8개.

### Step 3 — resolver + provider + AIClient + 시범 이관 1곳 (✅ 완료, 2026-07-11, 미커밋)

**1. 현재 상태**
- F4-pre Step 3 **완료**.
- **아직 커밋하지 않음.**
- 전체 테스트: **453 passed / 11 failed**.
- CURRENT_FAILURES=11 · KNOWN_BASELINE_FAILURES=11 · **NEW_FAILURES=0** · RESOLVED_BASELINE=0.

**2. 완료된 구현** (신규 패키지 `app/services/llm/`)
- **AIClient는 얇은 조립·위임 계층** — resolver+pipeline+providers 조립만, 자체 제어흐름 없음.
  ([client.py](../app/services/llm/client.py))
- **ExecutionPipeline이 resolver 결과를 받아 fallback·breaker·metrics 담당** —
  후보순회·OPEN skip·분류·metrics·소진 시 `AllProvidersExhausted`. (요구 1 반영, [pipeline.py](../app/services/llm/pipeline.py))
- **BreakerStorage Protocol + InMemoryBreakerStorage** — Breaker가 dict 직접접근 대신 storage 경유.
  Redis는 미구현(설계만 열림). (요구 2 반영, [breaker.py](../app/services/llm/breaker.py))
- **Metrics `event_version=1`** — 15필수필드 밖 envelope 필드. `EMITTED_FIELDS`로 emit.
  (요구 3 반영, [metrics.py](../app/services/llm/metrics.py))
- **Resolver** — role→후보체인, 결정적, env 오버라이드(JSON/CSV). 모델ID는 defaults에만,
  첫 후보=기존 단일모델(하위호환). ([resolver.py](../app/services/llm/resolver.py))
- **ChatProvider Protocol** + **ProviderResponse**. ([providers/base.py](../app/services/llm/providers/base.py))
- **OpenAI ChatProvider** — 얇은 SDK 어댑터(호출+classify_error만, retry 없음). client 주입식.
  ([providers/openai.py](../app/services/llm/providers/openai.py))
- **analyze_topic_essence 호출부 1곳 시범 이관** — `client.chat.completions.create(model=thinking_model)`
  → `ai_client.chat(role="thinking")`. 첫 후보=`gpt-4o`=기존값이라 정상경로 불변, 실패 시에만 폴백.
- 신규 테스트 27개: [test_llm_resolver.py](../tests/test_llm_resolver.py)(8),
  [test_llm_pipeline.py](../tests/test_llm_pipeline.py)(11),
  [test_llm_provider_openai.py](../tests/test_llm_provider_openai.py)(4),
  [test_llm_breaker_storage.py](../tests/test_llm_breaker_storage.py)(6), test_llm_metrics +2.
  기존 라우팅 테스트 3개(test_llm_model_routing.py)도 이관 후 통과(계약 유지).

**3. ⚠️ 중요한 주의사항 (커밋 전 반드시)**
- `script_generator.py`의 `git diff`에는 **이번 Step 3과 무관한 이전 세션의 key_terms 변경이 섞여 있음.**
- **Step 3의 실제 수정은 두 곳뿐:** (a) 모듈 상단 `ai_client` 초기화(`build_default_chat_client`),
  (b) `analyze_topic_essence` 내부 이관(`client.chat...` → `ai_client.chat(role=...)`, `response.text`).
- 그 외 diff(key_terms 프롬프트/`_normalize_structure_data`/`generate_script` 필수용어 주입 등)는
  **이전부터 있던 미커밋 변경**이며 Step 3 소산이 아님.
- **다음 작업 전 전체 diff를 다시 구분해 확인할 것. 커밋 전 기존 변경과 이번 변경을 혼동하지 말 것.**

**4. 남은 작업**
- `script_generator.py`의 나머지 chat 호출부 이관 (282, 1115, 2941).
- `generate_script`의 **문자열 기반 에러 분류(3256) → ErrorClass 기반 교체.**
- `image_generator.py` vision QA 호출부(322, 518) 이관.
- `character_consistency_qa.py`(154) 호출부 이관.
- **ImageProvider 구현 및 이미지 호출(image_generator 920) 이관.**
- **TTSProvider 구현 및 TTS 호출(tts_generator 145, 208) 이관.**
- **API 키가 있는 환경에서 `smoke_model_access.py` 실행 후 실제 resolver 후보 확정.**
  (2026-07-11 chat 5종은 실측 OK: gpt-4o/gpt-4o-mini/gpt-4.1/gpt-4.1-mini/gpt-4o-2024-11-20. image/tts는 미실행.)

**5. 다음 권장 작업 순서**
- **chat 호출부를 한 번에 모두 변경하지 말 것.**
- **`generate_script` 호출부를 다음 시범 대상으로 우선 검토** (문자열 분류 구멍이 여기 있음).
- **이관 전 기존 retry/mock fallback 계약을 먼저 테스트로 고정.**
- **이관 후 happy_prince baseline과 NEW_FAILURES=0 재확인.**

### Step 3.1 — generate_script 이관 (✅ 완료, 2026-07-11, 버그 수정, 미커밋)

**1. 현재 상태**
- generate_script **ErrorClass 기반 이관 완료**. `ai_client.chat(role="thinking")` 경유.
- **아직 커밋하지 않음.**
- 전체 테스트: 이관 직후 **472 passed / 3 xfailed / 11 failed** → Legacy xfail 3개를
  코드에서 제거 후 **472 passed / 0 xfailed / 11 failed**(제거된 3개는 이미 xfail이라 passed 수 불변).
- CURRENT_FAILURES=11 · KNOWN_BASELINE_FAILURES=11 · **NEW_FAILURES=0** · RESOLVED_BASELINE=0.
- happy_prince baseline 불변(84 passed, 유일 실패는 known group1 test_meaning_qa).

**2. 무엇을 바꿨나 (버그 수정으로 진행)**
- **문자열 기반 quota/auth 매처 전면 제거** (구 script_generator.py:3268-3275 keyword 리스트 삭제).
- **분류는 ErrorClass 기반만** — provider `classify_error` → pipeline이 breaker/폴백 처리.
  generate_script는 `except AllProvidersExhausted`에서 최종 안전망만 결정.
- **MODEL_RETIRED는 mock 아님 → Resolver 다음 후보 우선**. 전 후보 소진 시에만 안전망 판단.
- **mock 허용(최종 안전망 발동): terminal이 MODEL_RETIRED / RATE_LIMITED / TRANSIENT** 일 때만.
- **mock 금지: AUTH / BAD_REQUEST / UNKNOWN → `AllProvidersExhausted` 그대로 raise(F4 위임)**.
  (AUTH=운영자 수정, BAD_REQUEST=요청 오류, UNKNOWN=정책 미결정.)
- **Script mock 메타데이터 4개 추가** ([models.py](../app/models.py)): `is_mock`, `mock_reason`(=terminal
  ErrorClass), `provider_chain`, `exhausted_providers`. 실제 성공 시 기본값 불변 → n8n이 mock 구분 가능.
  mock은 "정상 성공"이 아니라 "최종 안전망".
- `AllProvidersExhausted`에 `terminal_error_class`/`provider_chain`/`exhausted_providers` 프로퍼티 추가
  ([errors.py](../app/services/llm/errors.py)).

**3. 테스트**
- **Expected Contract 9개(유지):** [test_generate_script_resilience_contract.py](../tests/test_generate_script_resilience_contract.py).
  MODEL_RETIRED→다음후보, 허용3종 소진→mock+메타, 금지3종→raise, 정상성공 not mock,
  terminal 우선순위(MODEL_RETIRED→AUTH=AUTH). 이관 전엔 9개 전부 실패, 이관 후 전부 통과.
- **Legacy Contract:** [test_generate_script_fallback_contract.py](../tests/test_generate_script_fallback_contract.py).
  변하지 않은 동작(정상성공/재시도/UNKNOWN·BAD_REQUEST no-mock/파싱실패 raise)만 유지.

**4. Legacy xfail 3개 = 역사 기록 후 코드에서 제거 (xfail 영구 누적 금지)**
아래 3개는 **구 문자열 매칭 버그를 문서화하던 테스트**로, 버그가 수정됐으므로 보존 대상이 아님.
xfail로 남겨 누적하지 않고 테스트 코드에서 삭제함. 역사로만 여기 남김:
- `Test03RateLimited::test_rate_limit_message_triggers_mock_fallback` — 구: `"rate limit"` 문자열로
  mock 발동. 신: bare RuntimeError는 UNKNOWN → mock 없음.
- `Test04Auth::test_auth_message_with_401_triggers_mock_fallback` — 구: `"401"/"auth"` 문자열로
  mock 발동. 신: AUTH는 운영자 오류 → raise, mock 없음.
- `Test08MockFallbackCondition::test_only_keyworded_messages_fire_mock` — 구: 키워드 매트릭스로
  mock 발동 여부 결정. 신: terminal ErrorClass로만 결정, 메시지 텍스트 무관.

**5. ⚠️ 커밋 전 주의 (diff 혼재)**
- `script_generator.py`의 `git diff`에는 여전히 **이전 세션의 key_terms 변경이 섞여 있음.**
- **Step 3.1의 실제 수정 범위:** (a) generate_script의 LLM 호출을 `ai_client.chat(role="thinking")`로 교체
  + `response.text`, (b) 구 문자열 매처 `except Exception` 블록 → `except AllProvidersExhausted` 블록으로
  교체(ErrorClass 기반 mock 정책), (c) `ErrorClass` import 추가. **그 외 diff는 이번 작업 아님.**
- 커밋 시 key_terms 변경과 F4-pre 변경을 **분리해 커밋할 것.**

**6. 미결 감사 결과 — mock 결정 정책의 provider 경계 허점 → ✅ Step 3.2에서 해소**
(아래는 당시 감사 기록. 이 허점은 Step 3.2 혼합 정책으로 해소됨.)
`terminal_error_class` **하나만**으로 mock을 결정하므로, 금지 오류(AUTH 등)가 **앞선** 후보에서 났어도
**마지막** 후보가 허용 오류(TRANSIENT 등)면 mock이 만들어질 수 있음. 실증:
- **시나리오 A (서로 다른 provider):** openai=AUTH(failed) → other=TRANSIENT(failed).
  breaker는 openai만 차단, other는 실제 호출됨. `terminal=TRANSIENT` → **mock 생성됨** ⚠️.
- **시나리오 B (같은 provider):** openai:m1=AUTH(failed) → openai:m2=blocked(error_class=None).
  AUTH가 provider 전체 차단. terminal은 None 건너뛰고 AUTH 반환 → **mock 금지** ✅.
- 즉 **provider 경계에 따라 AUTH 취급이 갈림.** 사용자가 제안한 보수적 우선순위
  `AUTH > BAD_REQUEST > UNKNOWN > 허용오류`(전체 attempt 이력에 금지오류가 있으면 mock 차단)는
  현재 미구현. **이 항목은 감사만 하고 임의 수정하지 않음.** 다음 논의에서 정책 확정 필요.
  (근거 테스트: Expected Contract의 `test_terminal_class_drives_mock_decision`는 같은-provider
  가정이라 B만 커버. A 시나리오는 현재 테스트로 고정돼 있지 않음.)

### Step 3.2 — mock 결정 정책 강화 (✅ 완료, 2026-07-11, 미커밋)

**1. 변경된 정책**
- **`terminal_error_class` 단일 기준 제거.** 마지막 후보 하나로 mock 여부를 결정하던 방식 폐기.
- **`evaluate_mock_eligibility(attempts) -> MockDecision` 도입** ([mock_policy.py](../app/services/llm/mock_policy.py)).
  순수 함수(부작용·clock·랜덤 없음, 결정적).
- **전체 attempt 이력 기반 판단.** generate_script는 `evaluate_mock_eligibility(e.attempts)` 결과로
  최종 안전망을 결정. (구 terminal-only 분기 삭제.)

**2. 오류 범위 (혼합 정책)**
- **BAD_REQUEST** — 요청 전역 오류. 이력에 **하나라도** 있으면 **mock 금지**.
- **UNKNOWN** — 분류 불가. 이력에 **하나라도** 있으면 **mock 금지**(F4 위임).
- **AUTH** — provider/credential 범위. 해당 provider만 제외하고, **다른 provider**가 허용오류로
  소진되면 mock 허용. **대체 provider 없이 AUTH만** 남으면 금지.
- **MODEL_RETIRED / RATE_LIMITED / TRANSIENT** — mock 허용 오류.

**3. 허용 조건**
- BAD_REQUEST/UNKNOWN이 이력에 **없음** AND
- 허용오류(MODEL_RETIRED/RATE_LIMITED/TRANSIENT)가 **최소 1개** 존재.
- **`blocked` attempt(error_class=None)는 판단에서 제외**(breaker 스킵은 실패 신호 아님).

**4. MockDecision 필드**
- `allowed` · `reason` · `blocking_error_classes` · `provider_auth_failures` · `eligible_failure_classes`.
- 패키지 export: `evaluate_mock_eligibility`, `MockDecision`, `ELIGIBLE_CLASSES`, `HARD_BLOCK_CLASSES`.

**5. 회귀 테스트**
- **순수 함수 단위 테스트** [test_llm_mock_policy.py](../tests/test_llm_mock_policy.py) 15개
  (hard-block 순서무관·AUTH 범위·허용오류 조합·blocked-skip 무시·빈 이력·결정성·필드).
- **generate_script 회귀 매트릭스 A~G** [test_generate_script_resilience_contract.py](../tests/test_generate_script_resilience_contract.py)
  (멀티 provider 헬퍼 `_install_multi` 추가):
  - **A.** openai AUTH → other TRANSIENT → **mock 허용** (AUTH는 openai만 제외, other 허용오류)
  - **B.** openai AUTH만 → **mock 금지** (대체 provider 없음)
  - **C.** BAD_REQUEST → other TRANSIENT → **mock 금지** (요청 전역 오류)
  - **D.** UNKNOWN → other RATE_LIMITED → **mock 금지** (분류 불가)
  - **E.** MODEL_RETIRED + TRANSIENT → **mock 허용**
  - **F.** RATE_LIMITED + TRANSIENT → **mock 허용**
  - **G.** 동일 attempt 이력 → 동일 MockDecision (결정성 보장)
- **provider 경계 허점 해소:** 구 terminal-only에서 "시나리오 A는 mock 생성/시나리오 B는 금지"로
  provider 경계에 따라 AUTH 결과가 갈리던 문제를 **전체 이력 기반**으로 일관 처리. 시나리오 A는
  이제 테스트 A로 고정됨.
- **의도적 계약 변경 1건:** 구 `TestAuthTerminalClassPrecedence`(MODEL_RETIRED→AUTH = terminal AUTH
  = 금지)를 `TestMixedPolicyHistoryAware`로 교체 — 새 정책에선 같은-provider라도 허용오류가 있으면
  **허용**(AUTH는 provider-scoped). 감사 허점을 정확히 메운 변경.

**6. 기준선**
- 전체: **493 passed / 0 xfailed / 11 failed**.
- CURRENT_FAILURES=11 · KNOWN_BASELINE_FAILURES=11 · **NEW_FAILURES=0** · RESOLVED_BASELINE=0.
- **happy_prince baseline 불변** (84 passed, 유일 실패는 known group1 test_meaning_qa).
- **아직 커밋하지 않음.**

**7. 다음 작업 (지침)**
- **다음 chat 호출부는 한 곳만 감사 후 이관** (한 번에 여러 곳 금지).
- **generate_script 정책을 다시 terminal-only로 되돌리지 말 것.** 이력 기반 혼합 정책 유지.
- **새 호출부 이관 전, 현재(이관 전) 실패 계약을 테스트로 먼저 고정**할 것(Step 3.1과 동일 순서).

### Step 3.3 — MODEL_RETIRED → MODEL_NOT_FOUND rename (✅ 완료, 2026-07-11, 실측 기반, 미커밋)

**계기 — 실물 예외 실측 (8회 호출, 각 1회):**
- 존재하지 않는 임의명·폐기추정(gpt-4-vision-preview/text-davinci-003/gpt-4-32k)·권한추정(o1-pro/
  gpt-4.5-preview) **6/6 모두 동일**: `NotFoundError` / status=404 / `error.code=None` / `error.type=None`.
- 대조군(빈 모델명·특수문자) → `BadRequestError` / 400. (404↔400 경계는 명확.)
- **결론:** OpenAI API는 "폐기/미존재/무권한"을 **구분해주지 않음**. code/type는 항상 None.
  기존 `_body_signals_model_not_found`(code/type==model_not_found 검사)는 이 환경에서 **한 번도 발동 안 함.**
- **문제:** 그 결과 실제 모델 폐기가 `MODEL_RETIRED`가 아니라 **UNKNOWN으로 분류** → mock 금지·breaker 미개방
  → F4-pre 원래 목표(폐기 식별) 미달성이었음.

**변경 (사용자 결정 = 실측만 표현, 폐기 단정 안 함):**
- `ErrorClass.MODEL_RETIRED` → **`ErrorClass.MODEL_NOT_FOUND`** rename.
- **`NotFoundError`(및 404)는 body와 무관하게 `MODEL_NOT_FOUND`로 분류** (타입/상태 기반).
  기존 body 시그널 검사는 상위호환용으로만 유지(현재 미발동).
- **동작은 기존 MODEL_RETIRED와 동일:** provider+model 후보 제외 · Resolver 다음 후보 · mock 허용 오류군
  포함 · Metrics 기록. **이름만 바뀐 게 아니라 "폐기라고 단정하지 않는 것"이 핵심.**
- 실물 재검증: 실제 `NotFoundError` → `classify_openai_error()` = **MODEL_NOT_FOUND** 확인.

**범위 (errors.py 중심 최소 범위 + rename 파급):**
- 코드: errors.py(enum·docstring·classify_status_code·classify_openai_error), breaker.py(정책·cooldown 상수
  `_MODEL_NOT_FOUND_COOLDOWN_SECONDS`), mock_policy.py, models.py(mock_reason 설명), script_generator.py(주석),
  scripts/smoke_model_access.py.
- 테스트: test_llm_errors.py(맨 404→MODEL_NOT_FOUND로 **정책 반영 재작성**), test_llm_breaker·breaker_storage·
  metrics·pipeline·mock_policy, test_generate_script_resilience/fallback_contract (enum·심볼명·mock_reason 갱신).
- **다른 호출부는 수정 안 함.**

**기준선:** 전체 **494 passed / 11 failed**, CURRENT=11·KNOWN=11·**NEW=0**·RESOLVED=0.
happy_prince 불변(84 passed). **미커밋.**

### 이관 대상 모델 호출 지점 (감사로 확정, 10곳)
- chat: script_generator.py(**1637 analyze_topic_essence = 이관 완료 ✅**,
  **2941 generate_script = 이관 완료 ✅**, 282, 1115, 1916 = 미이관),
  image_generator.py(322, 518) vision QA, character_consistency_qa.py(154)
- image: image_generator.py(920)
- tts: tts_generator.py(145, 208)
- **이관 시 동작 계약 보존:** vision QA fail-closed 유지, mock/generic-filler 폴백 유지하되
  **MODEL_RETIRED 원인일 때도** 발동하도록 구멍 메움. 문자열 매칭 분류
  → error_class 기반 교체. (generate_script의 문자열 매처는 Step 3.1에서 **제거 완료**.)

---

## F3: emotion_curve generic화 + 관측성 (✅ 동결)

- 파일: [emotion_curve_engine.py](../app/services/emotion_curve_engine.py),
  [emotion_normalization.py](../app/services/emotion_normalization.py)(F2·F3 공통),
  [test_emotion_curve_engine.py](../tests/test_emotion_curve_engine.py)
- strategy 분리: `ruleset==happy_prince` → 레거시 라벨곡선 **byte-for-byte 동일**;
  else → generic 구조 곡선(emotion/beat_type/act/scene_role/scene/scene_id만 사용).
  scene_importance_score 미사용. 작품명/인물명/이벤트명/narration 미참조.
- 강도표/보정표/곡선보정/climax·resolution 규칙 구현.
- **관측성 (A):** scene별 `unknown_inputs`, `normalized_inputs`, 구조화 `fallback_reason`
  + `fallback_reason_text`. summary에 `unknown_input_count/values/frequency/rate`,
  `top_unknown_values`. 미지값 있어도 FAIL/예외 없이 최종 생성. 결정적(랜덤 없음).
- pipeline 양 경로(일반/from_json)에 `story_blueprint` 전달.
- 심청전 실측 완료 조건 전부 충족. happy_prince baseline 불변.

## F2: scene_importance generic화 (✅ 완료)
- [scene_importance_engine.py](../app/services/scene_importance_engine.py): happy_prince
  레거시 격리 + generic 구조 점수. `normalize_emotion`을 공통 모듈로 위임(F3와 공유).

## Generic Readiness Audit (✅ 완료 — 감사만)

전 코드베이스 감사. Severity별 핵심:
- **Critical:** OpenAI 모델 폐기(`gpt-4o`) 대응 부재 → F4-pre로 대응 중.
- **High:** happy_prince 결합 20+파일; script/image_generator 콘텐츠 스니핑 &
  alias 하드코딩(generic 무성 품질저하); topic 무검증 프롬프트 삽입(인젝션).
- **Medium:** 프로파일 추상화 휴면(진행률 ~65%); 프롬프트 작품명 앵커링; QA 전면
  비활성으로 generic 품질 바닥 없음.
- **역설적 발견:** generic은 QA 게이트가 거의 다 꺼져 있어 "안 멈춤" 목표는 이미 충족,
  대신 "품질 바닥 없음". 진짜 위험은 크래시가 아니라 무성 저품질 + 외부 모델 폐기.

**F4 이후 로드맵(감사 §10):** F4-pre(모델 회복탄력성, Critical) → F4(재시도·격리) →
F5(입력안전·인젝션) → F6(콘텐츠 스니핑 제거) → F7(story_continuity 프로파일 이전) →
F8(프롬프트 탈앵커링·temperature·목업 품질).

---

## 불변 규칙 (모든 F 작업 공통)

1. happy_prince 경로 **미변경** + byte-for-byte 회귀 테스트 유지.
2. 새 엔진은 **구조 필드만** (작품/인물/이벤트명/narration 파싱 금지).
3. 미지 입력은 **삼키지 말고 기록**(unknown_inputs 패턴).
4. 엔진은 `raise` 말고 리포트만; 실패 정책은 파이프라인/F4 소유.
5. **NEW_FAILURES=0** (baseline 11개 미변경·미skip).
6. 랜덤 금지(결정성). 동일 입력=동일 출력.
7. 커밋은 사용자 지시 시에만.
