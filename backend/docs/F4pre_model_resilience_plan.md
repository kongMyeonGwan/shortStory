# F4-pre (설계) — 모델 회복탄력성 (Model Resilience)

> ⚠️ **개정 노트 (2026-07-11, 실측 반영):** 이 문서 곳곳의 `MODEL_RETIRED` 및
> "`NotFoundError`=폐기" 표현은 **폐기됨.** 실측 결과 OpenAI는 폐기/미존재/무권한을
> 구분하지 않고 전부 `404 / NotFoundError / code=None / type=None`으로만 응답함.
> 따라서 표준 클래스는 **`MODEL_NOT_FOUND`**(폐기 단정 안 함)이며, `NotFoundError`/404는
> body 없이도 `MODEL_NOT_FOUND`로 분류함. 최신 상태는 WORK_HISTORY.md의 Step 3.3 참조.
>
> 상태: **설계만.** 코드 미변경. 승인 후 구현.
> 우선순위: **Critical** — 감사 §8에서 "가장 먼저 장애가 날 부분" 1순위.
> F4(재시도·격리)보다 먼저 수행. 모델이 폐기된 상태에서는 재시도가 무의미하기 때문.

## 목표

OpenAI/ElevenLabs 모델이 **폐기(retirement)되거나 일시 장애**여도, 2–3년 무인
운영에서 파이프라인이 (a) 원인을 정확히 식별하고, (b) 폴백 모델로 계속 시도하며,
(c) 그래도 안 되면 명확히 알리도록 만든다. **어떤 주제에서도** 조용히 무관한
placeholder로 발행되는 사고를 막는다.

## 감사로 확정된 현재 상태 (Evidence)

### 모델 호출 지점 (전수)
| 파일:라인 | 함수 | 모델 설정 | 실패 시 현재 동작 |
|---|---|---|---|
| script_generator.py:2941 | generate_script | thinking_model | 재시도+mock 폴백 (단, 아래 결함) |
| script_generator.py:1637 | analyze_topic_essence | thinking_model | except → generic filler 반환 |
| script_generator.py:1916 | extract_story_structure | structure_model | except → _fallback_story_structure |
| script_generator.py:282 | validate_korean_readability | formatting_model | (확인 필요) |
| script_generator.py:1115 | validate_script_semantics | formatting_model | (확인 필요) |
| image_generator.py:322 | generic_vision_qa | thinking_model | **fail-closed (FAIL 반환)** |
| image_generator.py:518 | qa_scene_image_with_vision | thinking_model | **fail-closed (FAIL 반환)** |
| character_consistency_qa.py:154 | qa_character_consistency | thinking_model | (확인 필요) |
| image_generator.py:920 | generate_scene_images | image_model | (확인 필요) |
| tts_generator.py:145,208 | TTS | tts_model | (확인 필요) |

### 확정된 결함
1. **모델 폐기(404 NotFoundError)를 아무도 감지하지 못함.**
   - `generate_script`의 에러 분류는 **문자열 매칭**(script_generator.py:3256)이며,
     키워드에 `quota/auth/429/401`만 있고 `model_not_found/404/not found`가 **없음**.
   - 실증: 실제 404 model-not-found 메시지에 대해 현재 매처는 **0개 히트**.
     → 모델 폐기 시 mock 폴백조차 안 걸리고 재시도 후 job 실패.
2. **에러 분류가 SDK 문자열에 의존** → openai SDK가 메시지 포맷을 바꾸면 깨짐.
   - openai==1.40.0은 이미 **타입 예외**를 제공: `NotFoundError`(404),
     `RateLimitError`(429), `AuthenticationError`(401), `APIStatusError`, `APIError`.
   - 문자열 매칭 대신 이 타입들로 분류해야 안정적.
3. **모델 ID가 단일값**(config.py:22-29). 폴백 후보 없음. 폐기 시 전 호출 동시 실패.
4. **ruleset별 폭발 반경 차이**:
   - happy_prince: vision QA가 fail-closed + `profile_specific_vision=True` 게이트
     → 모델 장애 시 **job 하드 실패**.
   - generic: 동일 게이트 `False` → FAIL 무시하고 계속(무성 저품질).

## 확정 결정 (구현 기준)

- **계층 분리**: 상위 `AIClient`. capability별 `ChatProvider` / `ImageProvider` /
  `TTSProvider` 인터페이스 분리 (하나의 provider에 chat/image/tts를 합치지 않음).
- **모델 ID**: 코드 하드코딩 금지. **환경변수만**. Resolver가 role별
  `(provider, model)` 후보를 **결정적**으로 반환. 접근 가능 모델은 추측 금지 →
  스모크 테스트로 검증.
- **Circuit Breaker 정책** (랜덤 jitter 금지, 결정적):
  - `TRANSIENT`: provider+model 단위, 연속 3회 실패 시 OPEN, cooldown 120s.
  - `MODEL_RETIRED`: 첫 감지 즉시 해당 (provider, model) 제외.
  - `AUTH`: provider/credential 단위 즉시 차단.
  - `RATE_LIMITED`: provider/account 단위 cooldown.
  - `BAD_REQUEST`: breaker 열지 않음, 즉시 상위 전달.
