"""
FFmpeg Helpers — Builds FFmpeg command strings for video composition.
Handles Ken Burns effect, text overlay (subtitles), and audio merging.

Key Design:
  • Each scene: image → zoompan (Ken Burns) → drawtext subtitle → audio mix
  • Ken Burns alternates between zoom-in and zoom-out per scene
  • Subtitles use a fallback fontfile path for CJK compatibility
  • Text escaping handles FFmpeg's special chars robustly on Windows
"""
from __future__ import annotations
import logging
import os
import shutil
from pathlib import Path
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class SubtitleSpec:
    """Specification for one timed subtitle phrase."""
    text: str
    start_time: float
    end_time: float


@dataclass
class SceneSpec:
    """Specification for one video scene."""
    image_path: Path
    audio_path: Path
    narration_text: str
    duration: float
    scene_number: int
    is_first_appearance: bool = True
    subtitles: list[SubtitleSpec] = None
    visual_tone: str = "neutral"
    # When set, this scene is an ANIMATED (image-to-video) clip: the renderer uses
    # this pre-generated video as the visual source instead of the still image +
    # Ken Burns zoompan. Subtitles are still burned in and the TTS audio is muxed.
    video_clip_path: Path = None


MARKDOWN_SUBTITLE_MARKERS = ("**", "__", "*", "_", "`")
BAD_SUBTITLE_CHARS = ("�", "□")
SUBTITLE_BOUNDARY_PUNCTUATION = "'\"‘’“”`"
SUBTITLE_ONLY_PUNCTUATION = SUBTITLE_BOUNDARY_PUNCTUATION + ".,!?~…·ㆍ,，.。！？、;；:：()[]{}<>《》〈〉「」『』"

INCOMPLETE_KOREAN_ENDINGS = (
    "갔다오", "보았습", "도와주", "사랑했",
    "했", "았", "었", "였", "겠", "습", "줬", "갔", "봤",
)
VALID_KOREAN_ENDING_EXCEPTIONS = (
    "갔죠", "갔습니다", "갔다왔어요", "갔다와요", "봤죠", "됐죠",
)
INVALID_BODY_ADJECTIVE_PAIRS = {
    ("눈", "가난한"), ("손", "외로운"), ("입", "행복한"),
    ("눈", "외로운"), ("눈", "행복한"), ("손", "가난한"),
    ("손", "행복한"), ("입", "가난한"), ("입", "외로운"),
}
UNNATURAL_KOREAN_PATTERNS = (
    "행복해했습니다", "행복해했다", "행복해하였습니다", "행복해하였다",
    "가치 그것을", "것이라고였죠",
)


class SubtitleValidationError(ValueError):
    """Raised when subtitle cards are unsafe to render."""

    def __init__(self, issues: list[dict[str, Any]]):
        self.issues = issues
        first = issues[0] if issues else {"reason": "Unknown subtitle validation failure"}
        super().__init__(f"Subtitle Validation Failed: {first.get('reason', 'Unknown subtitle validation failure')}")


def sanitize_subtitle_text(text: str) -> str:
    """Remove Markdown styling and force subtitle text into a single display line."""
    t = str(text or "")
    t = t.replace("\r\n", " ").replace("\r", " ")
    t = t.replace("\\N", " ").replace("\\n", " ").replace("\n", " ")
    for marker in MARKDOWN_SUBTITLE_MARKERS:
        t = t.replace(marker, "")
    return " ".join(t.split()).strip()


def sanitize_subtitle_card_text(text: str) -> str:
    """Return a render-safe subtitle card with standalone boundary punctuation removed."""
    clean = sanitize_subtitle_text(text)
    if clean and all(ch.isspace() or ch in SUBTITLE_ONLY_PUNCTUATION for ch in clean):
        return ""
    return clean.strip(SUBTITLE_BOUNDARY_PUNCTUATION).strip()


def _has_boundary_punctuation(raw: str, clean: str) -> bool:
    base = sanitize_subtitle_text(raw)
    return bool(base and clean != base and any(ch in SUBTITLE_BOUNDARY_PUNCTUATION for ch in base))


def _korean_tokens(text: str) -> list[str]:
    import re

    return re.findall(r"[가-힣]+", sanitize_subtitle_card_text(text))


def has_invalid_korean_phrase(text: str) -> bool:
    """Detect high-confidence semantically invalid Korean fragments."""
    clean = sanitize_subtitle_card_text(text)
    tokens = _korean_tokens(clean)
    if any(pattern in clean for pattern in UNNATURAL_KOREAN_PATTERNS):
        return True
    return any((left, right) in INVALID_BODY_ADJECTIVE_PAIRS for left, right in zip(tokens, tokens[1:]))


def has_incomplete_korean_ending(text: str) -> bool:
    """Detect Korean cards ending with visibly truncated predicate endings."""
    clean = sanitize_subtitle_card_text(text)
    if not clean or any(clean.endswith(valid) for valid in VALID_KOREAN_ENDING_EXCEPTIONS):
        return False
    return any(clean.endswith(ending) for ending in INCOMPLETE_KOREAN_ENDINGS)


def _has_subtitle_newline(text: str) -> bool:
    return any(marker in text for marker in ("\r", "\n", "\\N", "\\n"))


