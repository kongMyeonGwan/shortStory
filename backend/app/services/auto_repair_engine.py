"""Auto Repair Engine — deterministic scene-level repair planning."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from app.models import Script


_IMAGE_RULES = {
    "asset_transfer_not_visualized",
    "image_observed_event_mismatch",
    "prompt_blueprint_event_mismatch",
    "scene_visual_goal_missing",
    "mandatory_visual_element_missing_from_prompt",
    "important_object_not_visible",
    "shot_plan_mismatch",
}

_SCRIPT_RULES = {
    "story_density_too_sparse",
    "story_density_overpacked",
    "scene_information_overload",
    "scene_purpose_missing_new_information",
    "scene_purpose_repeated",
    "event_dependency_order_broken",
    "event_dependency_missing_required_consequence",
    "duration_scene_count_mismatch",
}

_DIRECTOR_RULES = {
    "camera_repetition_window",
    "scene_visual_repetition",
    "visual_coverage_gap",
    "director_memory_gap",
}


def _action_for_issue(report_name: str, issue: dict[str, Any]) -> dict[str, Any] | None:
    rule_id = str(issue.get("rule_id", ""))
    scene_number = int(issue.get("scene_number", 0) or 0)
    if rule_id in _IMAGE_RULES:
        return {
            "action_id": f"repair_scene_{scene_number or 'unknown'}_{rule_id}",
            "scope": "scene" if scene_number else "global",
            "scene_numbers": [scene_number] if scene_number else [],
            "stage": "image",
            "source_report": report_name,
            "rule_id": rule_id,
            "action_type": "rewrite_image_prompt_then_regenerate_image" if "prompt" in rule_id or "visual_goal" in rule_id else "regenerate_image",
            "severity": "hard_fail",
            "constraints": [str(issue.get("reason", "Repair visual mismatch")), str(issue.get("expected", ""))],
            "safe_v1": True,
        }
    if rule_id in _SCRIPT_RULES:
        return {
            "action_id": f"repair_scene_{scene_number or 'global'}_{rule_id}",
            "scope": "scene" if scene_number else "global",
            "scene_numbers": [scene_number] if scene_number else [],
            "stage": "script",
            "source_report": report_name,
            "rule_id": rule_id,
            "action_type": "repair_script_scene" if scene_number else "repair_blueprint_or_script_structure",
            "severity": "hard_fail",
            "constraints": [str(issue.get("reason", "Repair story structure")), str(issue.get("expected", ""))],
            "safe_v1": False,
        }
    if rule_id in _DIRECTOR_RULES:
        return {
            "action_id": f"repair_scene_{scene_number or 'global'}_{rule_id}",
            "scope": "scene" if scene_number else "global",
            "scene_numbers": [scene_number] if scene_number else [],
            "stage": "director",
            "source_report": report_name,
            "rule_id": rule_id,
            "action_type": "repair_director_guidance",
            "severity": "hard_fail",
            "constraints": [str(issue.get("reason", "Repair director continuity")), str(issue.get("expected", ""))],
            "safe_v1": False,
        }
    if rule_id.endswith("_failed") or rule_id == "final_score_below_threshold":
        return {
            "action_id": f"repair_global_{rule_id}",
            "scope": "global",
            "scene_numbers": [],
            "stage": "director",
            "source_report": report_name,
            "rule_id": rule_id,
            "action_type": "repair_weakest_dimensions",
            "severity": "hard_fail",
            "constraints": [str(issue.get("reason", "Repair failed director dimension"))],
            "safe_v1": False,
        }
    return None


def build_auto_repair_plan(
    reports: dict[str, dict[str, Any]],
    story_blueprint: dict[str, Any] | None = None,
    script: Script | None = None,
    scene_state_ledger: list[dict[str, Any]] | None = None,
    image_paths: list[Path] | None = None,
) -> dict[str, Any]:
    """Map QA failures to deterministic targeted repair actions."""
    actions: list[dict[str, Any]] = []
    issues_by_scene: dict[str, list[dict[str, Any]]] = {}
    global_actions: list[dict[str, Any]] = []
    for report_name, report in reports.items():
        if not isinstance(report, dict):
            continue
        for issue in report.get("issues", []) or []:
            if not isinstance(issue, dict):
                continue
            action = _action_for_issue(report_name, issue)
            if not action:
                continue
            if action["scope"] == "scene":
                scene_key = str(action["scene_numbers"][0])
                issues_by_scene.setdefault(scene_key, []).append(issue)
                actions.append(action)
            else:
                global_actions.append(action)
    all_actions = actions + global_actions
    can_auto_apply = bool(all_actions) and all(action.get("safe_v1") and action.get("stage") == "image" for action in all_actions)
    return {
        "status": "REPAIR_NEEDED" if all_actions else "NO_REPAIR_NEEDED",
        "can_auto_apply": can_auto_apply,
        "actions": all_actions,
        "global_actions": global_actions,
        "issues_by_scene": issues_by_scene,
        "summary": {"scene_action_count": len(actions), "global_action_count": len(global_actions), "total_action_count": len(all_actions)},
    }
