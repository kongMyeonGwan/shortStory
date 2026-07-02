# P2 Subtitle Overflow & Preview Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Resolve final-render subtitle overflow while preserving the P1 semantic wrapping policy, lock subtitle placement around `subtitle_y_ratio=0.75`, and add a preview/testing surface before deciding whether to enlarge font sizes.

**Architecture:** Keep the production render path centered on the existing `wrap_subtitle_text()` and `write_ass_file()` functions. P2 should not introduce a new safe wrapping function; instead it should add layout diagnostics, renderer/preview parity, and only the minimum overflow fallback needed for cases P1 cannot solve, such as unspaced long CJK strings. Preview logic should reuse the same calculations as ASS rendering so tests reflect actual video output.

**Tech Stack:** Python 3.9, unittest, FastAPI, FFmpeg ASS subtitles, existing backend virtualenv at `backend/.venv/Scripts/python.exe`.

---

## Scope and Non-Goals

### In Scope

1. Subtitle overflow detection and prevention.
2. Safe width calculation verification and renderer/preview parity.
3. `subtitle_y_ratio=0.75` position lock and regression coverage.
4. Font size enlargement decision support through tests and preview metrics.
5. Subtitle preview test function/API design.
6. Regression fixtures based on representative high-quality short-form subtitle samples.
7. Optional `subtitle_preview.png` visual preview generation for human inspection.

### Out of Scope Until Explicit Approval

1. Changing `subtitle_y_ratio` away from `0.75`.
2. Enlarging subtitle font size beyond the current renderer behavior before preview/test evidence is reviewed.
3. Replacing `wrap_subtitle_text()` with a new `wrap_subtitle_text_safe()` function.
4. Changing P1 semantic splitting policy for normal spaced Korean phrases.
5. Supporting `_italic_` markdown. Only `**bold**` styling remains in scope.

---

## Current Code Map

### Modify Targets

| File | Responsibility | P2 Role |
|---|---|---|
| `backend/app/utils/ffmpeg_helpers.py` | ASS subtitle rendering, safe width, max chars, y position, wrapping before burn-in | Main production path for overflow prevention and renderer defaults |
| `backend/app/services/subtitle_preview.py` | Lightweight subtitle preview metrics | Make preview calculations match production renderer and expose richer overflow diagnostics |
| `backend/tests/test_subtitle_preview.py` | Current layout/overflow unit tests | Add P2 regression tests for overflow, safe width, y position, renderer/preview parity |
| `backend/tests/test_subtitle_splitting.py` | Semantic wrapping tests | Add only targeted overflow fallback tests that touch wrapping behavior, not layout style |
| `backend/tests/fixtures/masterpiece_subtitles.json` | Representative generated subtitle samples | Fixture-based regression coverage for P2 wrapping/preview/ASS contracts |
| `backend/tests/test_subtitle_render_smoke.py` | Real render smoke tests | Verify 1080x1920 ASS/MP4 generation and fixture compatibility |
| `backend/app/routers/generate.py` or new `backend/app/routers/subtitle_preview.py` | FastAPI routes | Optional preview endpoint after service tests are stable |
| `backend/app/main.py` | Router registration | Register preview router only if a new route file is added |

### Existing Functions to Preserve

- `wrap_subtitle_text(text: str, max_chars: int = 16) -> str` in `backend/app/utils/ffmpeg_helpers.py`
- `calculate_subtitle_safe_width(video_width=1080, safe_width_ratio=0.84, margin_l=100, margin_r=100) -> int`
- `calculate_cjk_max_chars(safe_width: int, font_size: int) -> int`
- `calculate_subtitle_margin_v(height=1920, subtitle_y_ratio=0.75) -> int`
- `write_ass_file(..., subtitle_y_ratio=0.75, safe_width_ratio=0.84, margin_l=100, margin_r=100)`
- `build_subtitle_preview(...)` in `backend/app/services/subtitle_preview.py`

---

## P2 Requirement Matrix

| Requirement | Current State | Plan Task |
|---|---|---|
| Subtitle Overflow 해결 | Preview can detect extreme overflow, but single unspaced CJK can still overflow because `wrap_subtitle_text()` returns unchanged when `len(words) <= 1` | Task 2, Task 3 |
| Safe Width 계산 | `calculate_subtitle_safe_width()` exists and currently returns `880` for 1080 width, ratio 0.84, margins 100/100 | Task 1, Task 4 |
| `subtitle_y_ratio = 0.75` 위치 | `calculate_subtitle_margin_v(1920, 0.75)` returns `480`; `write_ass_file()` uses it | Task 1, Task 5 |
| 자막 크기 확대는 테스트 결과 후 결정 | Current renderer uses `fs114` single-line, `fs92` double-line; preview default is `font_size=98`, creating mismatch | Task 4, Task 6 |
| Subtitle Preview 테스트 기능 설계 | `build_subtitle_preview()` exists as service helper; no obvious FastAPI route currently exposes it | Task 4, Task 7 |