def validate_subtitles_for_render(
    subtitles: list[SubtitleSpec],
    max_len: int = 12,
    font_name: str | None = None,
    safe_width_px: int | None = None,
    font_size: int = 114,
) -> dict[str, Any]:
    """Validate subtitle cards before FFmpeg rendering and return QA metrics."""
    issues: list[dict[str, Any]] = []
    card_lengths: list[int] = []
    markdown_found = 0
    multiline_found = 0
    empty_cards = 0
    replacement_char_found = 0
    box_char_found = 0

    if safe_width_px is None:
        safe_width_px = calculate_subtitle_safe_width()

    if font_name is None:
        font_name = _get_font_name()
    if not font_name:
        issues.append({"status": "FAIL", "reason": "Korean font unavailable", "card_index": None, "text": ""})

    for idx, sub in enumerate(subtitles):
        raw = sub.text or ""
        base_clean = sanitize_subtitle_text(raw)
        clean = sanitize_subtitle_card_text(raw)
        card_lengths.append(len(clean))

        if base_clean and not clean:
            empty_cards += 1
            issues.append({"status": "FAIL", "reason": "Punctuation-only subtitle card", "card_index": idx, "text": raw})
        elif not clean:
            empty_cards += 1
            issues.append({"status": "FAIL", "reason": "Empty subtitle card", "card_index": idx, "text": raw})
        if _has_boundary_punctuation(raw, clean):
            issues.append({"status": "FAIL", "reason": "Standalone punctuation at subtitle boundary", "card_index": idx, "text": raw, "clean_text": clean})
        if has_invalid_korean_phrase(clean):
            issues.append({"status": "FAIL", "reason": "Invalid Korean phrase", "card_index": idx, "text": clean})
        if has_incomplete_korean_ending(clean):
            issues.append({"status": "FAIL", "reason": "Incomplete Korean ending", "card_index": idx, "text": clean})
        if any(marker in raw for marker in MARKDOWN_SUBTITLE_MARKERS):
            markdown_found += 1
            issues.append({"status": "FAIL", "reason": "Markdown character found", "card_index": idx, "text": raw})
        if _has_subtitle_newline(raw):
            multiline_found += 1
            issues.append({"status": "FAIL", "reason": "Multiline subtitle found", "card_index": idx, "text": raw})
        if "�" in raw or "�" in clean:
            replacement_char_found += 1
            issues.append({"status": "FAIL", "reason": "Replacement character found", "card_index": idx, "text": raw})
        if "□" in raw or "□" in clean:
            box_char_found += 1
            issues.append({"status": "FAIL", "reason": "Box character found", "card_index": idx, "text": raw})
        if max_len and len(clean) > max_len:
            issues.append({"status": "FAIL", "reason": "Card length exceeded", "card_index": idx, "text": clean})
        estimated_width = estimate_subtitle_width_px(clean, font_size=font_size)
        if estimated_width > safe_width_px:
            issues.append({
                "status": "FAIL",
                "reason": "Subtitle too wide for one-line render",
                "card_index": idx,
                "text": clean,
                "estimated_width_px": estimated_width,
                "safe_width_px": safe_width_px,
            })

    total_cards = len(subtitles)
    return {
        "status": "FAIL" if issues else "PASS",
        "total_cards": total_cards,
        "max_length": max(card_lengths) if card_lengths else 0,
        "average_length": round(sum(card_lengths) / total_cards, 2) if total_cards else 0.0,
        "markdown_found": markdown_found,
        "multiline_found": multiline_found,
        "empty_cards": empty_cards,
        "replacement_char_found": replacement_char_found,
        "box_char_found": box_char_found,
        "safe_width_px": safe_width_px,
        "font_size": font_size,
        "font_used": font_name,
        "issues": issues,
        "sheets_status": "subtitle_qa_failed" if issues else "subtitle_qa_passed",
    }


def build_subtitle_qa_report(
    subtitles: list[SubtitleSpec],
    max_len: int = 12,
    ass_path: str | None = None,
    mp4_path: str | None = None,
    capture_path: str | None = None,
    dialogue_count: int | None = None,
    style_count: int | None = None,
) -> dict[str, Any]:
    """Build the machine-readable subtitle QA report used by automation."""
    report = validate_subtitles_for_render(subtitles, max_len=max_len)
    report.update({
        "ass_path": ass_path,
        "mp4_path": mp4_path,
        "capture_path": capture_path,
        "dialogue_count": dialogue_count,
        "style_count": style_count,
    })
    return report


