"""Director Memory Engine — fuse story state and visual memory into constraints."""
from __future__ import annotations

from typing import Any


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


def _beat_by_scene(story_blueprint: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {
        int(beat.get("scene", 0)): beat
        for beat in story_blueprint.get("beats", []) or []
        if isinstance(beat, dict) and int(beat.get("scene", 0) or 0) > 0
    }


def _state_by_scene(trace: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {
        int(scene.get("scene_number", 0)): scene
        for scene in trace.get("scene_states", []) or []
        if isinstance(scene, dict) and int(scene.get("scene_number", 0) or 0) > 0
    }


def _memory_constraints(memory_report: dict[str, Any] | None, scene_number: int) -> list[str]:
    raw = (memory_report or {}).get("visual_memory_constraints_by_scene", {}) or {}
    constraints = raw.get(str(scene_number)) or raw.get(scene_number) or []
    return [str(item) for item in constraints if item]


def build_director_memory_report(
    story_blueprint: dict[str, Any],
    story_state_trace: dict[str, Any],
    image_vision_qa_report: dict[str, Any] | None = None,
    visual_memory_report: dict[str, Any] | None = None,
    director_composition_qa_report: dict[str, Any] | None = None,
    shot_plan_report: dict[str, Any] | None = None,
    visual_style_drift_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build scene-level director memory and prompt constraints."""
    beats = _beat_by_scene(story_blueprint)
    states = _state_by_scene(story_state_trace)
    vision = _vision_by_scene(image_vision_qa_report)
    shots = _shot_by_scene(shot_plan_report)
    composition_issues = {
        int(issue.get("scene_number", 0) or 0): issue
        for issue in (director_composition_qa_report or {}).get("issues", []) or []
        if isinstance(issue, dict) and int(issue.get("scene_number", 0) or 0) > 0
    }
    style_failed = bool(visual_style_drift_report and visual_style_drift_report.get("status") == "FAIL")

    scene_numbers = sorted(set(beats) | set(states) | set(vision) | set(shots))
    scene_constraints: list[dict[str, Any]] = []
    prompt_constraints_by_scene: dict[str, str] = {}
    issues: list[dict[str, Any]] = []

    for scene_number in scene_numbers:
        beat = beats.get(scene_number, {})
        state = states.get(scene_number, {})
        observed = vision.get(scene_number, {})
        shot = shots.get(scene_number, {})
        contract = beat.get("scene_contract", {}) if isinstance(beat.get("scene_contract"), dict) else {}
        must_show = list(dict.fromkeys(
            (beat.get("required_characters", []) or [])
            + (beat.get("required_objects", []) or [])
            + (beat.get("mandatory_visual_elements", []) or [])
            + (contract.get("mandatory_visual_elements", []) or [])
        ))
        must_not_show: list[str] = list(dict.fromkeys(contract.get("forbidden_visual_elements", []) or []))
        asset_state = state.get("state", {}).get("asset_state", {}) if isinstance(state.get("state"), dict) else {}
        asset_items = asset_state.items() if isinstance(asset_state, dict) else []
        for asset, asset_info in asset_items:
            if isinstance(asset_info, dict) and asset_info.get("attached_to_prince") is False:
                must_not_show.append(f"{asset} restored on prince statue")
        camera_constraints = [shot.get("planned_shot_type")] if shot.get("planned_shot_type") else []
        if contract.get("camera_goal"):
            camera_constraints.append(str(contract.get("camera_goal")))
        composition_constraints = [shot.get("required_focus")] if shot.get("required_focus") else []
        if contract.get("emotion_goal"):
            composition_constraints.append(f"Emotion goal: {contract.get('emotion_goal')}")
        style_constraints = _memory_constraints(visual_memory_report, scene_number)
        style_constraints.extend(str(item) for item in (contract.get("continuity_constraints", []) or []) if item)
        if observed.get("color_grading_observed"):
            style_constraints.append(f"Remember established color mood: {observed.get('color_grading_observed')}")
        repair_constraints: list[str] = []
        if scene_number in composition_issues:
            repair_constraints.append(str(composition_issues[scene_number].get("reason", "composition issue")))
        if style_failed:
            repair_constraints.append("Avoid visual style drift from established palette/lighting/texture.")
        constraint_text_parts = []
        if must_show:
            constraint_text_parts.append("Must show: " + ", ".join(str(item) for item in must_show))
        if must_not_show:
            constraint_text_parts.append("Must not show: " + ", ".join(must_not_show))
        if camera_constraints:
            constraint_text_parts.append("Camera: " + ", ".join(str(item) for item in camera_constraints))
        if composition_constraints:
            constraint_text_parts.append("Composition focus: " + ", ".join(str(item) for item in composition_constraints))
        if style_constraints:
            constraint_text_parts.extend(style_constraints)
        prompt_constraints_by_scene[str(scene_number)] = " ".join(constraint_text_parts)
        scene_constraints.append({
            "scene_number": scene_number,
            "scene_id": beat.get("scene_id", f"scene_{scene_number:02d}"),
            "must_show": must_show,
            "must_not_show": must_not_show,
            "camera_constraints": camera_constraints,
            "composition_constraints": composition_constraints,
            "style_constraints": style_constraints,
            "repair_constraints": repair_constraints,
            "scene_contract": contract,
            "memory_snapshot": observed,
            "status": "PASS",
        })

    return {
        "status": "FAIL" if issues else "PASS",
        "prompt_constraints_by_scene": prompt_constraints_by_scene,
        "scene_constraints": scene_constraints,
        "issues": issues,
        "summary": {"total_scenes": len(scene_constraints), "constraint_count": sum(1 for v in prompt_constraints_by_scene.values() if v)},
    }