---

## Task 1: Lock Current Layout Baseline Before P2 Changes

**수정 대상 파일**
- Test: `backend/tests/test_subtitle_preview.py`

**수정 함수**
- No production function changes.
- Add/adjust tests around existing functions:
  - `calculate_subtitle_safe_width()`
  - `calculate_cjk_max_chars()`
  - `calculate_subtitle_margin_v()`
  - `write_ass_file()`

**현재 문제**
- P2 작업이 overflow, safe width, position, font size를 동시에 건드릴 수 있어 회귀 원인을 구분하기 어렵다.
- 현재 renderer 기준값은 일부 테스트가 있지만, P2 착수 전 baseline을 더 명확히 고정해야 한다.

**수정 방향**
- Production 코드는 건드리지 않는다.
- 현재 확정된 기준값을 테스트로 잠근다:
  - 1080x1920, `safe_width_ratio=0.84`, `margin_l=100`, `margin_r=100` → safe width `880`
  - `subtitle_y_ratio=0.75` → `MarginV=480`
  - single-line ASS output → `fs114`
  - double-line ASS output → `fs92`

**테스트 계획**

- [ ] **Step 1: Add/confirm baseline tests**

Add tests only if not already present or if current tests do not name the P2 contract clearly.

```python
def test_p2_baseline_safe_width_and_y_position_are_locked(self):
    from app.utils.ffmpeg_helpers import calculate_subtitle_margin_v, calculate_subtitle_safe_width

    self.assertEqual(
        calculate_subtitle_safe_width(video_width=1080, safe_width_ratio=0.84, margin_l=100, margin_r=100),
        880,
    )
    self.assertEqual(calculate_subtitle_margin_v(height=1920, subtitle_y_ratio=0.75), 480)
```

- [ ] **Step 2: Run baseline preview tests**

Run:

```bash
cd /d/bibe/short/backend
./.venv/Scripts/python.exe -m unittest tests.test_subtitle_preview
```

Expected:

```text
OK
```

**예상 위험 요소**
- Existing tests already cover much of this; avoid duplicating identical tests unless names clarify P2 intent.
- Do not change safe width constants in this task.

---

## Task 2: Reproduce Real Overflow Case for Unspaced CJK Text

**수정 대상 파일**
- Test: `backend/tests/test_subtitle_preview.py`
- Possibly Test: `backend/tests/test_subtitle_splitting.py`

**수정 함수**
- Test-only at first.
- Target production function later: `wrap_subtitle_text()`.

**현재 문제**
- `wrap_subtitle_text()` currently returns unchanged for `len(words) <= 1`.
- This is correct for normal short words but fails for a very long CJK token with no spaces, e.g. `아주아주아주아주아주아주아주아주아주긴단어`.
- Existing test `test_build_subtitle_preview_detects_extreme_overflow` confirms overflow detection, but P2 must decide whether this remains only a warning or becomes an automatic fallback split.

**수정 방향**
- First add a failing test that describes the desired P2 behavior: a long unspaced CJK string should be split by visible length as a last-resort overflow fallback.
- This fallback must only activate when semantic word wrapping is impossible.
- It must not affect normal spaced Korean semantic splits from P1.

**테스트 계획**

- [ ] **Step 1: Write failing overflow-prevention test**

Add to `backend/tests/test_subtitle_splitting.py`:

```python
def test_wrap_subtitle_splits_long_unspaced_cjk_to_prevent_overflow(self):
    from app.utils.ffmpeg_helpers import wrap_subtitle_text

    text = "아주아주아주아주아주아주아주아주아주긴단어"
    wrapped = wrap_subtitle_text(text, max_chars=8)

    self.assertIn("\\N", wrapped)
    for line in wrapped.split("\\N"):
        self.assertLessEqual(len(line.replace("**", "")), 8)
```

- [ ] **Step 2: Verify RED**

Run:

```bash
cd /d/bibe/short/backend
./.venv/Scripts/python.exe -m unittest tests.test_subtitle_splitting.TestSubtitleSplitting.test_wrap_subtitle_splits_long_unspaced_cjk_to_prevent_overflow
```

Expected before implementation:

```text
FAIL
```

Expected reason:

```text
AssertionError: '\\N' not found in ...
```

**예상 위험 요소**
- Character-level splitting can damage readability, so it must be last-resort only.
- Korean words without spaces may be split mid-word. This is acceptable only when the alternative is visual overflow.
- Bold tag preservation for long styled unspaced text may require a separate test if such input appears in real scripts.

---

## Task 3: Add Last-Resort Overflow Fallback Inside Existing `wrap_subtitle_text()`

**수정 대상 파일**
- Modify: `backend/app/utils/ffmpeg_helpers.py`
- Test: `backend/tests/test_subtitle_splitting.py`

**수정 함수**
- `wrap_subtitle_text(text: str, max_chars: int = 16) -> str`

**현재 문제**
- Semantic splitting handles spaced Korean well.
- Unspaced CJK text cannot be split by `find_best_semantic_wrap_split()` because `text.split()` produces one word.
- Returning unchanged can produce hard overflow in the final ASS render.

**수정 방향**
- Do not create `wrap_subtitle_text_safe()`.
- Keep existing newline preservation and semantic split behavior.
- Add a local fallback branch when:
  - `visible_len(text) > max_chars`
  - `len(words) <= 1`
  - text appears CJK or has no usable whitespace boundary
- Split by visible character count into chunks of `max_chars`.
- Preserve current `**` styling where practical. If a styled single unspaced token is not currently supported, add a second test before implementing style-aware chunking.

**Implementation Sketch**

Inside existing `wrap_subtitle_text()` after `words = text.split()` and before `if len(words) <= 1: return text`, use a helper local to the module or private function:

```python
def _split_long_visible_text(text: str, max_chars: int) -> list[str]:
    chunks = []
    current = []
    visible_count = 0
    i = 0
    while i < len(text):
        if text[i:i + 2] == "**":
            current.append("**")
            i += 2
            continue
        current.append(text[i])
        visible_count += 1
        i += 1
        if visible_count >= max_chars:
            chunks.append("".join(current).strip())
            current = []
            visible_count = 0
    if current:
        chunks.append("".join(current).strip())
    return [chunk for chunk in chunks if chunk]
```

Then:

```python
if len(words) <= 1:
    return ass_newline.join(_split_long_visible_text(text, max_chars=max_chars))
```

**테스트 계획**

- [ ] **Step 1: Implement minimal fallback**
- [ ] **Step 2: Run the new long-CJK test**

Run:

```bash
cd /d/bibe/short/backend
./.venv/Scripts/python.exe -m unittest tests.test_subtitle_splitting.TestSubtitleSplitting.test_wrap_subtitle_splits_long_unspaced_cjk_to_prevent_overflow
```

Expected:

```text
OK
```

- [ ] **Step 3: Run all subtitle splitting tests**

Run:

```bash
./.venv/Scripts/python.exe -m unittest tests.test_subtitle_splitting
```

Expected:

```text
OK
```

**예상 위험 요소**
- Naive chunking may split punctuation awkwardly.
- `**` tags can be split across lines if not handled carefully.
- If a chunk starts or ends with an unmatched `**`, ASS highlighting may break. Add a style-specific test before accepting styled unspaced fallback.

---

## Task 4: Make Subtitle Preview Match Production Renderer Defaults

**수정 대상 파일**
- Modify: `backend/app/services/subtitle_preview.py`
- Test: `backend/tests/test_subtitle_preview.py`

**수정 함수**
- `build_subtitle_preview(...)`
- `_estimate_cjk_line_width(...)`

**현재 문제**
- Production renderer uses:
  - `font_size=92` for wrap/max char calculation in `write_ass_file()`
  - `fs114` for single-line ASS text
  - `fs92` for double-line ASS text
- Preview currently defaults to `font_size=98`, which can drift from actual ASS rendering.
- This weakens preview as a decision tool for P2 font size expansion.

**수정 방향**
- Preview should report both:
  - `wrap_font_size`: the font size used to calculate wrapping threshold, default `92`
  - `render_font_size`: the actual expected rendered font size, `114` for one line and `92` for multi-line
- Keep backward-compatible `font_size` in response only if needed, but internally align with production.
- Use the same safe width and margin calculations as `write_ass_file()`.

**테스트 계획**

- [ ] **Step 1: Write failing preview parity test**