def capture_final_mp4_frames(mp4_path: Path, output_dir: Path, timestamps: list[float] | None = None) -> list[Path]:
    """Capture representative still frames from the rendered MP4 for final QA."""
    import subprocess

    output_dir.mkdir(parents=True, exist_ok=True)
    if timestamps is None:
        duration = max(get_video_duration(mp4_path), 1.0)
        timestamps = [0.5, max(0.5, duration * 0.5), max(0.5, duration - 0.5)]

    ffmpeg = get_ffmpeg_path()
    captures: list[Path] = []
    for idx, ts in enumerate(timestamps, start=1):
        capture_path = output_dir / f"final_capture_{idx:02d}.png"
        cmd = [
            ffmpeg, "-y",
            "-ss", f"{max(0.0, ts):.3f}",
            "-i", str(mp4_path),
            "-frames:v", "1",
            "-q:v", "2",
            str(capture_path),
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if res.returncode != 0:
            err = res.stderr.decode("utf-8", errors="replace")
            raise RuntimeError(f"Final MP4 capture failed: {err[-300:]}")
        if capture_path.exists() and capture_path.stat().st_size > 0:
            captures.append(capture_path)
    return captures


def build_final_mp4_qa_report(
    mp4_path: Path,
    subtitles: list[SubtitleSpec],
    job_dir: Path,
    max_len: int = 9,
) -> dict[str, Any]:
    """Validate the final rendered MP4 has capture artifacts and subtitle QA still passes."""
    subtitle_report = validate_subtitles_for_render(subtitles, max_len=max_len)
    captures = capture_final_mp4_frames(mp4_path, job_dir / "final_mp4_captures")
    issues = list(subtitle_report.get("issues", []))
    if not captures:
        issues.append({"status": "FAIL", "reason": "Final MP4 capture missing", "text": str(mp4_path)})
    return {
        "status": "FAIL" if issues else "PASS",
        "mp4_path": str(mp4_path),
        "capture_paths": [str(path) for path in captures],
        "subtitle_status": subtitle_report["status"],
        "one_line_subtitles": subtitle_report["status"] == "PASS",
        "yellow_highlight_expected": True,
        "black_box_absent_expected": True,
        "issues": issues,
    }


def assert_subtitles_valid_for_render(
    subtitles: list[SubtitleSpec],
    max_len: int = 18,
    safe_width_px: int | None = None,
    font_size: int = 114,
) -> dict[str, Any]:
    report = validate_subtitles_for_render(
        subtitles, max_len=max_len, safe_width_px=safe_width_px, font_size=font_size
    )
    if report["status"] != "PASS":
        raise SubtitleValidationError(report["issues"])
    return report


# ═══════════════════════════════════════════════════════════════
# Font resolution
# ═══════════════════════════════════════════════════════════════

def _find_font_path() -> str:
    """
    Find a CJK-compatible font on the system.
    Returns the fontfile path (forward slashes for FFmpeg).
    """
    candidates = [
        # Windows — prefer stable single-file Korean fonts before TTC fallback.
        r"C:/Windows/Fonts/malgunbd.ttf",
        r"C:/Windows/Fonts/malgun.ttf",
        r"C:/Windows/Fonts/NanumGothicBold.ttf",
        r"C:/Windows/Fonts/NanumGothic.ttf",
        r"C:/Windows/Fonts/batang.ttc",
        # S-Core Dream (optional thick font if installed)
        r"C:/Windows/Fonts/SCDream8.otf",
        r"C:/Windows/Fonts/SCDream7.otf",
        r"C:/Windows/Fonts/SCDream9.otf",
        r"C:/Windows/Fonts/SCDream6.otf",
        r"C:/Windows/Fonts/YuGothB.ttc",
        r"C:/Windows/Fonts/meiryo.ttc",
        r"C:/Windows/Fonts/arial.ttf",
        # macOS
        "/System/Library/Fonts/AppleSDGothicNeo.ttc",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        # Linux
        "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for p in candidates:
        if os.path.exists(p):
            logger.info(f"Using font: {p}")
            return p.replace("\\", "/")

    # Last resort — use Arial by font name (no fontfile)
    logger.warning("No CJK font file found; falling back to Arial by name")
    return ""


_CACHED_FONT: str | None = None


def _get_font_path() -> str:
    global _CACHED_FONT
    if _CACHED_FONT is None:
        _CACHED_FONT = _find_font_path()
    return _CACHED_FONT


# ═══════════════════════════════════════════════════════════════
# FFmpeg path resolution
# ═══════════════════════════════════════════════════════════════

def get_ffmpeg_path() -> str:
    """Resolve the ffmpeg executable path."""
    # Check if ffmpeg is on PATH
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        return ffmpeg

    # Check common install locations on Windows
    common_paths = [
        r"C:\ffmpeg\bin\ffmpeg.exe",
        r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
        r"C:\tools\ffmpeg\bin\ffmpeg.exe",
        os.path.expanduser(r"~\ffmpeg\bin\ffmpeg.exe"),
    ]
    for p in common_paths:
        if os.path.exists(p):
            return p

    # Default — hope it's on PATH
    return "ffmpeg"


def get_ffprobe_path() -> str:
    """Resolve the ffprobe executable path."""
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        return ffprobe

    # Derive from ffmpeg path
    ffmpeg = get_ffmpeg_path()
    ffprobe_candidate = ffmpeg.replace("ffmpeg", "ffprobe")
    if os.path.exists(ffprobe_candidate):
        return ffprobe_candidate

    return "ffprobe"


# ═══════════════════════════════════════════════════════════════
# Text handling
# ═══════════════════════════════════════════════════════════════

def _is_cjk(text: str) -> bool:
    """Check if text contains CJK (Chinese/Japanese/Korean) characters."""
    for char in text:
        cp = ord(char)
        if (0xAC00 <= cp <= 0xD7AF or   # Korean Hangul
            0x4E00 <= cp <= 0x9FFF or    # CJK Unified
            0x3040 <= cp <= 0x309F or    # Hiragana
            0x30A0 <= cp <= 0x30FF):     # Katakana
            return True
    return False


def _escape_drawtext(text: str) -> str:
    """
    Escape text for FFmpeg drawtext filter.
    FFmpeg drawtext requires escaping: ' and backslash.
    To avoid complex colon-escaping bugs in filtergraphs, we replace colons with a dash.
    """
    # Replace colons with dash
    text = text.replace(":", " -")
    # First escape backslashes
    text = text.replace("\\", "\\\\\\\\")
    # Escape single quotes
    text = text.replace("'", "'\\\\\\''")
    # Escape percent signs (used for time codes)
    text = text.replace("%", "%%")
    # Escape semicolons
    text = text.replace(";", "\\\\;")
    return text


def _wrap_text(text: str, max_chars: int) -> str:
    """Wrap text at appropriate boundaries for subtitle display."""
    if len(text) <= max_chars:
        return text

    # For CJK: split by character count
    if _is_cjk(text):
        lines = []
        for i in range(0, len(text), max_chars):
            lines.append(text[i : i + max_chars])
        return "\n".join(lines)

    # For non-CJK: split at word boundaries
    words = text.split()
    lines = []
    current_line = ""

    for word in words:
        test = f"{current_line} {word}".strip() if current_line else word
        if len(test) <= max_chars:
            current_line = test
        else:
            if current_line:
                lines.append(current_line)
            current_line = word

    if current_line:
        lines.append(current_line)

    return "\n".join(lines)


# ═══════════════════════════════════════════════════════════════
# ASS Subtitles and Camera Movement helpers
# ═══════════════════════════════════════════════════════════════

def _get_font_name() -> str:
    """Resolve the font name from font file path for ASS formatting."""
    path = _get_font_path().lower()
    if "malgun" in path:
        return "Malgun Gothic"
    if "nanumgothic" in path:
        return "NanumGothic"
    if "batang" in path:
        return "Batang"
    if "scdream" in path:
        return "S-Core Dream"
    if "yugoth" in path:
        return "Yu Gothic"
    if "meiryo" in path:
        return "Meiryo"
    return "S-Core Dream" if "windows" in os.name.lower() or "c:" in path else "Arial"


def _format_ass_time(seconds: float) -> str:
    """Format seconds into ASS timing string H:MM:SS.cs"""
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    cs = int(round((seconds % 1) * 100))
    if cs == 100:
        cs = 0
        s += 1
        if s == 60:
            s = 0
            m += 1
            if m == 60:
                m = 0
                h += 1
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


HIGHLIGHT_KEYWORDS = (
    "깨달았어요", "깨달음", "행복", "사랑", "희생", "우정", "용기", "꿈", "진실", "자유", "믿음", "부탁", "감사",
)
HIGHLIGHT_ASS_COLOR = "&H0000D4FF&"  # #FFD400 in ASS BGR order


def _apply_ass_highlight(text: str, target: str) -> str:
    return text.replace(target, f"{{\\c{HIGHLIGHT_ASS_COLOR}}}{target}{{\\c&HFFFFFF&}}", 1)


def _keyword_match_allowed(text: str, keyword: str, idx: int) -> bool:
    after = text[idx + len(keyword):idx + len(keyword) + 1]
    # Avoid highlighting the root in adjective forms like "행복한"; prefer a noun later in the card.
    if keyword == "행복" and after == "한":
        return False
    return True


def _auto_highlight_target(text: str) -> str:
    import re

    particle_suffixes = (
        "에게", "께서", "에서", "으로", "처럼", "부터", "까지", "에게는", "은", "는", "이", "가", "을", "를", "에", "의", "도", "만", "와", "과", "로",
    )
    skip_words = {"그", "이", "저", "더", "두", "또", "참", "왜", "곧", "이제", "마침내", "하지만"}
    tokens = re.findall(r"[가-힣A-Za-z0-9]+", text)
    for token in reversed(tokens):
        candidate = token
        for suffix in particle_suffixes:
            if candidate.endswith(suffix) and len(candidate) > len(suffix) + 1:
                candidate = candidate[: -len(suffix)]
                break
        if len(candidate) >= 2 and candidate not in skip_words and not candidate.endswith("한"):
            return candidate
    for token in reversed(tokens):
        if len(token) >= 2 and token not in skip_words:
            return token
    return ""


def _highlight_one_core_keyword(text: str) -> tuple[str, bool]:
    """Highlight exactly one word/phrase per card, yellow.

    Returns (rendered_text, did_highlight). Reference style (sureVideo) puts one
    yellow accent on almost every card: a curated core keyword when present,
    otherwise the card's key word (the last meaningful token). This is deliberately
    frequent — one accent per card — not rare.
    """
    for keyword in HIGHLIGHT_KEYWORDS:
        idx = text.find(keyword)
        if idx >= 0 and _keyword_match_allowed(text, keyword, idx):
            return _apply_ass_highlight(text, keyword), True
    target = _auto_highlight_target(text)
    if target:
        return _apply_ass_highlight(text, target), True
    return text, False


def _highlight_text(text: str, color_bgr: str) -> str:
    """Replace **bold text** with ASS style bold and primary color formatting."""
    import re
    pattern = r"\*\*(.*?)\*\*"
    return re.sub(pattern, lambda m: f"{{\\c{color_bgr}\\b1}}{m.group(1)}{{\\c&HFFFFFF&\\b0}}", text)


def format_subtitles_path(path: Path) -> str:
    """Escape ASS file paths for FFmpeg filter on Windows/Unix."""
    path_str = str(path.resolve()).replace("\\", "/")
    path_str = path_str.replace("'", "'\\\\\\''")
    if ":" in path_str:
        drive, rest = path_str.split(":", 1)
        path_str = f"{drive}\\:{rest}"
    return path_str


def estimate_subtitle_width_px(text: str, font_size: int = 114) -> int:
    """Conservative visual width estimate for one-line ASS subtitles."""
    clean = sanitize_subtitle_card_text(text)
    width = 0.0
    for ch in clean:
        if ch.isspace():
            width += font_size * 0.32
        elif _is_cjk(ch):
            width += font_size * 0.82
        elif ch.isupper():
            width += font_size * 0.62
        else:
            width += font_size * 0.52
    return int(width)


def calculate_subtitle_safe_width(
    video_width: int = 1080,
    safe_width_ratio: float = 0.78,
    margin_l: int = 100,
    margin_r: int = 100,
) -> int:
    """Calculate conservative horizontal subtitle safe width in pixels."""
    return min(video_width - margin_l - margin_r, int(video_width * safe_width_ratio))


def calculate_cjk_max_chars(safe_width: int, font_size: int) -> int:
    """Estimate max CJK characters that fit in safe width for the given ASS font size."""
    estimated_cjk_char_width = int(font_size * 1.05) + 4 + 3
    return max(1, int(safe_width / estimated_cjk_char_width))


def calculate_subtitle_margin_v(height: int = 1920, subtitle_y_ratio: float = 0.75) -> int:
    """Calculate ASS bottom margin for Alignment=2 from a target y ratio."""
    return int(height * (1 - subtitle_y_ratio))


SUBTITLE_SINGLE_LINE_FONT_SIZE = 114
SUBTITLE_DOUBLE_LINE_FONT_SIZE = 92


def _split_ass_lines(wrapped_text: str) -> list[str]:
    ass_newline = chr(92) + "N"
    return [line for line in wrapped_text.split(ass_newline) if line]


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
        "ass_text": f"{{\\q2\\fs{font_size}}}{wrapped}",
        "ass_prefix": f"{{\\q2\\fs{font_size}}}",
    }


def _clean_styling_for_analysis(word: str) -> str:
    """Remove only markdown bold markers used by subtitle styling analysis."""
    return word.replace("**", "").strip()


def _split_single_token_for_two_line_policy(text: str, max_chars: int) -> list[str]:
    """Split a single long visible token into at most two lines without stripping styling."""
    from app.utils.subtitle_text import visible_len

    if visible_len(text) <= max_chars:
        return [text]

    chunks: list[str] = []
    current: list[str] = []
    visible_count = 0
    i = 0
    while i < len(text):
        if text[i:i + 2] == "**":
            current.append("**")
            i += 2
            continue
        if visible_count >= max_chars and not chunks:
            chunks.append("".join(current).strip())
            current = []
            visible_count = 0
        current.append(text[i])
        visible_count += 1
        i += 1

    if current:
        chunks.append("".join(current).strip())
    return [chunk for chunk in chunks if chunk][:2]


def wrap_subtitle_text(text: str, max_chars: int = 16) -> str:
    """
    Final subtitle safety guard.
    Normal card splitting must happen upstream, but this function protects ASS output from
    Markdown markers, explicit newlines, ASS newlines, and repeated whitespace.
    It never creates \\N and always returns one display line.
    """
    return sanitize_subtitle_card_text(text)


def write_ass_file(
    subtitles: list[SubtitleSpec],
    visual_tone: str,
    output_path: Path,
    width: int = 1080,
    height: int = 1920,
    subtitle_y_ratio: float | None = None,
    safe_width_ratio: float = 0.78,
    margin_l: int = 100,
    margin_r: int = 100,
    font_size: int = 114,
) -> Path:
    """Write subtitle specifications to an ASS file with visual styling.

    font_size defaults to 114 (tuned for 1080-wide portrait shortform). Longform
    passes a smaller size suited to a 1920-wide landscape frame.
    """
    font_name = _get_font_name()
    # Caption vertical position: an explicit arg wins; otherwise use config, then a
    # sensible default. This lets callers (and tests) pin a ratio while production
    # picks it up from settings.subtitle_y_ratio.
    if subtitle_y_ratio is None:
        try:
            from app.config import settings as _settings
            subtitle_y_ratio = float(getattr(_settings, "subtitle_y_ratio", 0.69))
        except Exception:
            subtitle_y_ratio = 0.69
    margin_v = calculate_subtitle_margin_v(height=height, subtitle_y_ratio=subtitle_y_ratio)
    safe_width = calculate_subtitle_safe_width(
        video_width=width,
        safe_width_ratio=safe_width_ratio,
        margin_l=margin_l,
        margin_r=margin_r,
    )
    
    # Determine highlight color based on visual tone
    if visual_tone == "emotional":
        highlight_color = "&H0000CCFF&"  # Soft gold (BGR: R=FF, G=CC, B=00)
    elif visual_tone == "important":
        highlight_color = "&H005CB8FF&"  # Soft warm sky blue (BGR: R=FF, G=B8, B=5C)
    else:
        highlight_color = "&H0000E6FF&"  # Soft yellow (BGR: R=FF, G=E6, B=00)
  
    ass_lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 2",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        # White text with a thin black outline (BorderStyle=1) — NO ASS box. The
        # translucent caption box is drawn separately with ffmpeg drawbox, because
        # libass renders the BorderStyle=3 box fully opaque regardless of its alpha.
        # Outline=3 + a small shadow keep the glyphs readable over the box.
        f"Style: Default,{font_name},{font_size},&H00FFFFFF,&H000000FF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,3,1,2,{margin_l},{margin_r},{margin_v},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"
    ]
 
    # (The translucent box is drawn by ffmpeg drawbox in build_scene_video_cmd, not
    # here — libass renders the ASS box opaque regardless of alpha.)

    # Reference style highlights one accent on (almost) every card, so there is no
    # per-scene budget — each card gets its own single yellow accent.
    for sub in subtitles:
        logger.info(
            "[KOREAN_TRACE] write_ass_file SubtitleSpec.text repr=%r ascii=%s start=%.3f end=%.3f path=%s",
            sub.text,
            ascii(sub.text),
            sub.start_time,
            sub.end_time,
            output_path,
        )
        start_str = _format_ass_time(sub.start_time)
        end_str = _format_ass_time(sub.end_time)

        render_plan = build_subtitle_render_plan(sub.text, safe_width=safe_width)
        highlighted, _did = _highlight_one_core_keyword(render_plan["wrapped"])
        # libass ignores the Style BackColour alpha for BorderStyle=3, so make the
        text_formatted = f'{render_plan["ass_prefix"]}{highlighted}'
        # Strip any remaining markdown markers (**, *, __, _, `) to prevent exposure.
        for marker in MARKDOWN_SUBTITLE_MARKERS:
            text_formatted = text_formatted.replace(marker, "")
        
        ass_lines.append(
            f"Dialogue: 0,{start_str},{end_str},Default,,0,0,0,,{text_formatted}"
        )
 
    ass_content = "\n".join(ass_lines)
    logger.info("[KOREAN_TRACE] ASS content before write repr=%r ascii=%s", ass_content, ascii(ass_content))
    output_path.write_text(ass_content, encoding="utf-8-sig")
    ass_readback = output_path.read_text(encoding="utf-8-sig")
    logger.info("[KOREAN_TRACE] ASS content readback repr=%r ascii=%s", ass_readback, ascii(ass_readback))
    return output_path


