"""Director composition QA for visual storytelling clarity."""
from __future__ import annotations

from typing import Any


COMPOSITION_RULES = [
    "transfer_action_unclear",
    "subject_focus_missing",
    "important_object_not_visible",
    "composition_quality_low",
]


def _issue(scene_number: int, rule_id: str, reason: str, expected: Any, observed: Any) -> dict[str, Any]:
    return {"status": "FAIL", "scene_number": scene_number, "rule_id": rule_id, "reason": reason, "expected": expected, "observed": observed}


def _vision_by_scene(image_vision_qa_report: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {int(result.get("scene_number", 0)): result.get("observed_state", {}) for result in image_vision_qa_report.get("results", []) if isinstance(result, dict)}


def _object_visible(observed: dict[str, Any], object_id: str) -> bool | None:
    visibility = observed.get("important_object_visibility") if isinstance(observed, dict) else None
    if isinstance(visibility, dict) and object_id in visibility:
        return bool(visibility[object_id])
    important = observed.get("important_objects", {}) if isinstance(observed, dict) else {}
    if isinstance(important, dict) and isinstance(important.get(object_id), dict):
        return important[object_id].get("visible") is True
    if object_id == "ruby":
        return observed.get("ruby_visible")
    if object_id == "sapphire":
        return bool(observed.get("left_sapphire_visible") or observed.get("right_sapphire_visible"))
    if object_id == "gold_leaf":
        return (observed.get("gold_leaf_visible_percent") or 0) > 0
    return None


def evaluate_scene_director_composition(expected: dict[str, Any], observed: dict[str, Any], scene_number: int) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    required_action = expected.get("required_action")
    required_objects = expected.get("required_visible_objects", []) or []
    if required_action and observed.get("transfer_action_clear") is False:
        issues.append(_issue(scene_number, "transfer_action_unclear", "Required transfer action is not visually clear", expected, observed))
    if expected.get("primary_subjects") and observed.get("primary_subject_clear") is False:
        issues.append(_issue(scene_number, "subject_focus_missing", "Primary story subjects are not visually dominant or readable", expected.get("primary_subjects"), observed))
    for object_id in required_objects:
        visible = _object_visible(observed, str(object_id))
        if visible is False:
            issues.append(_issue(scene_number, "important_object_not_visible", f"Important object is not visible: {object_id}", {"object_id": object_id}, observed))
    score = observed.get("composition_quality_score")
    if observed.get("focus_confusion") is True or (isinstance(score, (int, float)) and score < 60):
        issues.append(_issue(scene_number, "composition_quality_low", "Composition quality is too low for the required story beat", expected, observed))
    return issues


def build_director_composition_qa_report(director_composition_timeline: dict[str, Any], image_vision_qa_report: dict[str, Any]) -> dict[str, Any]:
    vision = _vision_by_scene(image_vision_qa_report)
    scene_results: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    for scene_id, entry in sorted((k, v) for k, v in director_composition_timeline.items() if k.startswith("scene_")):
        scene_number = int(scene_id.split("_")[-1])
        expected = entry.get("director_composition_state", {})
        scene_issues = evaluate_scene_director_composition(expected, vision.get(scene_number, {}), scene_number)
        scene_results.append({"scene_number": scene_number, "status": "FAIL" if scene_issues else "PASS", "director_composition_state": expected, "issues": scene_issues})
        issues.extend(scene_issues)
    return {"status": "FAIL" if issues else "PASS", "composition_rules": COMPOSITION_RULES, "scene_results": scene_results, "issues": issues}