Add to `backend/tests/test_subtitle_preview.py`:

```python
def test_build_subtitle_preview_uses_renderer_font_sizes(self):
    from app.services.subtitle_preview import build_subtitle_preview

    single = build_subtitle_preview("내려다봤죠")
    self.assertEqual(single["line_count"], 1)
    self.assertEqual(single["render_font_size"], 114)
    self.assertEqual(single["wrap_font_size"], 92)

    double = build_subtitle_preview("그런데 도시를 내려다봤죠")
    self.assertEqual(double["line_count"], 2)
    self.assertEqual(double["render_font_size"], 92)
    self.assertEqual(double["wrap_font_size"], 92)
```

- [ ] **Step 2: Verify RED**

Run:

```bash
cd /d/bibe/short/backend
./.venv/Scripts/python.exe -m unittest tests.test_subtitle_preview.TestSubtitleLayoutCalculations.test_build_subtitle_preview_uses_renderer_font_sizes
```

Expected:

```text
FAIL or ERROR
```

Expected reason:

```text
KeyError: 'render_font_size'
```

- [ ] **Step 3: Implement preview response fields**

Update `build_subtitle_preview()` to include:

```python
wrap_font_size = 92
max_chars = calculate_cjk_max_chars(safe_width=safe_width_px, font_size=wrap_font_size)
wrapped = wrap_subtitle_text(text, max_chars=max_chars)
lines = _split_ass_lines(wrapped)
render_font_size = 92 if len(lines) > 1 else 114
estimated_line_widths = [_estimate_cjk_line_width(line, render_font_size) for line in lines]
```

Return fields:

```python
"wrap_font_size": wrap_font_size,
"render_font_size": render_font_size,
```

- [ ] **Step 4: Run preview tests**

Run:

```bash
./.venv/Scripts/python.exe -m unittest tests.test_subtitle_preview
```

Expected:

```text
OK
```

**예상 위험 요소**
- Existing tests expect `preview["font_size"] == 98`; update that assertion only after deciding whether `font_size` remains as an alias.
- If estimated width uses `render_font_size=114` for single-line, some previously non-overflowing single-line strings may now be flagged as overflow. That is likely more accurate, not necessarily a bug.

---

## Task 5: Strengthen Safe Width and `subtitle_y_ratio=0.75` Regression in ASS Output

**수정 대상 파일**
- Modify only if tests reveal mismatch: `backend/app/utils/ffmpeg_helpers.py`
- Test: `backend/tests/test_subtitle_preview.py`

**수정 함수**
- `calculate_subtitle_safe_width(...)`
- `calculate_subtitle_margin_v(...)`
- `write_ass_file(...)`

**현재 문제**
- Safe width and y ratio are already implemented, but P2 needs them treated as production layout contracts.
- `write_ass_file()` currently accepts parameters, but `build_scene_video_cmd()` calls it with defaults.
- If defaults drift, actual video position can move unexpectedly.

**수정 방향**
- Keep `subtitle_y_ratio=0.75` as the default.
- Keep `safe_width_ratio=0.84`, `margin_l=100`, `margin_r=100` unless preview evidence says otherwise.
- Add a smoke test that representative ASS output contains `MarginV=480` and no line exceeds safe width under the preview estimator.

**테스트 계획**

- [ ] **Step 1: Add representative ASS layout test**

```python
def test_write_ass_file_p2_layout_contract_for_representative_lines(self):
    from app.utils.ffmpeg_helpers import SubtitleSpec, write_ass_file
    from app.services.subtitle_preview import build_subtitle_preview
    import tempfile
    from pathlib import Path

    samples = [
        "그런데 도시를 내려다봤죠",
        "황금과 보석을 모두 나누어주기로 결심했어요",
        "진정한 행복은 나누는 데 있었습니다",
    ]

    with tempfile.TemporaryDirectory() as tmpdir:
        output_path = Path(tmpdir) / "p2_layout.ass"
        write_ass_file(
            subtitles=[SubtitleSpec(text=s, start_time=i, end_time=i + 1) for i, s in enumerate(samples)],
            visual_tone="neutral",
            output_path=output_path,
            width=1080,
            height=1920,
            subtitle_y_ratio=0.75,
            safe_width_ratio=0.84,
            margin_l=100,
            margin_r=100,
        )
        ass_text = output_path.read_text(encoding="utf-8")

    self.assertIn(",100,100,480,1", ass_text)
    for sample in samples:
        preview = build_subtitle_preview(sample)
        self.assertFalse(preview["overflow"], sample)
```