def get_camera_movement_filter(
    scene_number: int,
    total_frames: int,
    width: int,
    height: int,
    fps: int,
) -> str:
    """Generate the zoompan filter expression for one of 7 non-repeating movements."""
    if scene_number == 1:
        # Smooth centered push-in (no handheld sway to prevent user-reported jitter)
        zoom = f"min(1.0+on*(0.15/{total_frames}),1.15)"
        x = "iw/2-(iw/zoom/2)"
        y = "ih/2-(ih/zoom/2)"
        return (
            f"zoompan=z='{zoom}'"
            f":d={total_frames}"
            f":x='{x}'"
            f":y='{y}'"
            f":s={width}x{height}"
            f":fps={fps}"
        )

    # Ensure every other scene has dynamic, premium movement (no static holds)
    # 6 active, dynamic movements (1: Slow Push In, 2: Slow Pull Out, 3: Left to Right Pan, 4: Right to Left Pan, 5: Slight Drift, 6: Cinematic Hold)
    idx = scene_number - 1
    active_cycle = [1, 3, 5, 2, 4, 6]
    movement_idx = active_cycle[idx % len(active_cycle)]

    if movement_idx == 0:
        # 1. Static Shot
        zoom = "1.08"
        x = "iw/2-(iw/zoom/2)"
        y = "ih/2-(ih/zoom/2)"
    elif movement_idx == 1:
        # 2. Slow Push In — halved rate for a gentler, sureVideo-like drift.
        zoom = "min(zoom+0.0004,1.12)"
        x = "iw/2-(iw/zoom/2)"
        y = "ih/2-(ih/zoom/2)"
    elif movement_idx == 2:
        # 3. Slow Pull Out — halved rate.
        zoom = "if(eq(on,1),1.12,max(zoom-0.0004,1.0))"
        x = "iw/2-(iw/zoom/2)"
        y = "ih/2-(ih/zoom/2)"
    elif movement_idx == 3:
        # 4. Left to Right Pan — traverse only half the frame so the motion is slow.
        zoom = "1.12"
        x = f"0.5*(on/{total_frames})*(iw-(iw/zoom))"
        y = "ih/2-(ih/zoom/2)"
    elif movement_idx == 4:
        # 5. Right to Left Pan — half traversal.
        zoom = "1.12"
        x = f"(0.5-0.5*(on/{total_frames}))*(iw-(iw/zoom))"
        y = "ih/2-(ih/zoom/2)"
    elif movement_idx == 5:
        # 6. Slight Drift (diagonal) — halved rate and traversal.
        zoom = "min(zoom+0.0003,1.10)"
        x = f"0.5*(on/{total_frames})*(iw-(iw/zoom))"
        y = f"0.5*(on/{total_frames})*(ih-(ih/zoom))"
    else:
        # 7. Cinematic Hold (organic handheld stabilization effect, zoom scale 1.08)
        zoom = "1.08"
        x = "(iw/2-(iw/zoom/2)) + 12*sin(on/8)"
        y = "(ih/2-(ih/zoom/2)) + 12*cos(on/8)"

    return (
        f"zoompan=z='{zoom}'"
        f":d={total_frames}"
        f":x='{x}'"
        f":y='{y}'"
        f":s={width}x{height}"
        f":fps={fps}"
    )


