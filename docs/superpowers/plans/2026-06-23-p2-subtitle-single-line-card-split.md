# P2 Subtitle Single-Line Card Split Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stabilize P2 subtitles so every rendered subtitle card is one line with no Markdown markers, no ASS `\\N`, no font-shrink workaround, and long Korean text is handled upstream by semantic card splitting.

**Architecture:** The normal path is `pipeline._split_text_into_phrases()` producing short semantic `SubtitleSpec` cards, using the shared P1 semantic policies in `app.utils.subtitle_text`. `wrap_subtitle_text()` remains as the final safety guard before ASS rendering: it normalizes bad input, removes Markdown markers, and prevents multiline ASS output. Preview and actual ASS generation share `build_subtitle_render_plan()` so their contracts stay identical.

**Tech Stack:** Python 3.9, `unittest`, FastAPI backend helpers, FFmpeg ASS subtitles, existing backend virtualenv at `backend/.venv/Scripts/python.exe`.

---

## File Structure

- Modify: `backend/app/utils/subtitle_text.py`
  - Keep P1 semantic policy helpers.
  - Extend shared text cleaning so visible length and semantic decisions remove `**`, `*`, `__`, `_` consistently.
  - Add a shared semantic card split helper if needed, rather than duplicating terminal predicate / connector / semantic unit scoring in `pipeline.py`.

- Modify: `backend/app/services/pipeline.py`
  - Keep `split_long_phrase()` and `_split_text_into_phrases()` as the upstream card split path.
  - Replace scattered Hook/normal max length logic with `_get_subtitle_card_max_len(scene_number, is_cjk)`.
  - Use `subtitle_text.py` semantic scoring/policies for Korean card splitting.
  - Add a documentation TODO for future Character Consistency Validation outside this P2 scope.

- Modify: `backend/app/utils/ffmpeg_helpers.py`
  - Keep `wrap_subtitle_text()` as a final safety guard.
  - Remove all Markdown markers before ASS text is built.
  - Guarantee `wrap_subtitle_text()` never creates `\\N` and `build_subtitle_render_plan()` always returns `line_count == 1`.
  - Remove dynamic font scaling as an overflow solution; overflow should be treated as an upstream card split issue.

- Modify: `backend/app/services/subtitle_preview.py`
  - Use the same `build_subtitle_render_plan()` contract as `write_ass_file()`.
  - Return `lines == [wrapped]`, `line_count == 1`, and no `\\N`.
  - Keep overflow warning as an upstream card split signal.

- Create: `backend/tests/test_subtitle_contract.py`
  - New focused contract tests for Markdown removal, single-line safety guard, render plan, preview/ASS parity, and one-Dialogue-per-card structure.

- Modify: `backend/tests/test_subtitle_splitting.py`
  - Replace old `wrap_subtitle_text()` two-line expectations with upstream card split expectations.
  - Remove `max_len=10` policy tests and replace with Hook 20-25 / normal 15-18 policy tests.
  - Add Korean particle/object regression tests so object phrases and particles (`을/를/이/가/은/는`) are not split apart.

- Modify: `backend/tests/test_subtitle_preview.py`
  - Update existing preview tests from two-line policy to one-line render contract.

- Modify: `backend/tests/test_subtitle_render_smoke.py`
  - Update fixture preview/render smoke assertions to one-line/no-`\\N` policy.
  - Add real FFmpeg smoke coverage for split single-line cards when FFmpeg is available.

---

## Task 1: Add P2 Contract RED Tests

**Files:**
- Create: `backend/tests/test_subtitle_contract.py`
- Modify: none in production

- [ ] **Step 1: Create failing contract tests**

Create `backend/tests/test_subtitle_contract.py` with:

```python
import tempfile
import unittest
from pathlib import Path

from app.services.subtitle_preview import build_subtitle_preview
from app.utils.ffmpeg_helpers import (
    SUBTITLE_SINGLE_LINE_FONT_SIZE,
    SubtitleSpec,
    build_subtitle_render_plan,
    wrap_subtitle_text,
    write_ass_file,
)


class TestSubtitleContract(unittest.TestCase):
    def _dialogue_lines(self, ass_text: str) -> list[str]:
        return [line for line in ass_text.splitlines() if line.startswith("Dialogue:")]

    def test_wrap_subtitle_text_removes_all_markdown_markers(self):
        wrapped = wrap_subtitle_text("**강조** *별표* __밑줄__ _기울임_")

        self.assertEqual(wrapped, "강조 별표 밑줄 기울임")
        self.assertNotIn("**", wrapped)
        self.assertNotIn("*", wrapped)
        self.assertNotIn("__", wrapped)
        self.assertNotIn("_", wrapped)

    def test_write_ass_file_final_dialogue_never_exposes_markdown_markers(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "markdown.ass"
            write_ass_file(
                subtitles=[
                    SubtitleSpec(
                        text="**강조** *별표* __밑줄__ _기울임_",
                        start_time=0.0,
                        end_time=1.0,
                    )
                ],
                visual_tone="neutral",
                output_path=output_path,
            )
            ass_text = output_path.read_text(encoding="utf-8")

        dialogue_lines = self._dialogue_lines(ass_text)
        self.assertEqual(len(dialogue_lines), 1)
        dialogue = dialogue_lines[0]
        self.assertNotIn("**", dialogue)
        self.assertNotIn("*", dialogue)
        self.assertNotIn("__", dialogue)
        self.assertNotIn("_", dialogue)

    def test_wrap_subtitle_text_never_outputs_ass_newline(self):
        samples = [
            "첫 줄\n둘째 줄",
            "첫 줄\\n둘째 줄",
            "첫 줄\\N둘째 줄",
            "첫 줄\r\n둘째 줄",
        ]

        for sample in samples:
            wrapped = wrap_subtitle_text(sample)
            self.assertNotIn("\\N", wrapped, sample)
            self.assertNotIn("\n", wrapped, sample)
            self.assertNotIn("\r", wrapped, sample)

    def test_wrap_subtitle_text_remains_last_safety_guard_for_bad_input(self):
        wrapped = wrap_subtitle_text("**페어 도시로\\N날아갔습니다**")

        self.assertEqual(wrapped, "페어 도시로 날아갔습니다")
        self.assertNotIn("\\N", wrapped)
        self.assertNotIn("**", wrapped)

    def test_build_subtitle_render_plan_is_always_single_line(self):
        plan = build_subtitle_render_plan("페어 도시로 날아갔습니다", safe_width=880)

        self.assertEqual(plan["line_count"], 1)
        self.assertEqual(len(plan["lines"]), 1)
        self.assertEqual(plan["lines"], [plan["wrapped"]])
        self.assertNotIn("\\N", plan["wrapped"])
        self.assertNotIn("\\N", plan["ass_text"])

    def test_render_plan_does_not_shrink_font_to_fit_long_text(self):
        plan = build_subtitle_render_plan(
            "이 문장은 카드 스플릿이 필요한 매우 긴 한국어 자막 문장입니다",
            safe_width=880,
        )

        self.assertEqual(plan["line_count"], 1)
        self.assertEqual(plan["font_size"], SUBTITLE_SINGLE_LINE_FONT_SIZE)

    def test_preview_ass_text_matches_write_ass_file_dialogue_text_single_line_contract(self):
        text = "페어 도시로 날아갔습니다"
        preview = build_subtitle_preview(text)

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "preview_parity.ass"
            write_ass_file(
                subtitles=[SubtitleSpec(text=text, start_time=0.0, end_time=1.0)],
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

        dialogue_lines = self._dialogue_lines(ass_text)
        self.assertEqual(len(dialogue_lines), 1)
        self.assertIn(preview["ass_text"], dialogue_lines[0])
        self.assertEqual(preview["line_count"], 1)
        self.assertNotIn("\\N", preview["ass_text"])
        self.assertNotIn("\\N", dialogue_lines[0])

    def test_preview_uses_same_render_plan_contract_as_ass_generation(self):
        text = "페어 도시로 날아갔습니다"
        safe_width = 880

        preview = build_subtitle_preview(text)
        plan = build_subtitle_render_plan(text, safe_width=safe_width)

        self.assertEqual(preview["wrapped"], plan["wrapped"])
        self.assertEqual(preview["lines"], plan["lines"])
        self.assertEqual(preview["line_count"], plan["line_count"])
        self.assertEqual(preview["ass_text"], plan["ass_text"])

    def test_write_ass_file_outputs_one_dialogue_per_subtitle_card(self):
        subtitles = [
            SubtitleSpec(text="페어 도시로", start_time=0.0, end_time=0.7),
            SubtitleSpec(text="날아갔습니다", start_time=0.7, end_time=1.4),
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "cards.ass"
            write_ass_file(subtitles=subtitles, visual_tone="neutral", output_path=output_path)
            ass_text = output_path.read_text(encoding="utf-8")

        dialogue_lines = self._dialogue_lines(ass_text)
        self.assertEqual(len(dialogue_lines), len(subtitles))
        for line in dialogue_lines:
            self.assertNotIn("\\N", line)

    def test_ass_uses_single_opaque_box_style_without_multiline_dialogue(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "single_box.ass"
            write_ass_file(
                subtitles=[
                    SubtitleSpec(text="페어 도시로", start_time=0.0, end_time=0.7),
                    SubtitleSpec(text="날아갔습니다", start_time=0.7, end_time=1.4),
                ],
                visual_tone="neutral",
                output_path=output_path,
            )
            ass_text = output_path.read_text(encoding="utf-8")

        style_lines = [line for line in ass_text.splitlines() if line.startswith("Style: Default")]
        dialogue_lines = self._dialogue_lines(ass_text)

        self.assertEqual(len(style_lines), 1)
        self.assertIn(",3,", style_lines[0])
        for dialogue in dialogue_lines:
            self.assertNotIn("\\N", dialogue)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run contract tests to verify RED**

Run:

```bash
cd /d/bibe/short/backend
./.venv/Scripts/python.exe -m unittest tests.test_subtitle_contract
```

Expected:

```text
FAILED
```

Expected failing reasons include:

```text
AssertionError: '**강조** 별표 밑줄 기울임' != '강조 별표 밑줄 기울임'
AssertionError: 92 != 114
```

Do not modify production code until these failures are observed.

---

## Task 2: Add Card Split RED Tests Including Korean Particle/Object Regression

**Files:**
- Modify: `backend/tests/test_subtitle_splitting.py`
- Production untouched

- [ ] **Step 1: Add new failing/contract card split tests**

Append these methods inside `TestSubtitleSplitting` in `backend/tests/test_subtitle_splitting.py`:

```python
    def test_scene_subtitle_card_limit_uses_hook_and_normal_policy(self):
        from app.services.pipeline import _get_subtitle_card_max_len

        self.assertEqual(_get_subtitle_card_max_len(scene_number=1, is_cjk=True), 25)
        self.assertEqual(_get_subtitle_card_max_len(scene_number=2, is_cjk=True), 18)
        self.assertEqual(_get_subtitle_card_max_len(scene_number=2, is_cjk=False), 24)

    def test_normal_scene_splits_long_sentence_into_semantic_cards(self):
        from app.services.pipeline import _split_text_into_phrases

        phrases = _split_text_into_phrases("페어 도시로 날아갔습니다", max_len=18)

        self.assertEqual(phrases, ["페어 도시로", "날아갔습니다"])

    def test_hook_scene_allows_20_to_25_character_card_without_split(self):
        from app.services.pipeline import _split_text_into_phrases

        text = "그런데 그녀는 그의 연인이 아니었습니다."
        phrases = _split_text_into_phrases(text, max_len=25)

        self.assertEqual(phrases, [text])

    def test_normal_scene_uses_15_to_18_character_policy(self):
        from app.services.pipeline import _split_text_into_phrases

        text = "황금과 보석을 모두 나누어주기로 결심했어요"
        phrases = _split_text_into_phrases(text, max_len=18)

        for phrase in phrases:
            self.assertLessEqual(len(phrase.replace("**", "")), 18)
        self.assertEqual(phrases, ["황금과 보석을", "모두 나누어주기로", "결심했어요"])

    def test_card_split_preserves_p1_terminal_predicate_and_semantic_unit_policy(self):
        from app.services.pipeline import _split_text_into_phrases

        text = "황금과 보석을 모두 나누어주기로 결심했어요"
        phrases = _split_text_into_phrases(text, max_len=18)

        self.assertEqual(phrases, ["황금과 보석을", "모두 나누어주기로", "결심했어요"])
        self.assertNotEqual(phrases, ["황금과 보석을 모두", "나누어주기로 결심했어요"])

    def test_card_split_does_not_create_standalone_connector_card(self):
        from app.services.pipeline import _split_text_into_phrases

        text = "왕자의 눈물은 그런데 그는 금과 보석을 왜 주었을까요?"
        phrases = _split_text_into_phrases(text, max_len=18)

        self.assertTrue(phrases)
        for phrase in phrases:
            self.assertNotEqual(phrase.replace("**", "").strip(), "그런데")

    def test_card_split_does_not_separate_korean_object_from_particle(self):
        from app.services.pipeline import _split_text_into_phrases

        text = "왕자는 황금과 보석을 모두 나누어주기로 결심했어요"
        phrases = _split_text_into_phrases(text, max_len=18)

        joined_with_boundaries = "|".join(phrases)
        self.assertNotIn("보석|을", joined_with_boundaries)
        self.assertNotIn("황금과 보석|을", joined_with_boundaries)
        self.assertIn("황금과 보석을", phrases)

    def test_card_split_does_not_separate_korean_subject_from_particle(self):
        from app.services.pipeline import _split_text_into_phrases

        text = "작은 제비는 왕자의 부탁을 끝까지 들어주었습니다"
        phrases = _split_text_into_phrases(text, max_len=18)

        joined_with_boundaries = "|".join(phrases)
        self.assertNotIn("제비|는", joined_with_boundaries)
        self.assertNotIn("부탁|을", joined_with_boundaries)
        self.assertTrue(any("제비는" in phrase for phrase in phrases))
        self.assertTrue(any("부탁을" in phrase for phrase in phrases))

    def test_wrap_subtitle_text_no_longer_generates_ass_newline(self):
        from app.utils.ffmpeg_helpers import wrap_subtitle_text

        wrapped = wrap_subtitle_text("그런데 도시를 내려다봤죠", max_chars=10)

        self.assertEqual(wrapped, "그런데 도시를 내려다봤죠")
        self.assertNotIn("\\N", wrapped)