- [ ] **Step 2: Run test**

Run:

```bash
cd /d/bibe/short/backend
./.venv/Scripts/python.exe -m unittest tests.test_subtitle_preview.TestSubtitleLayoutCalculations.test_write_ass_file_p2_layout_contract_for_representative_lines
```

Expected:

```text
OK
```

**예상 위험 요소**
- Preview estimator is approximate; passing preview metrics does not guarantee pixel-perfect FFmpeg output.
- However, this test is still useful as a fast guardrail before expensive render checks.

---

## Task 6: Font Size Expansion Decision Gate

**수정 대상 파일**
- Test first: `backend/tests/test_subtitle_preview.py`
- Modify later only with approval: `backend/app/utils/ffmpeg_helpers.py`, `backend/app/services/subtitle_preview.py`

**수정 함수**
- `write_ass_file(...)`
- `build_subtitle_preview(...)`
- Possibly `calculate_cjk_max_chars(...)` if font estimates change

**현재 문제**
- Current renderer uses `fs114` for single-line and `fs92` for multi-line.
- User explicitly requested that font size enlargement should be decided only after test results.
- Enlarging font without safe width recalibration can reintroduce overflow.

**수정 방향**
- Do not enlarge font in the first P2 implementation pass.
- Add preview comparison tests or a helper function that can evaluate candidate font sizes without changing production defaults.
- Candidate values should be treated as data in preview only, not production defaults.

**테스트 계획**

- [ ] **Step 1: Add preview candidate font evaluation test**

```python
def test_build_subtitle_preview_can_evaluate_candidate_font_size_without_changing_defaults(self):
    from app.services.subtitle_preview import build_subtitle_preview

    default_preview = build_subtitle_preview("그런데 도시를 내려다봤죠")
    larger_preview = build_subtitle_preview("그런데 도시를 내려다봤죠", font_size=104)

    self.assertEqual(default_preview["wrap_font_size"], 92)
    self.assertEqual(default_preview["render_font_size"], 92)
    self.assertEqual(larger_preview["requested_font_size"], 104)
    self.assertIn("overflow", larger_preview)
```

- [ ] **Step 2: Implement only preview-side candidate reporting**

Return additional field if a candidate font size is supplied:

```python
"requested_font_size": font_size,
```

No change to `write_ass_file()` font sizes in this task.

**예상 위험 요소**
- Ambiguous `font_size` parameter can mean wrap font, render font, or requested candidate. Rename/clarify response fields to prevent misuse.
- If this becomes confusing, split parameters into `wrap_font_size` and `render_font_size_candidate` in a later approved task.

---

## Task 7: Subtitle Preview Test Function/API Design

**수정 대상 파일**
- Preferred service first: `backend/app/services/subtitle_preview.py`
- Optional API route: create `backend/app/routers/subtitle_preview.py`
- Optional registration: modify `backend/app/main.py`
- Test: create `backend/tests/test_subtitle_preview_api.py` if route is approved

**수정 함수**
- `build_subtitle_preview(...)`
- Optional FastAPI endpoint: `POST /api/subtitle/preview`

**현재 문제**
- `build_subtitle_preview()` exists but is not exposed as an API route.
- n8n/Next.js operators need a cheap way to preview wrapping/overflow without rendering a full video.

**수정 방향**
- Keep the core as a pure service function first.
- Add API only after service metrics are stable.
- API request should be minimal:

```json
{
  "text": "그런데 도시를 내려다봤죠",
  "width": 1080,
  "height": 1920,
  "subtitle_y_ratio": 0.75,
  "safe_width_ratio": 0.84
}
```

- API response should be deterministic and render-oriented:

```json
{
  "input": "그런데 도시를 내려다봤죠",
  "wrapped": "그런데 도시를\\N내려다봤죠",
  "lines": ["그런데 도시를", "내려다봤죠"],
  "line_count": 2,
  "safe_width_px": 880,
  "estimated_line_widths": [824, 515],
  "overflow": false,
  "subtitle_y_ratio": 0.75,
  "target_y": 1440,
  "margin_v": 480,
  "wrap_font_size": 92,
  "render_font_size": 92
}
```

**테스트 계획**

- [ ] **Step 1: Add service-level preview contract tests first**

Run:

```bash
cd /d/bibe/short/backend
./.venv/Scripts/python.exe -m unittest tests.test_subtitle_preview
```

Expected:

```text
OK
```