def get_video_duration(video_path: Path) -> float:
    """Get the video duration using ffprobe."""
    import subprocess
    import json
    ffprobe = get_ffprobe_path()
    try:
        cmd = [
            ffprobe, "-v", "error",
            "-show_entries", "format=duration",
            "-of", "json",
            str(video_path)
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=True)
        data = json.loads(res.stdout)
        return float(data["format"]["duration"])
    except Exception as e:
        logger.error(f"Failed to get video duration for {video_path}: {e}")
        return 5.0


# ═══════════════════════════════════════════════════════════════
# Scene video builder
# ═══════════════════════════════════════════════════════════════

def build_subtitle_box_filters(
    subtitles: list["SubtitleSpec"],
    width: int,
    height: int,
    font_size: int = SUBTITLE_SINGLE_LINE_FONT_SIZE,
    y_ratio: float = 0.55,
    box_opacity: float = 0.62,
) -> str:
    """Return chained ``drawbox`` filters for a translucent caption bar per card.

    libass ignores the ASS box (BorderStyle=3) alpha entirely, so the translucent
    box is drawn with ffmpeg ``drawbox`` instead — one box per subtitle card, sized
    to the card's text, centred horizontally, at the caption's vertical position,
    and shown only during that card's time window. Returns "" if there are no cards.
    """
    if not subtitles:
        return ""
    # Approximate metrics for the caption font at this size, measured from real
    # Malgun Gothic renders (a CJK glyph is ~0.86 em wide here, not a full em) so
    # the box hugs the text like the reference instead of spanning the frame.
    char_w = font_size * 0.86
    space_w = font_size * 0.30
    pad_x = int(font_size * 0.30)
    box_h = int(font_size * 1.45)
    # Vertical: match the box centre to the GLYPH centre, not to y_ratio directly.
    # ASS Alignment=2 places the text's bottom at margin_v = height*(1-y_ratio) from
    # the bottom edge, i.e. glyph bottom at screen-y = height - margin_v = height*y_ratio;
    # the glyph centre is ~font_size/2 above that. Centre the box there so text sits
    # in the middle of the box (previously the box hung below the text).
    glyph_center_y = int(height * y_ratio) - int(font_size * 0.5)
    box_y = glyph_center_y - box_h // 2

    filters = []
    for sub in subtitles:
        text = sanitize_subtitle_card_text(sub.text).replace("**", "")
        # Visible width: CJK/others count as one glyph-width, spaces are narrower.
        n_space = text.count(" ")
        n_glyph = len(text) - n_space
        text_w = n_glyph * char_w + n_space * space_w
        box_w = int(text_w + pad_x * 2)
        if box_w <= 0:
            continue
        box_w = min(box_w, width)          # never wider than the frame
        box_x = (width - box_w) // 2
        # Show the box only while this card is on screen.
        enable = f"between(t,{sub.start_time:.3f},{sub.end_time:.3f})"
        filters.append(
            f"drawbox=x={box_x}:y={box_y}:w={box_w}:h={box_h}:"
            f"color=black@{box_opacity:.2f}:t=fill:enable='{enable}'"
        )
    return ",".join(filters)