- **Metrics 필수 필드**: `job_id, request_id, role, capability, provider, model,
  attempt, candidate_index, fallback_count, latency_ms, http_status,
  exception_type, error_class, breaker_state, outcome`. JSON 로그 + job report 둘 다.
  프롬프트 본문·API 키·PII 기록 금지. 기록 실패가 본 요청을 실패시키지 않음.
- **F4 경계**: F4-pre = 예외분류·resolver·fallback·breaker·metrics·
  `AllProvidersExhausted` 신호까지. 격리 큐·알림·배치 재시도는 F4.
- **구현 순서**: errors → breaker → metrics → resolver/provider/client →
  chat 1곳 시범 이관 → 테스트 → 나머지 chat → image → TTS.

## 설계 방향 (개정 — 승인된 4개 요구 반영)

핵심 전환: OpenAI 전용 래퍼가 아니라 **Provider-Independent LLMClient**. 호출부는
provider도, 폴백도, circuit breaker도 모른다. 오직 "역할(role)"만 요청한다.

```
호출부 → LLMClient.chat(role="thinking", messages=..., **kwargs)
             │
             ├─ Resolver: role → [ (provider, model), ... ]  후보 체인
             ├─ CircuitBreaker: open 상태 provider 스킵
             ├─ Provider.chat(model, **kwargs)  (OpenAI/ElevenLabs/미래 Anthropic…)
             ├─ 타입 기반 예외 분류 (NotFoundError=폐기, RateLimitError=일시장애…)
             └─ Metrics 기록 (provider/model/latency/http_status/exception_type/retry_count)
```

### 1. Provider-Independent LLMClient (요구 1)
- **Provider 인터페이스** (추상):
  ```
  class LLMProvider(Protocol):
      name: str
      async def chat(self, model, messages, **kwargs) -> ProviderResponse
      async def image(self, model, prompt, **kwargs) -> ProviderResponse
      async def tts(self, model, text, **kwargs) -> ProviderResponse
      def classify_error(self, exc) -> ErrorClass   # provider별 예외→표준 등급
  ```
  - `OpenAIProvider`, `ElevenLabsProvider`가 초기 구현. 미래 `AnthropicProvider`는
    인터페이스만 맞추면 config 등록으로 추가 (코드 수정 최소).
  - **표준 에러 등급**(provider 무관): `MODEL_RETIRED`(폐기/미존재),
    `RATE_LIMITED`, `AUTH`, `TRANSIENT`(5xx/네트워크), `BAD_REQUEST`, `UNKNOWN`.
    각 provider의 `classify_error`가 자기 SDK 예외를 이 등급으로 매핑.
    → OpenAI: `NotFoundError→MODEL_RETIRED`, `RateLimitError→RATE_LIMITED`,
      `AuthenticationError→AUTH`, `APIStatusError(5xx)→TRANSIENT`.
- **LLMClient**: role 요청을 받아 resolver→circuit breaker→provider 순으로 시도.
  전 후보 소진 시 `AllProvidersExhausted(role, attempts)` 발생 → 상위(F4)가 격리.
- 위치: 신규 패키지 `app/services/llm/` (`client.py`, `providers/openai.py`,
  `providers/elevenlabs.py`, `resolver.py`, `breaker.py`, `metrics.py`, `errors.py`).
  단일 파일이 아니라 패키지 — provider 확장·테스트 격리를 위해.

### 2. config = Provider + Resolver 구조 (요구 2)
config에는 **모델명을 나열하지 않는다**. Provider 등록 + 역할 해석 규칙만 둔다.

```
# providers 등록 (자격증명·기본 옵션)
providers:
  openai:      { api_key_env: OPENAI_API_KEY }
  elevenlabs:  { api_key_env: ELEVENLABS_API_KEY }

# role → 후보 체인 (앞→뒤 폴백). provider와 model을 함께 지정.
roles:
  thinking:   [ {provider: openai, model: gpt-4o}, {provider: openai, model: gpt-4.1} ]
  formatting: [ {provider: openai, model: gpt-4o-mini} ]
  structure:  [ {provider: openai, model: gpt-4o-mini} ]
  image:      [ {provider: openai, model: gpt-image-1-mini}, {provider: openai, model: gpt-image-1} ]
  tts:        [ {provider: elevenlabs, model: eleven_flash_v2_5} ]
```

- **Resolver**: `resolve(role) -> list[(provider, model)]`. 순서 고정, 랜덤 없음(결정성).
- env 주도(JSON/쉼표구분 env로 오버라이드 가능). 기본값은 현재 운영 모델과 동일 →
  기존 동작 하위호환.
- 기존 단일 `settings.thinking_model` 등은 **role 체인의 첫 항목으로 흡수**(하위호환).