- [ ] **Step 2: If API route is approved, add route test**

Create `backend/tests/test_subtitle_preview_api.py`:

```python
import unittest
from fastapi.testclient import TestClient
from app.main import app


class TestSubtitlePreviewApi(unittest.TestCase):
    def test_subtitle_preview_api_returns_layout_metrics(self):
        client = TestClient(app)

        response = client.post("/api/subtitle/preview", json={"text": "그런데 도시를 내려다봤죠"})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["wrapped"], "그런데 도시를\\N내려다봤죠")
        self.assertEqual(data["subtitle_y_ratio"], 0.75)
        self.assertEqual(data["margin_v"], 480)
        self.assertFalse(data["overflow"])
```

- [ ] **Step 3: Verify RED before adding route**

Run:

```bash
./.venv/Scripts/python.exe -m unittest tests.test_subtitle_preview_api
```

Expected before route implementation:

```text
FAIL
```

Expected reason:

```text
404 Not Found
```

**예상 위험 요소**
- Adding a router changes public API surface. Confirm route path before implementation.
- If imported `app.main` has side effects, API tests may be slower than service tests.
- Do not let preview route mutate files or generate video; it must remain read-only and cheap.

---

## Task 8: Final Verification Pass

**수정 대상 파일**
- No new production changes.
- Use tests only.

**수정 함수**
- None.

**현재 문제**
- P2 touches render layout, preview metrics, and wrapping fallback. A narrow test pass is not enough.

**수정 방향**
- Run all subtitle-related tests.
- If API route is added, run API route tests too.
- Do not claim P2 complete until tests pass in the project virtualenv.

**테스트 계획**

- [ ] **Step 1: Run subtitle splitting tests**

```bash
cd /d/bibe/short/backend
./.venv/Scripts/python.exe -m unittest tests.test_subtitle_splitting
```

Expected:

```text
OK
```

- [ ] **Step 2: Run subtitle preview tests**

```bash
./.venv/Scripts/python.exe -m unittest tests.test_subtitle_preview
```

Expected:

```text
OK
```

- [ ] **Step 3: Run preview API tests if API route was implemented**

```bash
./.venv/Scripts/python.exe -m unittest tests.test_subtitle_preview_api
```

Expected:

```text
OK
```

- [ ] **Step 4: Optional full backend test run if runtime allows**

```bash
./.venv/Scripts/python.exe -m unittest discover tests
```

Expected:

```text
OK
```

**예상 위험 요소**
- Full test discovery may include slower or environment-dependent tests. If full discovery fails outside the subtitle scope, report the exact failing tests instead of hiding them.
- Do not change font size defaults in this pass unless preview evidence and user approval explicitly authorize it.

---

## Approval Checkpoints

### Checkpoint A: After Task 2 RED

Confirm whether long unspaced CJK overflow should be auto-split or only flagged by preview.

Recommended decision: auto-split as last-resort because visible overflow directly damages final video quality.

### Checkpoint B: After Task 4 Preview/Renderer Parity

Review preview output fields and decide whether `font_size=98` should be removed, kept as compatibility alias, or renamed.

Recommended decision: keep response compatibility only if frontend/n8n currently consumes `font_size`; otherwise move to explicit `wrap_font_size` and `render_font_size`.

### Checkpoint C: Before Any Font Size Enlargement

Use preview metrics across representative Korean sentences. Only enlarge if:

1. No representative line overflows.
2. `subtitle_y_ratio=0.75` still looks visually balanced.
3. Multi-line subtitles remain readable without covering important visual content.

---

## Self-Review

### Spec Coverage

- Subtitle Overflow 해결: Task 2, Task 3, Task 5.
- Safe Width 계산: Task 1, Task 4, Task 5.
- `subtitle_y_ratio=0.75`: Task 1, Task 5, Task 7.
- 자막 크기 확대는 테스트 결과 확인 후 결정: Task 4, Task 6, Checkpoint C.
- Subtitle Preview 테스트 기능 설계: Task 4, Task 7.

### Placeholder Scan

No `TBD`, `TODO`, or unspecified "add tests" steps remain. Each test step includes concrete file, test name, command, and expected result.

### Type and Name Consistency

Function names match current code:

- `wrap_subtitle_text`
- `calculate_subtitle_safe_width`
- `calculate_cjk_max_chars`
- `calculate_subtitle_margin_v`
- `write_ass_file`
- `build_subtitle_preview`

No new `wrap_subtitle_text_safe()` function is introduced.