def build_scene_video_cmd(
    spec: SceneSpec,
    output_path: Path,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    subtitle_font_size: int = 114,
) -> list[str]:
    """
    Build FFmpeg command to create a single scene video with:
    - Cinematic camera movement (Ken Burns/Drift/Shake)
    - High-fidelity ASS subtitles burn-in
    - Scene audio
    """
    duration = max(spec.duration, 1.0)
    total_frames = int(duration * fps)

    # 1. Resolve camera movement
    zoompan = get_camera_movement_filter(
        scene_number=spec.scene_number,
        total_frames=total_frames,
        width=width,
        height=height,
        fps=fps,
    )

    # 2. Write ASS subtitle file dynamically
    ass_path = output_path.with_suffix(".ass")
    subtitles = spec.subtitles or [SubtitleSpec(text=spec.narration_text, start_time=0.0, end_time=duration)]
    write_ass_file(subtitles, spec.visual_tone, ass_path, width=width, height=height, font_size=subtitle_font_size)

    # 3. Format and escape ASS subtitles filter path for FFmpeg
    escaped_sub_path = format_subtitles_path(ass_path)

    # 3b. Translucent caption boxes via drawbox (libass ignores the ASS box alpha).
    # Read the configured position/opacity so it matches the ASS caption placement.
    try:
        from app.config import settings as _settings
        _y_ratio = float(getattr(_settings, "subtitle_y_ratio", 0.55))
        _alpha_hex = str(getattr(_settings, "subtitle_box_alpha", "&H60")).replace("&H", "").replace("&", "")
        _box_opacity = round(1.0 - (int(_alpha_hex, 16) / 255.0), 2)  # ASS alpha -> opacity
    except Exception:
        _y_ratio, _box_opacity = 0.55, 0.62
    box_filters = build_subtitle_box_filters(
        subtitles, width=width, height=height, y_ratio=_y_ratio, box_opacity=_box_opacity,
    )
    box_chain = (box_filters + ",") if box_filters else ""

    # 4. Construct filter chain (Pre-scale to 3× the target frame to avoid jitter
    # during zoompan, then zoom, then burn subtitles). The prescale is derived from
    # width/height so it is correct for BOTH portrait shortform (1080x1920 → 3240x5760,
    # identical to the previous hardcoded value) AND landscape longform (1920x1080 →
    # 5760x3240).
    prescale_w, prescale_h = width * 3, height * 3
    apply_rain = False
    if spec.scene_number == 1:
        text_lower = spec.narration_text.lower()
        keywords = [
            "비", "폭풍", "비극", "슬픔", "눈물", "어둠", "상실", "고통", "절망", "위기", "재앙", "재산", "자녀", "이별", "죽음", "잃은",
            "rain", "storm", "tragedy", "sad", "tear", "dark", "loss", "pain", "despair", "disaster", "ruin", "death", "lost", "parting"
        ]
        has_keyword = any(kw in text_lower for kw in keywords)
        apply_rain = (spec.visual_tone == "emotional" or has_keyword)

    # ── Animated (image-to-video) scene branch ──────────────────────────
    # If this scene has a pre-generated video clip, use it as the visual source:
    # no -loop, no zoompan (the clip already moves). We scale/pad it to the frame,
    # hold the last frame (tpad) so a short clip covers the full narration duration,
    # then burn subtitles. Audio is the scene's TTS as usual.
    if getattr(spec, "video_clip_path", None):
        ffmpeg = get_ffmpeg_path()
        # scale to fit inside the frame preserving aspect, pad to exact WxH, hold
        # last frame to reach `duration`, then subtitle box + burn-in.
        clip_chain = (
            f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},"
            f"tpad=stop_mode=clone:stop_duration={duration:.2f},"
            f"fps={fps},format=yuv420p,{box_chain}subtitles='{escaped_sub_path}'[outv]"
        )
        cmd = [
            ffmpeg, "-y",
            "-i", str(spec.video_clip_path),
            "-i", str(spec.audio_path),
            "-filter_complex", clip_chain,
            "-map", "[outv]",
            "-map", "1:a",
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "18",
            "-c:a", "aac",
            "-b:a", "192k",
            "-ar", "44100",
            "-t", str(duration),
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            "-shortest",
            str(output_path),
        ]
        return cmd

    if apply_rain:
        logger.info(f"Applying procedural falling rain animation to scene {spec.scene_number}")
        filter_complex = (
            f"[0:v]scale={prescale_w}:{prescale_h}:flags=lanczos,{zoompan},format=yuv420p[zoomed]; "
            f"color=c=black:s={width}x{height}:d={duration:.2f}[bg]; "
            f"[bg]noise=all_strength=80:all_flags=u,scroll=vertical=0.15,scale={width}:40,scale={width}:{height},format=yuv420p[rain]; "
            f"[zoomed][rain]blend=all_mode=screen:all_opacity=0.25,{box_chain}subtitles='{escaped_sub_path}'[outv]"
        )
    else:
        filter_complex = f"[0:v]scale={prescale_w}:{prescale_h}:flags=lanczos,{zoompan},{box_chain}subtitles='{escaped_sub_path}'[outv]"

    ffmpeg = get_ffmpeg_path()
    cmd = [
        ffmpeg, "-y",
        "-loop", "1",
        "-i", str(spec.image_path),
        "-i", str(spec.audio_path),
        "-filter_complex", filter_complex,
        "-map", "[outv]",
        "-map", "1:a",
        "-c:v", "libx264",
        # Higher visual quality: crf 18 is near-visually-lossless (was 22, which
        # softened the medium-quality art), preset medium encodes more efficiently.
        "-preset", "medium",
        "-crf", "18",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "44100",
        "-t", str(duration),
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        "-shortest",
        str(output_path),
    ]

    return cmd


