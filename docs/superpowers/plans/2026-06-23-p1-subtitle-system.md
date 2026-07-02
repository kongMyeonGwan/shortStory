# P1 Subtitle System Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remove avoidable hard failures from Korean readability validation and make Korean subtitle splitting preserve semantic/SOV order.

**Architecture:** P1 changes stay focused on script validation and subtitle phrase generation. Subjective/quality validators become warning-only, while structural errors remain hard failures. Subtitle splitting gains Korean semantic scoring so long phrases split at natural boundaries without moving predicates before their complements.

**Tech Stack:** Python, unittest/pytest, FastAPI backend service modules, ElevenLabs alignment data, FFmpeg subtitle helpers.

---

## File Structure

- Modify: `backend/app/services/script_generator.py`
  - Convert `validate_korean_readability_and_naturalness()` critical score handling to warning-only.
  - Keep structural validation in `generate_script()` intact.
  - Improve `_repair_narration_to_cards()` scoring so Korean SOV order is preferred when repairing cards.

- Modify: `backend/app/services/pipeline.py`
  - Improve `split_long_phrase()` and `_split_text_into_phrases()` for Korean semantic splitting.
  - Add small private helper functions in the same file to avoid broad refactors.

- Modify: `backend/tests/test_subtitle_splitting.py`
  - Add regression tests for Korean SOV phrase order and no predicate-before-complement split.

- Create: `backend/tests/test_readability_validator.py`
  - Add async test ensuring Korean readability score below 50 logs but does not raise.

---

### Task 1: Add P1 regression tests

**Files:**
- Modify: `backend/tests/test_subtitle_splitting.py`
- Create: `backend/tests/test_readability_validator.py`

- [ ] **Step 1: Add subtitle splitter regression tests**

Append these tests before the `if __name__ == "__main__"` block in `backend/tests/test_subtitle_splitting.py`:

```python
    def test_korean_split_preserves_sov_order_for_decision_phrase(self):
        text = "황금과 보석을 모두 나누어주기로 결심했어요"
        phrases = _split_text_into_phrases(text, max_len=9)
        self.assertEqual(phrases, ["황금과 보석을", "모두 나누어주기로", "결심했어요"])

    def test_repair_narration_preserves_korean_sov_order(self):
        from app.services.script_generator import _repair_narration_to_cards

        narration = "황금과 보석을 모두 나누어주기로 결심했어요"
        repaired = _repair_narration_to_cards(
            narration,
            min_cards=3,
            max_cards=3,
            language="ko",
            max_card_len=12,
        )
        self.assertEqual(
            repaired.split("\n\n"),
            ["황금과 보석을", "모두 나누어주기로", "결심했어요"],
        )
```

- [ ] **Step 2: Add Korean readability soft-warning test**

Create `backend/tests/test_readability_validator.py` with:

```python
import unittest
from unittest.mock import AsyncMock, Mock, patch

from app.services.script_generator import validate_korean_readability_and_naturalness


class TestKoreanReadabilityValidator(unittest.IsolatedAsyncioTestCase):
    async def test_low_readability_score_does_not_raise(self):
        response = Mock()
        response.choices = [Mock(message=Mock(content='{"naturalness_score": 20, "reason": "broken"}'))]

        with patch("app.services.script_generator.client.chat.completions.create", new=AsyncMock(return_value=response)):
            await validate_korean_readability_and_naturalness(
                scenes=[{"scene_number": 1, "narration": "황금과 보석을\n\n결심했어요\n\n모두 나누어주기로"}],
                topic="행복한 왕자",
                bypass_validation=False,
            )


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 3: Run tests to verify RED**

Run from repo root:

```bash
cd backend && python -m pytest tests/test_subtitle_splitting.py::TestSubtitleSplitting::test_korean_split_preserves_sov_order_for_decision_phrase tests/test_subtitle_splitting.py::TestSubtitleSplitting::test_repair_narration_preserves_korean_sov_order tests/test_readability_validator.py::TestKoreanReadabilityValidator::test_low_readability_score_does_not_raise -q
```

Expected: at least one test fails because current splitter/repair/readability behavior does not meet P1 requirements.

---

### Task 2: Make Korean readability warning-only

**Files:**
- Modify: `backend/app/services/script_generator.py:257-270`
- Test: `backend/tests/test_readability_validator.py`

- [ ] **Step 1: Update critical score handling**

In `validate_korean_readability_and_naturalness()`, replace the score handling block with:

```python
        if score >= 90:
            logger.info(f"Korean readability normal (Score: {score})")
        elif score >= 70:
            logger.warning(f"Korean readability warning (Score: {score}): {reason}")
        elif score >= 50:
            logger.warning(f"Korean readability caution (Score: {score}): {reason}")
        else:
            logger.error(
                f"Critical subtitle readability warning (Score: {score}): {reason}. "
                "Continuing because Korean readability validation is advisory only."
            )
```

Keep JSON parsing exceptions non-fatal as currently implemented.

- [ ] **Step 2: Run readability test**

```bash
cd backend && python -m pytest tests/test_readability_validator.py -q
```

Expected: PASS.

---

### Task 3: Add Korean semantic splitter helpers

**Files:**
- Modify: `backend/app/services/pipeline.py:62-132`
- Test: `backend/tests/test_subtitle_splitting.py`

- [ ] **Step 1: Add helper functions above `split_long_phrase()`**

Add:

```python
def _visible_text(text: str) -> str:
    return text.replace("**", "").strip()


