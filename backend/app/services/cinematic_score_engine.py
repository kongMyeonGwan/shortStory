"""Cinematic scene and movie scoring for Director Layer."""
from __future__ import annotations

from statistics import mean
from typing import Any


SCORE_DIMENSIONS = [
    "composition_score",
    "lighting_score",
    "emotion_score",
    "visual_storytelling_score",
    "character_score",
    "symbolism_score",
    "continuity_score",
]


def _clamp(value: float | int) -> int:
    return max(0, min(100, int(round(float(value)))))


def _results_by_scene(report: dict[str, Any] | None) -> dict[int, dict[str, Any]]:
    if not isinstance(report, dict):
        return {}
    return {
        int(result.get("scene_number", 0)): result
        for result in report.get("results", report.get("scene_results", []))
        if isinstance(result, dict) and int(result.get("scene_number", 0) or 0) > 0
    }


def _issues_by_scene(report: dict[str, Any] | None) -> dict[int, list[dict[str, Any]]]:
    by_scene: dict[int, list[dict[str, Any]]] = {}
    if not isinstance(report, dict):
        return by_scene
    for issue in report.get("issues", []) or []:
        if not isinstance(issue, dict):
            continue
        scene_number = int(issue.get("scene_number", 0) or 0)
        if scene_number:
            by_scene.setdefault(scene_number, []).append(issue)
    return by_scene


def _deduct(base: int, issues: list[dict[str, Any]], points: int = 10) -> int:
    return _clamp(base - len(issues) * points)


def _weakest(scene_scores: list[dict[str, Any]], count: int = 3) -> list[dict[str, Any]]:
    return [
        {
            "scene_number": row["scene_number"],
            "overall_scene_score": row["overall_scene_score"],
            "weak_dimensions": row.get("weak_dimensions", []),
            "reason": row.get("reason", ""),
        }
        for row in sorted(scene_scores, key=lambda item: item.get("overall_scene_score", 0))[:count]
    ]