```

- [ ] **Step 2: Run the new tests to verify RED**

Run:

```bash
cd /d/bibe/short/backend
./.venv/Scripts/python.exe -m unittest \
  tests.test_subtitle_splitting.TestSubtitleSplitting.test_scene_subtitle_card_limit_uses_hook_and_normal_policy \
  tests.test_subtitle_splitting.TestSubtitleSplitting.test_normal_scene_splits_long_sentence_into_semantic_cards \
  tests.test_subtitle_splitting.TestSubtitleSplitting.test_card_split_does_not_separate_korean_object_from_particle \
  tests.test_subtitle_splitting.TestSubtitleSplitting.test_card_split_does_not_separate_korean_subject_from_particle
```

Expected:

```text
FAILED or ERROR
```

Expected reasons include:

```text
ImportError: cannot import name '_get_subtitle_card_max_len'
AssertionError: Lists differ
```

---

## Task 3: Implement Markdown Cleaning and Single-Line Safety Guard

**Files:**
- Modify: `backend/app/utils/subtitle_text.py`
- Modify: `backend/app/utils/ffmpeg_helpers.py`
- Test: `backend/tests/test_subtitle_contract.py`

- [ ] **Step 1: Add shared Markdown marker cleaning**

In `backend/app/utils/subtitle_text.py`, replace `visible_text()` with:

```python
def visible_text(text: str) -> str:
    """Return subtitle text with Markdown styling markers removed."""
    return (
        text.replace("**", "")
        .replace("__", "")
        .replace("*", "")
        .replace("_", "")
        .strip()
    )
