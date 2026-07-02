"""Cinematic shot planning for story scenes."""
from __future__ import annotations

from typing import Any


def _plan_for_events(event_types: set[str], scene_number: int, total_scenes: int) -> tuple[str, str, str, str]:
    if {"remove_ruby", "remove_left_sapphire", "remove_right_sapphire", "remove_sapphire_sequence", "remove_gold_leaf"} & event_types:
        return "close_up", "slow_push_in", "transferred object and giver/receiver", "Sacrifice/transfer needs clear close-up staging"
    if {"deliver_ruby", "deliver_left_sapphire", "deliver_right_sapphire", "deliver_gold_leaf"} & event_types:
        return "medium", "gentle_follow", "recipient and gift", "Delivery needs readable recipient payoff"
    if "swallow_dies" in event_types:
        return "back_shot", "static_hold", "swallow and prince silhouette", "Farewell/death needs quiet emotional distance"
    if "heavenly_resolution" in event_types:
        return "establishing_wide", "slow_rise", "spiritual resolution tableau", "Spiritual ending needs scale and awe"
    if scene_number == 1:
        return "establishing_wide", "slow_push_in", "world and main subject", "Opening should establish world geography"
    if scene_number == total_scenes:
        return "wide", "static_hold", "final tableau", "Final scene should leave afterglow"
    return "medium", "static", "active story subjects", "Bridge scene should keep readable continuity"


def build_shot_plan_report(scene_state_ledger: list[dict[str, Any]], scene_importance_report: dict[str, Any] | None = None, image_vision_qa_report: dict[str, Any] | None = None) -> dict[str, Any]:
    total = len(scene_state_ledger)
    vision_by_scene = {int(r.get("scene_number", 0)): r.get("observed_state", {}) for r in (image_vision_qa_report or {}).get("results", []) if isinstance(r, dict)}
    scene_results: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    for row in scene_state_ledger:
        scene_number = int(row.get("scene_number", 0) or 0)
        event_types = {event.get("type") for event in row.get("events", []) if isinstance(event, dict)}
        shot_type, movement, focus, reason = _plan_for_events(event_types, scene_number, total)
        observed_camera = vision_by_scene.get(scene_number, {}).get("camera_direction_observed")
        suitability = 95
        if observed_camera and shot_type in {"close_up", "establishing_wide", "wide"} and observed_camera != shot_type:
            if not (shot_type == "establishing_wide" and observed_camera == "wide"):
                suitability -= 12
        scene_issues: list[dict[str, Any]] = []
        if suitability < 80:
            issue = {"status": "FAIL", "scene_number": scene_number, "rule_id": "shot_plan_mismatch", "reason": "Observed camera direction does not match planned shot", "expected": shot_type, "observed": observed_camera}
            issues.append(issue)
            scene_issues.append(issue)
        scene_results.append({
            "scene_number": scene_number,
            "scene_id": row.get("scene_id", f"scene_{scene_number:02d}"),
            "planned_shot_type": shot_type,
            "camera_movement": movement,
            "required_focus": focus,
            "framing_notes": reason,
            "suitability_score": suitability,
            "status": "FAIL" if scene_issues else "PASS",
            "issues": scene_issues,
        })
    return {"status": "FAIL" if issues else "PASS", "scene_results": scene_results, "issues": issues, "summary": {"total_scenes": total}}
