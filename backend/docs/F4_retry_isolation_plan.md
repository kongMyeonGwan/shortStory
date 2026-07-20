# F4 (계획) — 파이프라인 재시도·격리 정책 + n8n 실패 큐

> 상태: **계획만.** F3에서 구현하지 않음. F3 완료 후 별도 단계에서 감사·설계·구현.
> 이 문서는 착수 전 감사(audit) 대상 범위를 고정하기 위한 초안이다.

## 목표

2–3년 무인 운영에서 **어떤 주제의 숏폼 요청이 들어와도 배치 전체가 중단되지 않고**,
개별 실패는 격리·재시도·알림되도록 파이프라인 최상위의 실패 정책을 정의한다.
엔진(F1~F3)은 정직한 리포트(status/issues/이유)만 내고, **실패에 대한 행동 결정은
파이프라인이 소유**한다.

## F3와의 경계 (섞지 않는 이유)

- F3(및 F1/F2) 엔진은 `raise` 하지 않고 리포트만 반환하는 계층이다.
- 재시도·격리·큐잉은 **pipeline.py의 전역 QA 게이트**와 **n8n 오케스트레이션**을
  건드리므로, F 시리즈의 "엔진 국소 변경 + happy_prince 격리" 원칙과 결이 다르다.
- 전역 변경은 회귀 위험이 크므로 별도 감사가 선행되어야 한다.

## 감사(audit) 대상 — 착수 시 먼저 조사할 것

1. `pipeline.py`에서 `raise RuntimeError(...)` 하는 모든 QA 게이트 목록화.
   - 현재 확인된 예: `emotion_curve` 게이트(line ~1045, ~1863),
     `_qa_enabled(qa_capabilities, ...)`로 켜지는 다른 게이트 전부.
2. 각 게이트가 **hard-fail(발행 불가)** 인지 **degradable(경고 후 발행 가능)** 인지 분류.
3. 실패 시 부분 산출물(스크립트/이미지/오디오)이 어디까지 생성됐는지 — 재시도 시
   재사용 가능한 캐시 경계.
4. n8n 쪽 현재 트리거/에러 전파 방식(스트리밍 엔드포인트 `/api/generate/stream`).

## 설계 방향 (사용자 승인: "재시도 후 격리")

```
per-shorts:
  attempt = 0
  while attempt < MAX_RETRIES:
    result = run_pipeline(topic, failure_context=last_failure)  # 실패 이유를 다음 프롬프트에 주입
    if result.ok: publish(); break
    last_failure = result.report
    attempt += 1
  else:
    isolate(topic, last_failure)     # 실패 큐에 input + 리포트 저장
    notify_once(topic, last_failure) # 알림 1건
    # 배치는 멈추지 않고 다음 주제로 continue
```

### 핵심 규칙 (초안)

- **hard-fail QA만** 재시도 대상. degradable QA는 warning으로 발행(사용자 결정
  "degrade 발행"은 채택 안 함 — 재시도 후 격리가 1순위 정책).
- **결정성**: 재시도는 실패 이유를 프롬프트에 주입해 LLM 출력을 바꾸는 것이며,
  같은 입력을 무한 반복하지 않는다. `MAX_RETRIES`(예: 2~3) 상한.
- **격리 큐**: `input(주제/파라미터) + 실패 리포트(어느 게이트/이유) + 재시도 이력`을
  구조화 저장. n8n이 이 큐를 주기적으로 집계.
- **관측성 연동**: F3 summary의 `unknown_input_rate` 같은 신호를 임계로 삼아,
  "미지 입력 급증"을 실패와 별개의 조기 경보로 사용.
- **알림 억제**: 동일 원인 연속 실패는 알림 1건으로 묶어 노이즈 방지.

## 미결 질문 (설계 단계에서 사용자 확인 필요)

- `MAX_RETRIES` 값과 재시도 간 백오프.
- 격리 큐의 저장소(파일/DB/n8n 자체 큐)와 보존 기간(2–3년 운영 → 로테이션 정책).
- 어떤 QA를 hard-fail로 둘지 최종 분류표.
- 실패 큐를 사람이 언제·어떻게 리뷰하는지(운영 루프).

## 비목표 (F4에서 하지 않음)

- 엔진 내부 로직 변경(F1~F3 재작업).
- happy_prince 경로 변경.
- 특정 주제 전용 처리.