# ═══════════════════════════════════════════════════════════════
# Concat & Transition builders
# ═══════════════════════════════════════════════════════════════

def build_concat_cmd(
    scene_videos: list[Path],
    concat_list_path: Path,
    output_path: Path,
) -> list[str]:
    """
    Build FFmpeg concat command to join all scene videos into one (simple fallback).
    """
    with open(concat_list_path, "w", encoding="utf-8") as f:
        for video_path in scene_videos:
            safe_path = str(video_path.resolve()).replace("\\", "/")
            f.write(f"file '{safe_path}'\n")

    ffmpeg = get_ffmpeg_path()
    cmd = [
        ffmpeg, "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(concat_list_path),
        "-c:v", "libx264",
        # Higher visual quality: crf 18 is near-visually-lossless (was 22, which
        # softened the medium-quality art), preset medium encodes more efficiently.
        "-preset", "medium",
        "-crf", "18",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "44100",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(output_path),
    ]

    return cmd


def build_crossfade_concat_cmd(
    scene_videos: list[Path],
    output_path: Path,
    crossfade_duration: float = 1.5,
) -> list[str]:
    """
    Build FFmpeg command to concatenate scene videos with crossfade transitions.
    Uses xfade and acrossfade filters for smooth professional video/audio blending.
    """
    if len(scene_videos) < 2:
        ffmpeg = get_ffmpeg_path()
        return [ffmpeg, "-y", "-i", str(scene_videos[0]), "-c", "copy", str(output_path)]

    ffmpeg = get_ffmpeg_path()
    
    # 1. Probe the durations of each scene video clip
    durations = [get_video_duration(v) for v in scene_videos]
    
    # Safety: ensure crossfade_duration is not longer than any video duration minus a buffer
    safe_crossfade = crossfade_duration
    for dur in durations:
        if dur <= safe_crossfade + 0.2:
            safe_crossfade = max(0.1, dur - 0.3)
            
    logger.info(f"Using safe_crossfade duration: {safe_crossfade:.3f}s (requested: {crossfade_duration:.3f}s)")
    
    # 2. Build inputs
    cmd = [ffmpeg, "-y"]
    for v in scene_videos:
        cmd.extend(["-i", str(v)])
        
    # 3. Build filter graph
    video_filters = []
    current_out = "[0:v]"
    current_offset = 0.0
    
    for i in range(1, len(scene_videos)):
        # Calculate cumulative offset for the transition start point
        current_offset += durations[i - 1] - safe_crossfade
        next_out = f"[v{i}]" if i < len(scene_videos) - 1 else "[outv]"
        video_filters.append(
            f"{current_out}[{i}:v]xfade=transition=fade"
            f":duration={safe_crossfade:.3f}:offset={current_offset:.3f}{next_out}"
        )
        current_out = f"[v{i}]"
        
    # Audio crossfades
    audio_filters = []
    current_out_a = "[0:a]"
    for i in range(1, len(scene_videos)):
        next_out_a = f"[a{i}]" if i < len(scene_videos) - 1 else "[outa]"
        audio_filters.append(
            f"{current_out_a}[{i}:a]acrossfade=d={safe_crossfade:.3f}"
            f":c1=tri:c2=tri{next_out_a}"
        )
        current_out_a = f"[a{i}]"
        
    filter_complex = ";".join(video_filters + audio_filters)
    
    cmd.extend([
        "-filter_complex", filter_complex,
        "-map", "[outv]",
        "-map", "[outa]",
        "-c:v", "libx264",
        # Higher visual quality: crf 18 is near-visually-lossless (was 22, which
        # softened the medium-quality art), preset medium encodes more efficiently.
        "-preset", "medium",
        "-crf", "18",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "44100",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(output_path)
    ])
    
    return cmd


async def append_silence_to_audio(audio_path: Path, silence_duration: float) -> None:
    """Append a specified duration of silence to the end of an audio file."""
    import subprocess
    import tempfile
    import asyncio
    import shutil

    ffmpeg = get_ffmpeg_path()
    temp_out = audio_path.parent / f"temp_pause_{audio_path.name}"
    
    # We delay/append silence using anullsrc filter complex with format matching
    cmd = [
        ffmpeg, "-y",
        "-i", str(audio_path),
        "-f", "lavfi", "-t", f"{silence_duration:.3f}", "-i", "anullsrc=r=44100:cl=stereo",
        "-filter_complex", "[0:a]aresample=async=1[a0];[1:a]aresample=async=1[a1];[a0][a1]concat=n=2:v=0:a=1",
        "-c:a", "libmp3lame" if audio_path.suffix.lower() == ".mp3" else "pcm_s16le",
        "-b:a", "128k",
        str(temp_out)
    ]
    
    def _sync_run():
        return subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    res = await asyncio.to_thread(_sync_run)
    
    if res.returncode != 0:
        err_msg = res.stderr.decode("utf-8", errors="replace")
        logger.error(f"Failed to append silence to audio: {err_msg}")
        raise RuntimeError(f"FFmpeg append silence failed: {err_msg[-200:]}")
        
    shutil.move(str(temp_out), str(audio_path))