```

- [ ] **Step 2: Update `wrap_subtitle_text()` as final safety guard**

In `backend/app/utils/ffmpeg_helpers.py`, replace `wrap_subtitle_text()` with:

```python
def wrap_subtitle_text(text: str, max_chars: int = 16) -> str:
    """
    Final subtitle safety guard.
    Normal card splitting must happen upstream, but this function protects ASS output from
    Markdown markers, explicit newlines, ASS newlines, and repeated whitespace.
    It never creates \N and always returns one display line.
    """
    t = text.replace("\r\n", " ").replace("\r", " ")
    t = t.replace("\n", " ").replace("\\N", " ").replace("\\n", " ")
    t = t.replace("**", "").replace("__", "").replace("*", "").replace("_", "")
    return " ".join(t.split()).strip()
```

- [ ] **Step 3: Run targeted tests to verify GREEN for safety guard**

Run:

```bash
cd /d/bibe/short/backend
./.venv/Scripts/python.exe -m unittest \
  tests.test_subtitle_contract.TestSubtitleContract.test_wrap_subtitle_text_removes_all_markdown_markers \
  tests.test_subtitle_contract.TestSubtitleContract.test_wrap_subtitle_text_never_outputs_ass_newline \
  tests.test_subtitle_contract.TestSubtitleContract.test_wrap_subtitle_text_remains_last_safety_guard_for_bad_input
