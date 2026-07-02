"""Subtitle layout preview helpers used before full video rendering."""
from __future__ import annotations

from app.utils.ffmpeg_helpers import (
    build_subtitle_render_plan,
    calculate_subtitle_margin_v,
    calculate_subtitle_safe_width,
)
from app.utils.subtitle_text import visible_len
SHORTS_RIGHT_RESERVED_PX = 180
SHORTS_BOTTOM_RESERVED_PX = 320


def _split_ass_lines(wrapped_text: str) -> list[str]:
    return [wrapped_text] if wrapped_text else []


def _estimate_cjk_line_width(line: str, font_size: int) -> int:
    estimated_cjk_char_width = int(font_size * 0.92) + 4 + 3
    return int(visible_len(line) * estimated_cjk_char_width)


def _build_shorts_safe_area(
    width: int,
    height: int,
    margin_l: int,
    margin_r: int,
    target_y: int,
) -> dict:
    effective_safe_width_px = max(1, width - margin_l - margin_r - SHORTS_RIGHT_RESERVED_PX)
    bottom_safe_y = height - SHORTS_BOTTOM_RESERVED_PX
    return {
        "right_reserved_px": SHORTS_RIGHT_RESERVED_PX,
        "bottom_reserved_px": SHORTS_BOTTOM_RESERVED_PX,
        "effective_safe_width_px": effective_safe_width_px,
        "bottom_safe_y": bottom_safe_y,
        "target_y_safe": target_y <= bottom_safe_y,
    }


def build_subtitle_preview(
    text: str,
    width: int = 1080,
    height: int = 1920,
    font_size: int | None = None,
    subtitle_y_ratio: float = 0.75,
    safe_width_ratio: float = 0.84,
    margin_l: int = 100,
    margin_r: int = 100,
) -> dict:
    safe_width_px = calculate_subtitle_safe_width(
        video_width=width,
        safe_width_ratio=safe_width_ratio,
        margin_l=margin_l,
        margin_r=margin_r,
    )
    render_plan = build_subtitle_render_plan(text, safe_width=safe_width_px)
    wrapped = render_plan["wrapped"]
    lines = render_plan["lines"]
    render_font_size = render_plan["font_size"]

    estimated_line_widths = [_estimate_cjk_line_width(line, render_font_size) for line in lines]
    estimated_width_px = max(estimated_line_widths) if estimated_line_widths else 0
    usage_percent = round((estimated_width_px / safe_width_px) * 100, 1) if safe_width_px else 0.0
    overflow = estimated_width_px > safe_width_px or len(lines) > 1
    warning = "UPSTREAM_SPLIT_RECOMMENDED" if overflow else None
    margin_v = calculate_subtitle_margin_v(height=height, subtitle_y_ratio=subtitle_y_ratio)
    target_y = int(height * subtitle_y_ratio)
    ass_text = render_plan["ass_text"]

    return {
        "input": text,
        "wrapped": wrapped,
        "lines": lines,
        "line_count": len(lines),
        "font_size": render_font_size,
        "requested_font_size": font_size,
        "estimated_width_px": estimated_width_px,
        "estimated_line_widths": estimated_line_widths,
        "safe_width_px": safe_width_px,
        "usage_percent": usage_percent,
        "overflow": overflow,
        "warning": warning,
        "subtitle_y_ratio": subtitle_y_ratio,
        "target_y": target_y,
        "margin_v": margin_v,
        "ass_text": ass_text,
        "shorts_safe_area": _build_shorts_safe_area(
            width=width,
            height=height,
            margin_l=margin_l,
            margin_r=margin_r,
            target_y=target_y,
        ),
    }