def _visible_len(text: str) -> int:
    return len(_visible_text(text))


def _is_terminal_korean_word(word: str) -> bool:
    clean = _visible_text(word).rstrip(".,!?~\"'”")
    if not clean:
        return False
    terminal_endings = (
        "습니다", "했어요", "했죠", "했지요", "해요", "해죠", "됐어요", "되었어요",
        "였어요", "이었어요", "입니다", "였죠", "이었죠", "다", "요", "죠",
    )
    return any(clean.endswith(ending) for ending in terminal_endings)


def _is_dependent_korean_word(word: str) -> bool:
    clean = _visible_text(word).rstrip(".,!?~\"'”")
    dependent_endings = (
        "기로", "도록", "려고", "하려고", "위해", "위해서", "하며", "하고", "면서", "기에",
    )
    return any(clean.endswith(ending) for ending in dependent_endings)
```

- [ ] **Step 2: Replace `split_long_phrase()` split-point scoring**

Keep markdown reconstruction logic, but change split selection so Korean text uses word boundaries and avoids terminal predicate before dependent complements. The minimal target behavior:

```python
    word_boundaries = []
    visible_pos = 0
    for raw_word in phrase.split(" "):
        visible_pos += len(raw_word.replace("**", ""))
        word_boundaries.append(visible_pos)
        visible_pos += 1

    if _is_cjk(phrase) and " " in phrase:
        words = phrase.split()
        best_word_idx = None
        best_score = float("inf")
        for i in range(1, len(words)):
            left = " ".join(words[:i])
            right = " ".join(words[i:])
            if not left or not right:
                continue
            score = abs(_visible_len(left) - _visible_len(right))
            last_left = words[i - 1]
            first_right = words[i]
            if _is_terminal_korean_word(last_left) and any(_is_dependent_korean_word(w) for w in words[i:]):
                score += 1000
            if _is_dependent_korean_word(last_left):
                score -= 30
            if _visible_len(left) <= max_len and _visible_len(right) <= max_len:
                score -= 20
            if score < best_score:
                best_score = score
                best_word_idx = i
        if best_word_idx is not None:
            return [" ".join(words[:best_word_idx]), " ".join(words[best_word_idx:])]
```

Then allow existing recursive path to continue for non-CJK/no-space cases.

- [ ] **Step 3: Run splitter test for phrase behavior**

```bash
cd backend && python -m pytest tests/test_subtitle_splitting.py::TestSubtitleSplitting::test_korean_split_preserves_sov_order_for_decision_phrase -q
```

Expected: PASS.

---

### Task 4: Improve repair DP scoring for SOV order

**Files:**
- Modify: `backend/app/services/script_generator.py:1234-1325`
- Test: `backend/tests/test_subtitle_splitting.py`

- [ ] **Step 1: Add local helper checks in `_repair_narration_to_cards()` Korean branch**

Inside the `if language == "ko":` block, before `memo = {}`, add:

```python
        def is_terminal_word(word: str) -> bool:
            clean = word.replace("**", "").rstrip(".,!?~\"'”")
            return clean.endswith((
                "습니다", "했어요", "했죠", "했지요", "해요", "됐어요", "되었어요",
                "였어요", "이었어요", "입니다", "였죠", "이었죠", "다", "요", "죠",
            ))

        def is_dependent_word(word: str) -> bool:
            clean = word.replace("**", "").rstrip(".,!?~\"'”")
            return clean.endswith(("기로", "도록", "려고", "하려고", "위해", "위해서", "하며", "하고", "면서", "기에"))
```

- [ ] **Step 2: Penalize early terminal cards when dependent phrases remain**

Inside the DP loop after `card_cost` is initialized and before future cost is computed, add:

```python
                    remaining_tokens = tokens[next_idx:]
                    if card_tokens and remaining_tokens:
                        if is_terminal_word(card_tokens[-1]) and any(is_dependent_word(t) for t in remaining_tokens):
                            card_cost += 5000
                        if is_dependent_word(card_tokens[-1]):
                            card_cost -= 100
```

This makes `황금과 보석을 / 모두 나누어주기로 / 결심했어요` cheaper than predicate-before-complement order.

- [ ] **Step 3: Run repair test**

```bash
cd backend && python -m pytest tests/test_subtitle_splitting.py::TestSubtitleSplitting::test_repair_narration_preserves_korean_sov_order -q
```

Expected: PASS.

---

### Task 5: Run P1 focused suite

**Files:**
- Test: `backend/tests/test_subtitle_splitting.py`
- Test: `backend/tests/test_readability_validator.py`

- [ ] **Step 1: Run focused tests**

```bash
cd backend && python -m pytest tests/test_subtitle_splitting.py tests/test_readability_validator.py -q
```

Expected: PASS.

- [ ] **Step 2: Run existing hook validation tests to catch accidental validator regressions**

```bash
cd backend && python -m pytest tests/test_hook_validation.py -q
```

Expected: Existing tests may reflect old hard-fail expectations. If they fail only because P1 intentionally softens validators, update test names/assertions to assert no exception for quality warnings while preserving hard failures for structural errors that still exist.

---

## Self-Review

- Spec coverage: P1 covers Validator hard fail reduction for readability and subtitle semantic splitting. P2 ratio layout, safe width, preview, and font decision are intentionally deferred until after P1.
- Placeholder scan: No placeholders or TBDs remain.
- Type consistency: Helper functions are private Python functions in existing modules; tests use existing unittest patterns.
