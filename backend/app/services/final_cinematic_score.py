"""Final Cinematic Score — fused post-render director grade."""
from __future__ import annotations

from statistics import mean
from typing import Any

from app.models import Script


DIMENSIONS = ["story", "emotion", "image", "continuity", "character", "camera", "subtitle", "audio", "theme", "meaning"]


def _clamp(value: float | int) -> int:
    return max(0, min(100, int(round(float(value)))))


def _score_from_report(report: dict[str, Any] | None, base: int = 96, fail_penalty: int = 25, issue_penalty: int = 5) -> int:
    if not isinstance(report, dict):
        return base
    score = base
    if report.get("status") == "FAIL" or report.get("sheets_status") == "FAIL":
        score -= fail_penalty
    score -= len(report.get("issues", []) or []) * issue_penalty
    return _clamp(score)


def build_final_cinematic_score_report(
    reports: dict[str, dict[str, Any]],
    script: Script | None = None,
    audio_results: list[dict[str, Any]] | None = None,
    subtitles: list[Any] | None = None,
    threshold: int = 90,
    capabilities: dict[str, bool] | None = None,
) -> dict[str, Any]:
    """Fuse all major Story/Director/Render dimensions into one 0-100 grade."""
    cinematic = reports.get("cinematic_score") or reports.get("score_report") or {}
    movie_base = int(cinematic.get("movie_overall_score", 94) or 94) if isinstance(cinematic, dict) else 94
    capability_set = set(capabilities) if capabilities else set()
    dimension_scores = {
        "story": _score_from_report(reports.get("final_story_qa"), 96),
        "emotion": _score_from_report(reports.get("emotion_qa"), 95),
        "image": _clamp(mean([movie_base, _score_from_report(reports.get("image_story_alignment"), 95), _score_from_report(reports.get("visual_coverage"), 95)])),
        "continuity": _clamp(mean([_score_from_report(reports.get("story_continuity"), 96), _score_from_report(reports.get("state_drift"), 96), _score_from_report(reports.get("scene_transition"), 96)])),
        "character": _score_from_report(reports.get("character_consistency"), 95),
        "camera": _clamp(mean([_score_from_report(reports.get("shot_plan"), 94), _score_from_report(reports.get("director_composition"), 94), _score_from_report(reports.get("scene_diversity"), 94)])),
        "subtitle": _score_from_report(reports.get("subtitle_qa"), 98),
        "audio": 96 if audio_results else 92,
        "theme": _clamp(mean([_score_from_report(reports.get("theme_drift"), 95), _score_from_report(reports.get("symbol_visual_consistency"), 95)])),
        "meaning": _score_from_report(reports.get("meaning_qa"), 96),
    }
    final_score = _clamp(mean(dimension_scores.values()))
    if isinstance(cinematic, dict) and "movie_overall_score" in cinematic:
        final_score = min(final_score, movie_base)
    issues: list[dict[str, Any]] = []
    for name, report in reports.items():
        if not isinstance(report, dict):
            continue
        # Skip reports from QA gates disabled by story profile capabilities
        qa_name = name.rstrip("_report") if name.endswith("_report") else name
        if capabilities and not capabilities.get(qa_name, False):
            continue
        if report.get("status") == "FAIL" or report.get("sheets_status") == "FAIL":
            issues.append({"status": "FAIL", "rule_id": f"{name}_failed", "reason": f"Linked report {name} failed", "issues": report.get("issues", [])})
    if final_score < threshold:
        issues.append({"status": "FAIL", "rule_id": "final_score_below_threshold", "reason": "Final cinematic score is below required threshold", "expected": threshold, "observed": final_score})
    weakest = sorted(dimension_scores, key=lambda key: dimension_scores[key])[:3]
    return {
        "status": "FAIL" if issues else "PASS",
        "final_score": final_score,
        "threshold": threshold,
        "repair_required": bool(issues),
        "dimension_scores": dimension_scores,
        "weakest_dimensions": weakest,
        "repair_triggers": [issue.get("rule_id") for issue in issues],
        "linked_report_statuses": {name: report.get("status", report.get("sheets_status")) for name, report in reports.items() if isinstance(report, dict)},
        "issues": issues,
        "summary": {"total_dimensions": len(DIMENSIONS), "final_score": final_score},
    }