```

Expected:

```text
OK
```

---

## Task 4: Remove Dynamic Font Shrink from Render Plan

**Files:**
- Modify: `backend/app/utils/ffmpeg_helpers.py:288-321`
- Test: `backend/tests/test_subtitle_contract.py`

- [ ] **Step 1: Replace `build_subtitle_render_plan()` with fixed single-line render plan**

In `backend/app/utils/ffmpeg_helpers.py`, replace `build_subtitle_render_plan()` with:

```python
def build_subtitle_render_plan(text: str, safe_width: int) -> dict:
    """Return the shared one-line subtitle render plan used by preview and ASS rendering."""
    wrapped = wrap_subtitle_text(text)
    font_size = SUBTITLE_SINGLE_LINE_FONT_SIZE
    lines = [wrapped] if wrapped else []
    return {
        "wrapped": wrapped,
        "lines": lines,
        "line_count": len(lines),
        "font_size": font_size,
        "ass_text": f"{{\\fs{font_size}}}{wrapped}",
    }
```

- [ ] **Step 2: Run render plan tests**

Run:

```bash
cd /d/bibe/short/backend
./.venv/Scripts/python.exe -m unittest \
  tests.test_subtitle_contract.TestSubtitleContract.test_build_subtitle_render_plan_is_always_single_line \
  tests.test_subtitle_contract.TestSubtitleContract.test_render_plan_does_not_shrink_font_to_fit_long_text
```

Expected:

```text
OK
```

- [ ] **Step 3: Run final Dialogue Markdown test**

Run:

```bash
cd /d/bibe/short/backend
./.venv/Scripts/python.exe -m unittest tests.test_subtitle_contract.TestSubtitleContract.test_write_ass_file_final_dialogue_never_exposes_markdown_markers
```

Expected:

```text
OK
```

---

## Task 5: Implement Scene Card Limit Helper and Semantic Card Split

**Files:**
- Modify: `backend/app/services/pipeline.py`
- Modify: `backend/app/utils/subtitle_text.py` only if a reusable phrase split helper is needed
- Test: `backend/tests/test_subtitle_splitting.py`

- [ ] **Step 1: Add `_get_subtitle_card_max_len()`**

In `backend/app/services/pipeline.py`, add after `_visible_len()`:

```python
def _get_subtitle_card_max_len(scene_number: int, is_cjk: bool) -> int:
    """Return subtitle card length policy: Hook 20-25 chars, normal 15-18 chars."""
    if not is_cjk:
        return 24
    return 25 if scene_number == 1 else 18
```

- [ ] **Step 2: Use helper in both pipeline locations**

Replace both duplicated blocks like:

```python
is_hook_scene = (scene.scene_number == 1)
is_cjk_flag = _is_cjk(text)
if is_cjk_flag:
    max_len = 25 if is_hook_scene else 18
else:
    max_len = 24
```

with:

```python
is_cjk_flag = _is_cjk(text)
max_len = _get_subtitle_card_max_len(scene_number=scene.scene_number, is_cjk=is_cjk_flag)
```

There are two locations to update:
- Around `backend/app/services/pipeline.py:650-657`
- Around `backend/app/services/pipeline.py:920-928`

- [ ] **Step 3: Replace `split_long_phrase()` with semantic policy based splitter**

In `backend/app/services/pipeline.py`, replace `split_long_phrase()` with:

```python
def split_long_phrase(phrase: str, max_len: int = 18) -> list[str]:
    """
    Recursively split a phrase into semantic subtitle cards.
    Uses shared P1 Korean semantic boundary scoring and keeps particles attached to words.
    """
    from app.utils.subtitle_text import find_best_semantic_wrap_split, visible_len

    phrase = " ".join(phrase.replace("\n", " ").replace("\\N", " ").split()).strip()
    if not phrase:
        return []
    if visible_len(phrase) <= max_len:
        return [phrase]

    if _is_cjk(phrase) and " " in phrase:
        words = phrase.split()
        split_idx = find_best_semantic_wrap_split(words, max_len)
        if split_idx is not None:
            left = " ".join(words[:split_idx]).strip()
            right = " ".join(words[split_idx:]).strip()
            result: list[str] = []
            result.extend(split_long_phrase(left, max_len=max_len))
            result.extend(split_long_phrase(right, max_len=max_len))
            return result

    words = phrase.split()
    if len(words) > 1:
        cards: list[str] = []
        current: list[str] = []
        for word in words:
            candidate_words = current + [word]
            candidate = " ".join(candidate_words)
            if current and visible_len(candidate) > max_len:
                cards.append(" ".join(current))
                current = [word]
            else:
                current = candidate_words
        if current:
            cards.append(" ".join(current))
        return cards

    return [phrase]
