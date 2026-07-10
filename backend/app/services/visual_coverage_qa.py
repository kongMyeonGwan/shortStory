"""Visual Coverage QA — whole-video balance for characters, objects, camera, color, composition."""
from __future__ import annotations

from collections import Counter
from typing import Any

from app.models import Script


def _issue(rule_id: str, reason: str, expected: Any = None, observed: Any = None) -> dict[str, Any]:
    return {"status": "FAIL", "rule_id": rule_id, "reason": reason, "expected": expected, "observed": observed}


def _vision_states(report: dict[str, Any] | None) -> list[dict[str, Any]]:
    return [row.get("observed_state", {}) for row in (report or {}).get("results", []) or [] if isinstance(row, dict)]


def _shot_rows(report: dict[str, Any] | None) -> list[dict[str, Any]]:
    return [row for row in (report or {}).get("scene_results", []) or [] if isinstance(row, dict)]


def _dominant(counter: Counter[str], total: int) -> tuple[str | None, float]:
    if not counter or total <= 0:
        return None, 0.0
    value, count = counter.most_common(1)[0]
    return value, count / total


def build_visual_coverage_report(
    script: Script,
    story_blueprint: dict[str, Any],
    image_vision_qa_report: dict[str, Any] | None = None,
    shot_plan_report: dict[str, Any] | None = None,
    scene_diversity_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Check whole-story visual coverage and imbalance."""
    states = _vision_states(image_vision_qa_report)
    shots = _shot_rows(shot_plan_report)
    total = max(len(script.scenes), len(states), 1)
    character_counter: Counter[str] = Counter()
    object_counter: Counter[str] = Counter()
    background_counter: Counter[str] = Counter()
    camera_counter: Counter[str] = Counter()
    color_counter: Counter[str] = Counter()
    composition_counter: Counter[str] = Counter()

    for state in states:
        subject = state.get("dominant_character_observed") or state.get("primary_subject_observed")
        if subject:
            character_counter[str(subject)] += 1
        important_objects = (state.get("important_objects", {}) or {}) if isinstance(state.get("important_objects"), dict) else {}
        for obj, obj_state in important_objects.items():
            if isinstance(obj_state, dict) and obj_state.get("visible") is False:
                continue
            object_counter[str(obj)] += 1
        if state.get("left_sapphire_visible") is True:
            object_counter["left_sapphire"] += 1
        if state.get("right_sapphire_visible") is True:
            object_counter["right_sapphire"] += 1
        if (state.get("gold_leaf_visible_percent") or 0) > 0:
            object_counter["gold_leaf"] += 1
        if state.get("lead_exposed_visible") is True:
            object_counter["lead_heart"] += 1
        if state.get("background_type_observed") or state.get("location_observed"):
            background_counter[str(state.get("background_type_observed") or state.get("location_observed"))] += 1
        if state.get("camera_direction_observed"):
            camera_counter[str(state.get("camera_direction_observed"))] += 1
        if state.get("dominant_color_observed") or state.get("color_grading_observed"):
            color_counter[str(state.get("dominant_color_observed") or state.get("color_grading_observed"))] += 1
        if state.get("composition_type_observed"):
            composition_counter[str(state.get("composition_type_observed"))] += 1
    if image_vision_qa_report is None:
        for shot in shots:
            if shot.get("planned_shot_type"):
                camera_counter[str(shot.get("planned_shot_type"))] += 1
            if shot.get("required_focus"):
                composition_counter[str(shot.get("required_focus"))] += 1

    issues: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    if total >= 10:
        for rule_id, label, counter, threshold in [
            ("character_visual_overconcentration", "character/subject", character_counter, 0.65),
            ("camera_visual_overconcentration", "camera", camera_counter, 0.65),
            ("background_visual_overconcentration", "background", background_counter, 0.75),
            ("color_visual_overconcentration", "color", color_counter, 0.80),
            ("composition_visual_overconcentration", "composition", composition_counter, 0.75),
        ]:
            value, ratio = _dominant(counter, total)
            if value and ratio > threshold:
                warning = _issue(rule_id, f"{label} coverage is over-concentrated across the video", f"<={threshold:.0%}", {"value": value, "ratio": round(ratio, 3), "counts": dict(counter)})
                warning["status"] = "WARN"
                warnings.append(warning)

    required_objects = {str(item) for beat in story_blueprint.get("beats", []) or [] if isinstance(beat, dict) for item in (beat.get("required_objects", []) or [])}
    missing_objects = sorted(obj for obj in required_objects if obj and obj not in object_counter)
    if missing_objects:
        issues.append(_issue("required_object_visual_coverage_missing", "Required story objects were never observed visually", "all required objects covered", missing_objects))

    if scene_diversity_report and scene_diversity_report.get("status") == "FAIL":
        issues.append(_issue("scene_diversity_qa_failed", "Scene diversity failures reduce whole-video visual coverage", "scene diversity PASS", scene_diversity_report.get("issues", [])))

    coverage = {
        "character_coverage": dict(character_counter),
        "object_coverage": dict(object_counter),
        "background_coverage": dict(background_counter),
        "camera_coverage": dict(camera_counter),
        "color_coverage": dict(color_counter),
        "composition_coverage": dict(composition_counter),
    }
    return {"status": "FAIL" if issues else "PASS", "coverage": coverage, "issues": issues, "warnings": warnings, "summary": {"total_scenes": len(script.scenes), "issue_count": len(issues), "warning_count": len(warnings)}}
