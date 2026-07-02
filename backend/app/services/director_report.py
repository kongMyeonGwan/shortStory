"""Final human-readable movie director report."""
from __future__ import annotations

from typing import Any


def _avg(report: dict[str, Any] | None, key: str, default: int = 100) -> int:
    value = (report or {}).get("dimension_averages", {}).get(key, default)
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


def build_director_report(
    score_report: dict[str, Any],
    scene_importance_report: dict[str, Any] | None = None,
    shot_plan_report: dict[str, Any] | None = None,
    emotion_curve_report: dict[str, Any] | None = None,
    narrative_pacing_report: dict[str, Any] | None = None,
    visual_memory_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    movie_score = {
        "story": _avg(score_report, "visual_storytelling_score"),
        "emotion": _avg(score_report, "emotion_score"),
        "composition": _avg(score_report, "composition_score"),
        "lighting": _avg(score_report, "lighting_score"),
        "continuity": _avg(score_report, "continuity_score"),
        "character": _avg(score_report, "character_score"),
        "symbolism": _avg(score_report, "symbolism_score"),
        "overall": int(score_report.get("movie_overall_score", 0) or 0),
    }
    weakest = []
    for row in score_report.get("weakest_scenes", [])[:3]:
        weak_dimensions = row.get("weak_dimensions", [])
        weakest.append({
            "scene_number": row.get("scene_number"),
            "overall_scene_score": row.get("overall_scene_score"),
            "why_low": row.get("reason") or "Lower than neighboring scenes",
            "improvement_suggestion": "Improve " + ", ".join(weak_dimensions) if weak_dimensions else "Increase clarity, focus, and emotional staging",
        })
    linked_reports = {
        "score_report_status": score_report.get("status"),
        "scene_importance_status": (scene_importance_report or {}).get("status"),
        "shot_plan_status": (shot_plan_report or {}).get("status"),
        "emotion_curve_status": (emotion_curve_report or {}).get("status"),
        "narrative_pacing_status": (narrative_pacing_report or {}).get("status"),
        "visual_memory_status": (visual_memory_report or {}).get("status"),
    }
    issues = []
    for name, report in (("score", score_report), ("shot_plan", shot_plan_report), ("emotion_curve", emotion_curve_report), ("narrative_pacing", narrative_pacing_report), ("visual_memory", visual_memory_report)):
        if report and report.get("status") == "FAIL":
            issues.append({"status": "FAIL", "rule_id": f"director_report_linked_{name}_failed", "reason": f"Linked director report failed: {name}", "issues": report.get("issues", [])})
    return {
        "status": "FAIL" if issues else "PASS",
        "movie_score": movie_score,
        "weakest_scenes_top3": weakest,
        "director_summary": f"Movie Overall Score {movie_score['overall']}/100",
        "linked_reports": linked_reports,
        "issues": issues,
        "summary": {"overall": movie_score["overall"], "weak_scene_count": len(weakest)},
    }