```

- [ ] **Step 4: Run card split tests**

Run:

```bash
cd /d/bibe/short/backend
./.venv/Scripts/python.exe -m unittest \
  tests.test_subtitle_splitting.TestSubtitleSplitting.test_scene_subtitle_card_limit_uses_hook_and_normal_policy \
  tests.test_subtitle_splitting.TestSubtitleSplitting.test_normal_scene_splits_long_sentence_into_semantic_cards \
  tests.test_subtitle_splitting.TestSubtitleSplitting.test_hook_scene_allows_20_to_25_character_card_without_split \
  tests.test_subtitle_splitting.TestSubtitleSplitting.test_normal_scene_uses_15_to_18_character_policy \
  tests.test_subtitle_splitting.TestSubtitleSplitting.test_card_split_preserves_p1_terminal_predicate_and_semantic_unit_policy \
  tests.test_subtitle_splitting.TestSubtitleSplitting.test_card_split_does_not_create_standalone_connector_card \
  tests.test_subtitle_splitting.TestSubtitleSplitting.test_card_split_does_not_separate_korean_object_from_particle \
  tests.test_subtitle_splitting.TestSubtitleSplitting.test_card_split_does_not_separate_korean_subject_from_particle
```

Expected:

```text
OK
```

If `test_normal_scene_splits_long_sentence_into_semantic_cards` returns one card for `페어 도시로 날아갔습니다`, add a Korean terminal predicate preference in `subtitle_text.score_korean_wrap_split()` by rewarding a split where the right side is a terminal predicate phrase and the left side ends with a particle. Keep the change in `subtitle_text.py`, not duplicated in `pipeline.py`.

---

## Task 6: Update Existing Splitting Tests from Two-Line Wrap to Card Split

**Files:**
- Modify: `backend/tests/test_subtitle_splitting.py`
- Production unchanged unless failures expose missed behavior

- [ ] **Step 1: Replace old `wrap_subtitle_text()` multiline assertions**

In `backend/tests/test_subtitle_splitting.py`, update tests that expect `\\N` from `wrap_subtitle_text()` so they now expect a single cleaned line.

Change examples:

```python
self.assertEqual(wrapped, "그런데 도시를\\N내려다봤죠")
```

to:

```python
self.assertEqual(wrapped, "그런데 도시를 내려다봤죠")
self.assertNotIn("\\N", wrapped)
```

For styled input like:

```python
text3 = "그런데 **도시를** 내려다봤죠"
wrapped3 = wrap_subtitle_text(text3, max_chars=10)
self.assertEqual(wrapped3, "그런데 **도시를**\\N내려다봤죠")
```

change to:

```python
text3 = "그런데 **도시를** 내려다봤죠"
wrapped3 = wrap_subtitle_text(text3, max_chars=10)
self.assertEqual(wrapped3, "그런데 도시를 내려다봤죠")
self.assertNotIn("**", wrapped3)
self.assertNotIn("\\N", wrapped3)
```

- [ ] **Step 2: Replace old `max_len=8/9/10` expectations with policy expectations**

Change tests for decision phrase splitting to use `max_len=18`:

```python
phrases = _split_text_into_phrases("황금과 보석을 모두 나누어주기로 결심했어요", max_len=18)
self.assertEqual(phrases, ["황금과 보석을", "모두 나누어주기로", "결심했어요"])
```

Remove the old expectation that every phrase must be `<= 10` characters.

- [ ] **Step 3: Run full splitting test file**

Run:

```bash
cd /d/bibe/short/backend
./.venv/Scripts/python.exe -m unittest tests.test_subtitle_splitting
```

Expected:

```text
OK
```

---

## Task 7: Update Preview Contract to Single-Line Render Plan

**Files:**
- Modify: `backend/app/services/subtitle_preview.py`
- Modify: `backend/tests/test_subtitle_preview.py`
- Test: `backend/tests/test_subtitle_preview.py`, `backend/tests/test_subtitle_contract.py`

- [ ] **Step 1: Simplify preview line extraction**

In `backend/app/services/subtitle_preview.py`, replace `_split_ass_lines()` with:

```python
def _split_ass_lines(wrapped_text: str) -> list[str]:
    return [wrapped_text] if wrapped_text else []