def build_cinematic_score_report(
    scene_state_ledger: list[dict[str, Any]],
    image_vision_qa_report: dict[str, Any] | None = None,
    director_composition_qa_report: dict[str, Any] | None = None,
    visual_style_drift_report: dict[str, Any] | None = None,
    scene_transition_qa_report: dict[str, Any] | None = None,
    emotion_qa_report: dict[str, Any] | None = None,
    symbol_visual_consistency_report: dict[str, Any] | None = None,
    character_consistency_qa_report: dict[str, Any] | None = None,
    scene_importance_report: dict[str, Any] | None = None,
    scene_diversity_report: dict[str, Any] | None = None,
    visual_coverage_report: dict[str, Any] | None = None,
    story_density_report: dict[str, Any] | None = None,
    scene_purpose_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Score every scene like a director, using existing QA and vision observations."""
    vision = _results_by_scene(image_vision_qa_report)
    composition = _results_by_scene(director_composition_qa_report)
    importance = _results_by_scene(scene_importance_report)
    style_issues = _issues_by_scene(visual_style_drift_report)
    transition_issues = _issues_by_scene(scene_transition_qa_report)
    symbol_issues = _issues_by_scene(symbol_visual_consistency_report)
    character_issues = _issues_by_scene(character_consistency_qa_report)
    composition_issues = _issues_by_scene(director_composition_qa_report)

    emotion_fail_penalty = 8 if isinstance(emotion_qa_report, dict) and emotion_qa_report.get("status") == "FAIL" else 0
    scene_scores: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []

    for row in scene_state_ledger:
        scene_number = int(row.get("scene_number", 0) or 0)
        observed = vision.get(scene_number, {}).get("observed_state", {}) if scene_number in vision else {}
        comp_result = composition.get(scene_number, {})
        imp = importance.get(scene_number, {})
        importance_weight = max(1, int(imp.get("star_rating", 1) or 1))

        composition_score = _clamp(observed.get("composition_quality_score", 92) if observed else 92)
        if observed.get("focus_confusion") is True:
            composition_score -= 15
        composition_score = _deduct(composition_score, composition_issues.get(scene_number, []), 8)

        lighting_score = 92
        if observed.get("lighting_style_observed") in (None, ""):
            lighting_score -= 2
        lighting_score = _deduct(lighting_score, [i for i in style_issues.get(scene_number, []) if "lighting" in str(i.get("rule_id", ""))], 10)

        emotion_score = _clamp(94 - emotion_fail_penalty)
        if observed.get("emotional_bond_visible") is False:
            emotion_score -= 12
        emotion_score = _clamp(emotion_score)

        visual_storytelling_score = 94
        if observed.get("transfer_action_clear") is False:
            visual_storytelling_score -= 18
        if observed.get("primary_subject_clear") is False:
            visual_storytelling_score -= 12
        visual_storytelling_score = _deduct(visual_storytelling_score, composition_issues.get(scene_number, []), 5)

        character_score = _deduct(96, character_issues.get(scene_number, []), 12)
        if observed.get("characters_appear_unrelated") is True:
            character_score -= 10
        character_score = _clamp(character_score)

        symbolism_score = _deduct(95, symbol_issues.get(scene_number, []), 12)
        if row.get("state", {}).get("symbol_state") and not symbol_issues.get(scene_number):
            symbolism_score = max(symbolism_score, 94)

        continuity_score = _deduct(98, transition_issues.get(scene_number, []), 15)
        if vision.get(scene_number, {}).get("status") == "FAIL":
            continuity_score -= 10
        continuity_score = _clamp(continuity_score)

        scores = {
            "composition_score": _clamp(composition_score),
            "lighting_score": _clamp(lighting_score),
            "emotion_score": _clamp(emotion_score),
            "visual_storytelling_score": _clamp(visual_storytelling_score),
            "character_score": _clamp(character_score),
            "symbolism_score": _clamp(symbolism_score),
            "continuity_score": _clamp(continuity_score),
        }
        overall = _clamp(mean(scores.values()))
        weak_dimensions = [key for key, value in scores.items() if value < 85]
        result = {
            "scene_number": scene_number,
            "scene_id": row.get("scene_id", f"scene_{scene_number:02d}"),
            **scores,
            "overall_scene_score": overall,
            "importance_weight": importance_weight,
            "weak_dimensions": weak_dimensions,
            "reason": "Low score dimensions: " + ", ".join(weak_dimensions) if weak_dimensions else "Strong cinematic scene",
        }
        if overall < 70 or any(value < 50 for value in scores.values()):
            issues.append({"status": "FAIL", "scene_number": scene_number, "rule_id": "cinematic_scene_score_too_low", "reason": "Scene score or a critical score dimension is below director hard floor", "observed": {"overall_scene_score": overall, "scores": scores}})
        elif overall < 90:
            warnings.append({"status": "WARN", "scene_number": scene_number, "rule_id": "cinematic_scene_score_below_target", "reason": "Scene score is below 90 target", "observed": overall})
        scene_scores.append(result)

    if scene_scores:
        dimension_averages = {dimension: _clamp(mean(row[dimension] for row in scene_scores)) for dimension in SCORE_DIMENSIONS}
        movie_overall_score = _clamp(mean(row["overall_scene_score"] for row in scene_scores))
    else:
        dimension_averages = {dimension: 0 for dimension in SCORE_DIMENSIONS}
        movie_overall_score = 0
        issues.append({"status": "FAIL", "rule_id": "cinematic_score_no_scenes", "reason": "No scenes were available for scoring"})

    if movie_overall_score < 70:
        issues.append({"status": "FAIL", "rule_id": "movie_overall_score_too_low", "reason": "Movie overall score is below director hard floor", "observed": movie_overall_score})
    elif movie_overall_score < 90:
        warnings.append({"status": "WARN", "rule_id": "movie_overall_score_below_target", "reason": "Movie overall score is below 90 target", "observed": movie_overall_score})

    return {
        "status": "FAIL" if issues else "PASS",
        "score_scale": "0-100",
        "scene_results": scene_scores,
        "movie_overall_score": movie_overall_score,
        "dimension_averages": dimension_averages,
        "weakest_scenes": _weakest(scene_scores),
        "strongest_scenes": list(reversed(_weakest(list(reversed(sorted(scene_scores, key=lambda item: item.get("overall_scene_score", 0)))), count=3))),
        "warnings": warnings,
        "issues": issues,
        "summary": {"total_scenes": len(scene_scores), "movie_overall_score": movie_overall_score},
    }