async def trim_trailing_silence_from_audio(audio_path: Path) -> None:
    """Remove silence from the end of an audio file."""
    import subprocess
    import asyncio
    import shutil

    ffmpeg = get_ffmpeg_path()
    temp_out = audio_path.parent / f"temp_trim_{audio_path.name}"
    
    # areverse -> silenceremove (now at the start) -> areverse (flip back)
    cmd = [
        ffmpeg, "-y",
        "-i", str(audio_path),
        "-af", "areverse,silenceremove=start_periods=1:start_duration=0:start_threshold=-50dB,areverse",
        "-c:a", "libmp3lame" if audio_path.suffix.lower() == ".mp3" else "pcm_s16le",
        "-b:a", "128k",
        str(temp_out)
    ]
    
    def _sync_run():
        return subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    res = await asyncio.to_thread(_sync_run)
    
    if res.returncode == 0 and temp_out.exists():
        # Avoid corruption if the trimmed file is empty (e.g. 100% digital silence in tests)
        trimmed_duration = 0.0
        try:
            from mutagen.mp3 import MP3
            audio = MP3(temp_out)
            trimmed_duration = audio.info.length
        except Exception:
            try:
                from mutagen import File
                audio = File(temp_out)
                if audio is not None and hasattr(audio, "info") and hasattr(audio.info, "length"):
                    trimmed_duration = audio.info.length
            except Exception:
                pass
        
        if trimmed_duration < 0.1:
            logger.warning(f"Trimmed audio is too short ({trimmed_duration:.2f}s) — skipping trim to prevent corruption.")
            temp_out.unlink(missing_ok=True)
        else:
            shutil.move(str(temp_out), str(audio_path))
    else:
        err_msg = res.stderr.decode("utf-8", errors="replace") if res.stderr else "Unknown error"
        logger.error(f"Failed to trim trailing silence: {err_msg}")


async def pad_audio_with_silence(audio_path: Path, pre_duration: float, post_duration: float) -> None:
    """Pad audio with silence at both the beginning and the end."""
    import subprocess
    import asyncio
    import shutil

    ffmpeg = get_ffmpeg_path()
    temp_out = audio_path.parent / f"temp_pad_{audio_path.name}"
    
    # We construct a filter complex to concat:
    # 1. pre_duration silence
    # 2. original audio
    # 3. post_duration silence
    cmd = [
        ffmpeg, "-y",
        "-i", str(audio_path),
        "-f", "lavfi", "-t", f"{pre_duration:.3f}", "-i", "anullsrc=r=44100:cl=stereo",
        "-f", "lavfi", "-t", f"{post_duration:.3f}", "-i", "anullsrc=r=44100:cl=stereo",
        "-filter_complex", "[1:a]aresample=async=1[a_pre];[0:a]aresample=async=1[a_orig];[2:a]aresample=async=1[a_post];[a_pre][a_orig][a_post]concat=n=3:v=0:a=1",
        "-c:a", "libmp3lame" if audio_path.suffix.lower() == ".mp3" else "pcm_s16le",
        "-b:a", "128k",
        str(temp_out)
    ]
    
    def _sync_run():
        return subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    res = await asyncio.to_thread(_sync_run)
    
    if res.returncode != 0:
        err_msg = res.stderr.decode("utf-8", errors="replace")
        logger.error(f"Failed to pad audio with silence: {err_msg}")
        raise RuntimeError(f"FFmpeg pad audio with silence failed: {err_msg[-200:]}")
        
    shutil.move(str(temp_out), str(audio_path))


async def change_audio_speed(audio_path: Path, speed_factor: float) -> None:
    """Change the speed of an audio file in-place using FFmpeg atempo filter."""
    import subprocess
    import asyncio
    import shutil

    ffmpeg = get_ffmpeg_path()
    temp_out = audio_path.parent / f"temp_speed_{audio_path.name}"
    
    cmd = [
        ffmpeg, "-y",
        "-i", str(audio_path),
        "-filter:a", f"atempo={speed_factor}",
        "-c:a", "libmp3lame" if audio_path.suffix.lower() == ".mp3" else "pcm_s16le",
        "-b:a", "128k",
        str(temp_out)
    ]
    
    def _sync_run():
        return subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    res = await asyncio.to_thread(_sync_run)
    
    if res.returncode != 0:
        err_msg = res.stderr.decode("utf-8", errors="replace")
        logger.error(f"Failed to change audio speed: {err_msg}")
        raise RuntimeError(f"FFmpeg speed change failed: {err_msg[-200:]}")
        
    shutil.move(str(temp_out), str(audio_path))


async def mix_bgm_to_video(
    video_path: Path,
    bgm_path: Path,
    output_path: Path,
    bgm_volume: float = 0.27,
    hook_duration: float | None = None,
) -> None:
    """
    Mix a background music track into a video.
    The BGM is looped indefinitely and mixed with the video's original audio.
    It uses fast video stream copy (-c:v copy) to preserve full video quality.
    """
    import subprocess
    import asyncio
    import shutil

    ffmpeg = get_ffmpeg_path()
    
    # We use amix to blend:
    # 0:a is the video's narration track (kept at full volume)
    # 1:a is the background music (lowered volume)
    # duration=first terminates when the video narration ends.
    # We loop the BGM (-stream_loop -1) to handle shorter files.
    # Multiply volume by 2 to compensate for amix dividing by 2 (number of inputs)
    normal_vol = bgm_volume * 2
    if hook_duration and hook_duration > 0:
        hook_vol = normal_vol * 0.30  # Reduce BGM volume to 30% during the hook
        bgm_filter = f"[1:a]volume='if(lt(t,{hook_duration:.3f}), {hook_vol:.4f}, {normal_vol:.4f})':eval=frame[bgm]"
    else:
        bgm_filter = f"[1:a]volume={normal_vol:.3f}[bgm]"

    cmd = [
        ffmpeg, "-y",
        "-i", str(video_path),
        "-stream_loop", "-1",
        "-i", str(bgm_path),
        "-filter_complex", f"[0:a]volume=2.0[nar];{bgm_filter};[nar][bgm]amix=inputs=2:duration=first:dropout_transition=0[a]",
        "-map", "0:v",
        "-map", "[a]",
        "-c:v", "copy",
        "-c:a", "aac",
        "-b:a", "192k",
        "-shortest",
        str(output_path)
    ]
    
    if hook_duration and hook_duration > 0:
        logger.info(f"Mixing BGM {bgm_path.name} with hook volume attenuation (hook: {hook_duration:.2f}s at {bgm_volume * 0.3:.3f}, then {bgm_volume}) into video {video_path.name}...")
    else:
        logger.info(f"Mixing BGM {bgm_path.name} (volume: {bgm_volume}) into video {video_path.name}...")

    def _sync_run():
        return subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    res = await asyncio.to_thread(_sync_run)
    
    if res.returncode != 0:
        err_msg = res.stderr.decode("utf-8", errors="replace")
        logger.error(f"FFmpeg BGM mixing failed: {err_msg}")
        raise RuntimeError(f"FFmpeg BGM mix failed: {err_msg[-200:]}")
        
    logger.info(f"BGM mixing completed successfully for {output_path.name}")
