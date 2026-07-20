"""Shared emotion-string normalization.

Single source of truth for turning a blueprint emotion string (which may be
decorated, e.g. 'Visual lingering after X: sadness' or 'sadness (distinct scene 2)')
into a general emotion token, or 'unknown' when nothing recognizable is present.

Both the scene-importance engine (F2) and the emotion-curve engine (F3) call this
so the two never drift. It is intentionally story-agnostic: no title, character,
event, or narration keywords are parsed — only the emotion vocabulary supplied by
the caller is matched.
"""
from __future__ import annotations

import re
from typing import Any, Iterable

UNKNOWN = "unknown"


def normalize_emotion(raw: Any, vocabulary: Iterable[str]) -> str:
    """Normalize ``raw`` to a token in ``vocabulary`` or ``'unknown'``.

    The rules are identical regardless of which vocabulary is passed:

    1. Lowercase and strip.
    2. Prefer the segment after the last colon (decorated prefixes end with
       ': <emotion>').
    3. Drop parenthetical meta like '(distinct scene 2)'.
    4. Keep letters (latin + hangul) only.
    5. Match the whole cleaned phrase, else its final token, against the
       vocabulary. No match -> 'unknown'.
    """
    known = set(vocabulary)
    text = str(raw or "").strip().lower()
    if not text:
        return UNKNOWN
    if ":" in text:
        text = text.rsplit(":", 1)[-1].strip()
    text = re.sub(r"\([^)]*\)", "", text)
    text = re.sub(r"[^a-z가-힣\s]", " ", text).strip()
    if not text:
        return UNKNOWN
    if text in known:
        return text
    last_token = text.split()[-1]
    if last_token in known:
        return last_token
    return UNKNOWN