### 3. Circuit Breaker (요구 3)
provider(또는 provider+model) 단위 상태기계:

- **CLOSED** → 실패 누적. 연속 실패 `failure_threshold`(예: 5) 초과 시 **OPEN**.
- **OPEN** → `cooldown_seconds`(예: 60~300) 동안 해당 provider를 resolver가 **스킵**
  (즉시 다음 후보). cooldown 경과 시 **HALF_OPEN**.
- **HALF_OPEN** → 1건만 시험 통과 시 CLOSED 복귀, 실패 시 다시 OPEN.
- 시간 기준은 monotonic clock. **랜덤 없음**(결정성; 테스트에서 clock 주입).
- 상태 전이는 Metrics/로그로 기록 → n8n이 "provider X 차단됨" 알림 가능.
- 경계: breaker는 **감지·차단**만. "격리 큐/알림 발송"은 F4. F4-pre는 상태와 신호 제공.

### 4. 공통 Metrics (요구 4)
**모든 호출**에서 아래를 구조화 기록 (1 호출 = 1 metric record):

```
{ role, provider, model, latency_ms, http_status, exception_type,
  error_class, retry_count, attempt_index, breaker_state, outcome }
```

- `provider, model, latency, http_status, exception_type, retry_count`는 **필수**(요구 4).
- 부가: `role, error_class, breaker_state, outcome(success|fallback|exhausted)` — 관측 강화.
- 싱크: 우선 구조화 로그 + job 리포트 집계(F3의 unknown_input 패턴과 동일 철학).
  외부 시계열(Prometheus 등)은 비목표 — 인터페이스만 남겨 F4/이후 연결.
- **결정성/무부작용**: metrics 기록 실패가 본 호출을 깨뜨리지 않도록 best-effort.

### 5. 호출 지점 이관
현재 10개 호출 지점(§Evidence 표)을 `LLMClient` 사용으로 교체. **동작 계약 보존**:
- fail-closed였던 vision QA는 여전히 최종 fail-closed. 단 issue에 `error_class`
  (폐기 vs 일시장애) 기록.
- mock/generic-filler 폴백 유지하되, **`MODEL_RETIRED`가 원인일 때도** 발동하도록
  구멍 메움(현재는 quota/auth 문자열에만 발동 → 폐기 누락).
- 문자열 매칭 분류(script_generator.py:3256) → `error_class` 기반으로 교체.

## 비목표 (F4-pre에서 하지 않음)

- 파이프라인 전역 재시도·격리 큐, 알림 발송 (= F4 본체). F4-pre는 **신호·상태**까지만.
- 외부 시계열/APM 연동 (인터페이스만).
- happy_prince 로직 변경 / generic화 (= F6~F7).
- 프롬프트 내용 변경 (= F8). QA 게이트 on/off 정책 변경.

## F4-pre ↔ F4 경계 (명확화)
- **F4-pre 소유**: Provider 추상화, Resolver, Circuit Breaker(감지·차단), Metrics(기록),
  타입 기반 에러 분류, 폴백 체인.
- **F4 소유**: `AllProvidersExhausted`/breaker OPEN 신호를 받아 **격리 큐·재시도 정책·
  알림 발송**. n8n 실패 큐 연동.

## 미결 질문 (구현 착수 전 확인)

- **role별 폴백 후보 실제 목록** — 현재 계정에서 접근 가능한 모델 확정 필요
  (예: `gpt-4o` 폐기 시 `gpt-4.1`이 그 계정에 있는지).
- Circuit Breaker 임계값·cooldown 기본값 (failure_threshold, cooldown_seconds).
- breaker 단위: provider 단위 vs provider+model 단위 (폐기는 model 단위, 과부하는
  provider 단위가 자연스러움 → 혼합 정책 검토).
- `MODEL_RETIRED` vs `AUTH`(권한 없음) 구분 — 둘 다 404/403일 수 있음.
- Metrics 싱크 형식(JSON 로그 라인 vs job 리포트 필드 vs 둘 다).

## 테스트 전략 (구현 시)

- Provider mock 주입 → 표준 에러 등급 분류 정확성(`NotFoundError→MODEL_RETIRED` 등).
- resolver 체인: 첫 후보 `MODEL_RETIRED` → 다음 후보로 승계.
- circuit breaker: 연속 실패 N회 → OPEN → cooldown 내 스킵 → HALF_OPEN → 복구.
  (clock 주입으로 결정적 테스트, 랜덤 없음)
- 전 후보 소진 → `AllProvidersExhausted` + metrics `outcome=exhausted`.
- metrics 레코드에 6개 필수 필드 존재.
- 기존 mock/filler 폴백이 **MODEL_RETIRED 원인일 때** 발동(현재 구멍 회귀 테스트).
- provider-independence: 가짜 provider로 OpenAI 없이 client 동작.
- happy_prince baseline 및 NEW_FAILURES=0 불변.
