"""Visual memory accumulation across scenes."""
from __future__ import annotations

from typing import Any


def _vision_results(image_vision_qa_report: dict[str, Any] | None) -> list[dict[str, Any]]:
    return [r for r in (image_vision_qa_report or {}).get("results", []) if isinstance(r, dict)]


def build_visual_memory_report(image_vision_qa_report: dict[str, Any] | None, character_consistency_qa_report: dict[str, Any] | None = None, visual_style_drift_report: dict[str, Any] | None = None) -> dict[str, Any]:
    memory: dict[str, Any] = {"palette": None, "lighting": None, "texture": None, "locations": [], "camera_patterns": [], "object_memory": {}}
    scene_results: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    constraints_by_scene: dict[str, list[str]] = {}
    for result in _vision_results(image_vision_qa_report):
        scene_number = int(result.get("scene_number", 0) or 0)
        observed = result.get("observed_state", {})
        constraints: list[str] = []
        if memory.get("palette"):
            constraints.append(f"Preserve established color grading: {memory['palette']}.")
        if memory.get("lighting"):
            constraints.append(f"Preserve established lighting style where story-appropriate: {memory['lighting']}.")
        if memory.get("locations"):
            constraints.append(f"Keep recurring locations visually consistent: {', '.join(memory['locations'][-3:])}.")
        if observed.get("color_grading_observed"):
            memory["palette"] = observed.get("color_grading_observed")
        if observed.get("lighting_style_observed"):
            memory["lighting"] = observed.get("lighting_style_observed")
        if observed.get("texture_style_observed"):
            memory["texture"] = observed.get("texture_style_observed")
        if observed.get("location_observed") and observed.get("location_observed") not in memory["locations"]:
            memory["locations"].append(observed.get("location_observed"))
        if observed.get("camera_direction_observed"):
            memory["camera_patterns"].append(observed.get("camera_direction_observed"))
        important_objects = observed.get("important_objects", {}) if isinstance(observed.get("important_objects"), dict) else {}
        for object_id, object_state in important_objects.items():
            memory["object_memory"][object_id] = object_state
        scene_results.append({"scene_number": scene_number, "status": "PASS", "memory_snapshot": dict(memory), "prompt_constraints_for_next_scene": constraints})
        next_constraints: list[str] = []
        if memory.get("palette"):
            next_constraints.append(f"Preserve established color grading: {memory['palette']}.")
        if memory.get("lighting"):
            next_constraints.append(f"Preserve established lighting style where story-appropriate: {memory['lighting']}.")
        if memory.get("locations"):
            next_constraints.append(f"Keep recurring locations visually consistent: {', '.join(memory['locations'][-3:])}.")
        constraints_by_scene[str(scene_number + 1)] = next_constraints
    if character_consistency_qa_report and character_consistency_qa_report.get("status") == "FAIL":
        issues.append({"status": "FAIL", "rule_id": "visual_memory_character_consistency_failed", "reason": "Character consistency failed, visual memory cannot be trusted", "issues": character_consistency_qa_report.get("issues", [])})
    if visual_style_drift_report and visual_style_drift_report.get("status") == "FAIL":
        issues.append({"status": "FAIL", "rule_id": "visual_memory_style_drift_failed", "reason": "Style drift failed, visual memory palette/texture is inconsistent", "issues": visual_style_drift_report.get("issues", [])})
    return {"status": "FAIL" if issues else "PASS", "scene_results": scene_results, "visual_memory_constraints_by_scene": constraints_by_scene, "final_memory": memory, "issues": issues, "summary": {"total_scenes": len(scene_results)}}


def build_visual_memory_timeline_artifact(visual_memory_report: dict[str, Any]) -> dict[str, Any]:
    return {f"scene_{int(row.get('scene_number', 0)):02d}": {"memory_snapshot": row.get("memory_snapshot", {}), "prompt_constraints_for_next_scene": row.get("prompt_constraints_for_next_scene", [])} for row in visual_memory_report.get("scene_results", [])}
