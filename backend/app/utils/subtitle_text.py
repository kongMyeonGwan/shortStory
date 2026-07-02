"""Shared subtitle text helpers for semantic Korean wrapping."""
from __future__ import annotations

CONNECTOR_OR_ADVERB_ONLY = {
    "그런데", "하지만", "그리고", "그러나", "그래서", "그래도", "그러면", "그렇지만",
    "또", "또한", "즉", "결국", "마침내", "다만", "아직", "이미", "그때", "이때",
}

PREFERRED_BOUNDARY_ENDINGS = (
    "은", "는", "이", "가", "을", "를", "에", "의", "과", "와", "도", "로", "으로",
)

DEPENDENT_ENDINGS = (
    "기로", "도록", "려고", "하려고", "위해", "위해서", "하며", "하고", "면서", "기에",
)

TERMINAL_ENDINGS = (
    "습니다", "했어요", "했죠", "했지요", "해요", "됐어요", "되었어요", "였어요", "이었어요",
    "입니다", "였죠", "이었죠", "주었어요", "줬어요", "갔어요", "봤죠", "다", "요", "죠",
)


def visible_text(text: str) -> str:
    """Return subtitle text with Markdown styling markers removed."""
    return (
        text.replace("**", "")
        .replace("__", "")
        .replace("*", "")
        .replace("_", "")
        .strip()
    )


def visible_len(text: str) -> int:
    return len(visible_text(text))


def clean_word(word: str) -> str:
    return visible_text(word).rstrip(".,!?~\"'”")


def is_terminal_korean_word(word: str) -> bool:
    clean = clean_word(word)
    return bool(clean) and any(clean.endswith(ending) for ending in TERMINAL_ENDINGS)


def is_dependent_korean_word(word: str) -> bool:
    clean = clean_word(word)
    return bool(clean) and any(clean.endswith(ending) for ending in DEPENDENT_ENDINGS)


def is_preferred_korean_boundary_word(word: str) -> bool:
    clean = clean_word(word)
    return bool(clean) and any(clean.endswith(ending) for ending in PREFERRED_BOUNDARY_ENDINGS)


def is_connector_or_adverb_only(text: str) -> bool:
    clean = visible_text(text).strip()
    return clean in CONNECTOR_OR_ADVERB_ONLY


def _joined_len(words: list[str]) -> int:
    return visible_len(" ".join(words))


def score_korean_wrap_split(words: list[str], split_idx: int, max_chars: int) -> float:
    left_words = words[:split_idx]
    right_words = words[split_idx:]
    left = " ".join(left_words)
    right = " ".join(right_words)
    left_len = _joined_len(left_words)
    right_len = _joined_len(right_words)

    score = abs(left_len - right_len)

    if is_connector_or_adverb_only(left):
        score += 1000
    if is_connector_or_adverb_only(right):
        score += 1000

    last_left = left_words[-1]
    first_right = right_words[0]

    if is_preferred_korean_boundary_word(last_left):
        score -= 35
    if is_dependent_korean_word(last_left):
        score -= 35
    if is_terminal_korean_word(first_right) and len(right_words) == 1:
        score -= 25

    if left_len <= max_chars and right_len <= max_chars + 2:
        score -= 20
    if left_len > max_chars:
        score += (left_len - max_chars) * 20
    if right_len > max_chars + 2:
        score += (right_len - max_chars - 2) * 20

    if len(left_words) == 1 and not is_connector_or_adverb_only(left):
        score += 10
    if len(right_words) == 1 and not is_terminal_korean_word(first_right):
        score += 30

    return score


def find_best_semantic_wrap_split(words: list[str], max_chars: int) -> int | None:
    if len(words) < 2:
        return None

    best_idx = None
    best_score = float("inf")
    for idx in range(1, len(words)):
        score = score_korean_wrap_split(words, idx, max_chars)
        if score < best_score:
            best_score = score
            best_idx = idx
    return best_idx


def find_terminal_predicate_card_split(words: list[str], max_chars: int) -> int | None:
    """Find a natural card split before a terminal predicate phrase when one exists."""
    if len(words) < 2:
        return None

    last_word = words[-1]
    left_words = words[:-1]
    left = " ".join(left_words)
    right = last_word
    if (
        is_terminal_korean_word(last_word)
        and left_words
        and is_preferred_korean_boundary_word(left_words[-1])
        and visible_len(left) <= max_chars
        and visible_len(right) <= max_chars
        and not is_connector_or_adverb_only(left)
    ):
        return len(words) - 1
    return None


def find_dependent_unit_card_split(words: list[str], max_chars: int) -> int | None:
    """Find a split before a dependent semantic unit while keeping particles attached."""
    if len(words) < 3:
        return None

    for idx in range(1, len(words)):
        left_words = words[:idx]
        right_words = words[idx:]
        left = " ".join(left_words)
        right = " ".join(right_words)
        if (
            is_preferred_korean_boundary_word(left_words[-1])
            and any(is_dependent_korean_word(word) for word in right_words)
            and visible_len(left) <= max_chars
            and visible_len(right) <= max_chars
            and not is_connector_or_adverb_only(left)
            and not is_connector_or_adverb_only(right)
        ):
            return idx
    return None


def find_leading_topic_card_split(words: list[str], max_chars: int) -> int | None:
    """Find a split after a leading topic/subject phrase for long Korean cards."""
    if len(words) < 4:
        return None

    for idx in range(1, min(3, len(words) - 1) + 1):
        left_words = words[:idx]
        if idx == 1 and len(words) <= 5:
            continue
        right_words = words[idx:]
        left = " ".join(left_words)
        right = " ".join(right_words)
        if (
            clean_word(left_words[-1]).endswith(("은", "는", "이", "가"))
            and not any(clean_word(word).endswith(("은", "는", "이", "가")) for word in right_words)
            and visible_len(left) <= max_chars
            and visible_len(right) > max_chars
            and not is_connector_or_adverb_only(left)
        ):
            return idx
    return None