```

- [ ] **Step 2: Ensure overflow warning means upstream split**

In `build_subtitle_preview()`, ensure overflow stays:

```python
overflow = estimated_width_px > safe_width_px or len(lines) > 1
warning = "UPSTREAM_SPLIT_RECOMMENDED" if overflow else None
```

`len(lines) > 1` should never be true in normal output, but it documents the contract.

- [ ] **Step 3: Update existing preview tests**

In `backend/tests/test_subtitle_preview.py`, replace all expectations for `\\N`, `line_count == 2`, or double-line `fs92` policy with:

```python
self.assertEqual(preview["line_count"], 1)
self.assertEqual(preview["lines"], [preview["wrapped"]])
self.assertNotIn("\\N", preview["wrapped"])
self.assertNotIn("\\N", preview["ass_text"])
```

For tests that used to assert:

```python
self.assertIn("{\\fs92}그런데 도시를\\N내려다봤죠", preview["ass_text"])
```

replace with:

```python
self.assertIn("{\\fs114}그런데 도시를 내려다봤죠", preview["ass_text"])
```

- [ ] **Step 4: Run preview and contract parity tests**

Run:

```bash
cd /d/bibe/short/backend
./.venv/Scripts/python.exe -m unittest tests.test_subtitle_preview tests.test_subtitle_contract
```

Expected:

```text
OK
```

---

## Task 8: Update Render Smoke Tests and Add Actual FFmpeg Single-Line Card Smoke

**Files:**
- Modify: `backend/tests/test_subtitle_render_smoke.py`
- Test: `backend/tests/test_subtitle_render_smoke.py`

- [ ] **Step 1: Update fixture preview assertions**

In `test_masterpiece_fixture_preview_regression_contract`, replace:

```python
self.assertLessEqual(preview["line_count"], 2, sample)
self.assertEqual(preview["wrapped"].count("\\N"), max(0, preview["line_count"] - 1), sample)
self.assertIn(preview["font_size"], (92, 114), sample)
```

with:

```python
self.assertEqual(preview["line_count"], 1, sample)
self.assertEqual(preview["wrapped"].count("\\N"), 0, sample)
self.assertNotIn("\\N", preview["ass_text"], sample)
self.assertEqual(preview["font_size"], 114, sample)
```

- [ ] **Step 2: Update fixture ASS parity assertions**

In `test_1080x1920_ass_generation_matches_preview_contract_for_fixture`, replace:

```python
self.assertLessEqual(preview["line_count"], 2, sample)
```

with:

```python
self.assertEqual(preview["line_count"], 1, sample)
self.assertNotIn("\\N", preview["ass_text"], sample)
```

- [ ] **Step 3: Add FFmpeg single-line card smoke test**

Append this method to `TestSubtitleRenderSmoke`:

```python
    def test_single_line_cards_render_smoke_without_multiline_ass_dialogue(self):
        try:
            ffmpeg = get_ffmpeg_path()
        except Exception as exc:
            self.skipTest(f"FFmpeg unavailable: {exc}")

        subtitles = [
            SubtitleSpec(text="페어 도시로", start_time=0.0, end_time=1.0),
            SubtitleSpec(text="날아갔습니다", start_time=1.0, end_time=2.0),
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            ass_path = tmp / "single_line_cards.ass"
            png_path = tmp / "single_line_cards.png"

            write_ass_file(
                subtitles=subtitles,
                visual_tone="neutral",
                output_path=ass_path,
                width=1080,
                height=1920,
                subtitle_y_ratio=0.75,
            )

            ass_text = ass_path.read_text(encoding="utf-8")
            dialogue_lines = [line for line in ass_text.splitlines() if line.startswith("Dialogue:")]
            self.assertEqual(len(dialogue_lines), 2)
            for dialogue in dialogue_lines:
                self.assertNotIn("\\N", dialogue)

            ass_filter_path = str(ass_path.resolve()).replace("\\", "/")
            if ":" in ass_filter_path:
                drive, rest = ass_filter_path.split(":", 1)
                ass_filter_path = f"{drive}\\:{rest}"

            render = subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-f", "lavfi",
                    "-i", "color=c=black:s=1080x1920:d=2",
                    "-vf", f"subtitles='{ass_filter_path}'",
                    "-frames:v", "1",
                    str(png_path),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

        self.assertEqual(render.returncode, 0, render.stderr.decode("utf-8", errors="replace")[-500:])
        self.assertTrue(png_path.exists())
        self.assertGreater(png_path.stat().st_size, 0)
```

- [ ] **Step 4: Run render smoke tests**

Run:

```bash
cd /d/bibe/short/backend
./.venv/Scripts/python.exe -m unittest tests.test_subtitle_render_smoke
```

Expected:

```text
OK
```

FFmpeg-dependent tests may skip if FFmpeg is unavailable.

---

## Task 9: Add Character Consistency Validation Follow-Up TODO

**Files:**
- Modify: `docs/superpowers/plans/2026-06-23-p2-subtitle-single-line-card-split.md`
- Optional Modify: existing P2 spec/design document if one is created later

- [ ] **Step 1: Add follow-up section to this plan**

Ensure this plan contains:

```markdown
## Follow-Up TODO Outside This P2 Scope

- Character Bible implementation remains excluded from this P2 subtitle stabilization pass.
- Add Character Consistency Validation after subtitle card stability is verified.
```

- [ ] **Step 2: Do not modify Character Bible production logic**

No command needed. Verify with changed-file review that no Character Bible implementation files were modified for this P2 task.

---

## Task 10: Final Verification

**Files:**
- No new production changes unless a test exposes a missed behavior

- [ ] **Step 1: Run contract tests**

```bash
cd /d/bibe/short/backend
./.venv/Scripts/python.exe -m unittest tests.test_subtitle_contract
```

Expected:

```text
OK
```

- [ ] **Step 2: Run splitting tests**

```bash
cd /d/bibe/short/backend
./.venv/Scripts/python.exe -m unittest tests.test_subtitle_splitting
```

Expected:

```text
OK
```

- [ ] **Step 3: Run preview tests**

```bash
cd /d/bibe/short/backend
./.venv/Scripts/python.exe -m unittest tests.test_subtitle_preview
```

Expected:

```text
OK
```

- [ ] **Step 4: Run render smoke tests**

```bash
cd /d/bibe/short/backend
./.venv/Scripts/python.exe -m unittest tests.test_subtitle_render_smoke
```

Expected:

```text
OK
```

- [ ] **Step 5: Run all backend tests if runtime allows**

```bash
cd /d/bibe/short/backend
./.venv/Scripts/python.exe -m unittest discover tests
```

Expected:

```text
OK
```

If unrelated tests fail, report the exact failures and do not claim full-suite success.

---

## Follow-Up TODO Outside This P2 Scope

- Character Bible implementation remains excluded from this P2 subtitle stabilization pass.
- Add Character Consistency Validation after subtitle card stability is verified.

---

## Self-Review

### Spec Coverage

- Markdown markers removed before ASS and absent from final Dialogue: Tasks 1, 3, 4, 10.
- Single background box per card: Tasks 1, 8 verify one Dialogue per card, no multiline `\\N`, and real FFmpeg render success.
- Two-line policy removed: Tasks 1, 4, 6, 7, 8.
- Long text handled by semantic Card Split, not line wrapping: Tasks 2, 5, 6.
- `wrap_subtitle_text()` retained as final guard: Tasks 1, 3.
- No font shrink solution: Tasks 1, 4.
- Hook 20-25 / normal 15-18 policy: Tasks 2, 5, 6.
- `subtitle_text.py` P1 semantic policy retained: Tasks 2, 5.
- Korean particle/object regression: Task 2 and Task 5.
- Character Bible excluded with follow-up TODO: Task 9.
- RED → implementation → GREEN order: every production task follows tests first.

### Placeholder Scan

No placeholders such as TBD, TODO-as-implementation, or unspecified tests remain. The only TODO is an explicit out-of-scope follow-up requested by the user.

### Type Consistency

Function names are consistent across tasks:

- `wrap_subtitle_text`
- `build_subtitle_render_plan`
- `write_ass_file`
- `split_long_phrase`
- `_split_text_into_phrases`
- `_get_subtitle_card_max_len`
- `build_subtitle_preview`
