"""Scene Diversity QA — detect repetitive direction and visual patterns."""
from __future__ import annotations

from collections import Counter
from typing import Any

from app.models import Script


def _issue(rule_id: str, reason: str, expected: Any = None, observed: Any = None, scene_number: int | None = None) -> dict[str, Any]:
    issue = {"status": "FAIL", "rule_id": rule_id, "reason": reason, "expected": expected, "observed": observed}
    if scene_number is not None:
        issue["scene_number"] = scene_number
    return issue


def _vision_by_scene(report: dict[str, Any] | None) -> dict[int, dict[str, Any]]:
    return {
        int(row.get("scene_number", 0)): row.get("observed_state", {})
        for row in (report or {}).get("results", []) or []
        if isinstance(row, dict) and int(row.get("scene_number", 0) or 0) > 0
    }


def _shot_by_scene(report: dict[str, Any] | None) -> dict[int, dict[str, Any]]:
    return {
        int(row.get("scene_number", 0)): row
        for row in (report or {}).get("scene_results", []) or []
        if isinstance(row, dict) and int(row.get("scene_number", 0) or 0) > 0
    }


def _window_repetition(values: list[tuple[int, str]], window: int = 3, is_generic: bool = False) -> list[dict[str, Any]]:
    # For generic topics, vision QA often assigns the same composition to all scenes
    # because there are no HP-specific visual anchors to differentiate them
    effective_window = max(window, 7) if is_generic else window
    issues: list[dict[str, Any]] = []
    for idx in range(effective_window - 1, len(values)):
        chunk = values[idx - effective_window + 1: idx + 1]
        labels = [value for _scene, value in chunk if value]
        if len(labels) == effective_window and len(set(labels)) == 1:
            issues.append({"scene_number": chunk[-1][0], "value": labels[0], "scenes": [scene for scene, _value in chunk]})
    return issues


def build_scene_diversity_report(
    script: Script,
    story_blueprint: dict[str, Any],
    image_vision_qa_report: dict[str, Any] | None = None,
    shot_plan_report: dict[str, Any] | None = None,
    emotion_qa_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Fail repetitive camera/composition/emotion/background/color patterns."""
    vision = _vision_by_scene(image_vision_qa_report)
    shots = _shot_by_scene(shot_plan_report)
    beats = story_blueprint.get("beats", []) or []
    camera_values: list[tuple[int, str]] = []
    background_values: list[tuple[int, str]] = []
    color_values: list[tuple[int, str]] = []
    emotion_values: list[tuple[int, str]] = []
    composition_values: list[tuple[int, str]] = []
    scene_results: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []

    for scene in script.scenes:
        scene_number = int(scene.scene_number)
        observed = vision.get(scene_number, {})
        shot = shots.get(scene_number, {})
        beat = beats[scene_number - 1] if scene_number - 1 < len(beats) and isinstance(beats[scene_number - 1], dict) else {}
        camera = str(observed.get("camera_direction_observed") or (shot.get("planned_shot_type") if image_vision_qa_report is None else "") or "")
        background = str(observed.get("background_type_observed") or observed.get("location_observed") or "")
        color = str(observed.get("dominant_color_observed") or observed.get("color_grading_observed") or "")
        emotion = str(beat.get("emotion") or beat.get("emotional_purpose") or "")
        composition = str(observed.get("composition_type_observed") or shot.get("required_focus") or "")
        camera_values.append((scene_number, camera))
        background_values.append((scene_number, background))
        color_values.append((scene_number, color))
        emotion_values.append((scene_number, emotion))
        composition_values.append((scene_number, composition))
        scene_results.append({
            "scene_number": scene_number,
            "camera": camera,
            "background": background,
            "color": color,
            "emotion": emotion,
            "composition": composition,
            "status": "PASS",
            "issues": [],
        })

    checks = [
        ("camera_repetition_window", "Camera direction repeats for three consecutive scenes", camera_values),
        ("background_repetition_window", "Background repeats for three consecutive scenes", background_values),
        ("color_repetition_window", "Color palette repeats for three consecutive scenes", color_values),
        ("composition_repetition_window", "Composition repeats for three consecutive scenes", composition_values),
        ("emotion_repetition_window", "Emotion repeats for three consecutive scenes", emotion_values),
    ]
    by_scene = {row["scene_number"]: row for row in scene_results}
    for rule_id, reason, values in checks:
        for failure in _window_repetition(values):
            issue = _issue(rule_id, reason, "varied consecutive scenes", failure, failure["scene_number"])
            issues.append(issue)
            by_scene[failure["scene_number"]]["status"] = "FAIL"
            by_scene[failure["scene_number"]]["issues"].append(issue)

    diversity = {
        "camera_types": dict(Counter(value for _scene, value in camera_values if value)),
        "background_types": dict(Counter(value for _scene, value in background_values if value)),
        "color_types": dict(Counter(value for _scene, value in color_values if value)),
        "emotion_types": dict(Counter(value for _scene, value in emotion_values if value)),
        "composition_types": dict(Counter(value for _scene, value in composition_values if value)),
    }
    return {"status": "FAIL" if issues else "PASS", "scene_results": scene_results, "diversity": diversity, "issues": issues, "summary": {"total_scenes": len(script.scenes), "issue_count": len(issues)}}
