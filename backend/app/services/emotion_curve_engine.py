"""Whole-movie emotional curve analysis."""
from __future__ import annotations

from typing import Any


EMOTION_INTENSITY = {
    "hope": 35,
    "joy": 45,
    "loyal": 55,
    "sorrow": 65,
    "sorrowful": 65,
    "sacrifice": 78,
    "grief": 88,
    "dead": 95,
    "redemption": 82,
    "redeemed": 82,
    "awe": 75,
}


def _label_from_events(event_types: set[str], state: dict[str, Any]) -> str:
    if "heavenly_resolution" in event_types:
        return "redemption"
    if "swallow_dies" in event_types:
        return "grief"
    if {"remove_ruby", "remove_left_sapphire", "remove_right_sapphire", "remove_sapphire_sequence", "remove_gold_leaf"} & event_types:
        return "sacrifice"
    emotion_state = state.get("emotion_state", {}) if isinstance(state, dict) else {}
    if isinstance(emotion_state, dict):
        for value in emotion_state.values():
            if value in EMOTION_INTENSITY:
                return str(value)
    return "hope"


def build_emotion_curve_report(story_state_trace: dict[str, Any], emotion_qa_report: dict[str, Any] | None = None) -> dict[str, Any]:
    scene_results: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    previous_intensity: int | None = None
    for scene in story_state_trace.get("scene_states", []) or []:
        scene_number = int(scene.get("scene_number", 0) or 0)
        event_types = {event.get("type") for event in scene.get("events", []) if isinstance(event, dict)}
        label = _label_from_events(event_types, scene.get("after", {}))
        intensity = EMOTION_INTENSITY.get(label, 50)
        delta = 0 if previous_intensity is None else intensity - previous_intensity
        naturalness = max(0, 100 - max(0, abs(delta) - 35) * 2)
        unnatural = abs(delta) > 45 and not event_types
        scene_issues: list[dict[str, Any]] = []
        if unnatural:
            issue = {"status": "FAIL", "scene_number": scene_number, "rule_id": "emotion_curve_jump", "reason": "Emotion intensity changed abruptly without a story event", "observed_delta": delta}
            issues.append(issue)
            scene_issues.append(issue)
        scene_results.append({
            "scene_number": scene_number,
            "scene_id": f"scene_{scene_number:02d}",
            "emotion_label": label,
            "emotion_intensity": intensity,
            "curve_position": len(scene_results) + 1,
            "delta_from_previous": delta,
            "transition_naturalness_score": naturalness,
            "unnatural_jump_flag": unnatural,
            "status": "FAIL" if scene_issues else "PASS",
            "issues": scene_issues,
        })
        previous_intensity = intensity
    if emotion_qa_report and emotion_qa_report.get("status") == "FAIL":
        issues.append({"status": "FAIL", "rule_id": "emotion_qa_failed_in_curve", "reason": "Existing Emotion QA failed", "issues": emotion_qa_report.get("emotion_issues", [])})
    return {"status": "FAIL" if issues else "PASS", "scene_results": scene_results, "issues": issues, "summary": {"total_scenes": len(scene_results), "curve": [r["emotion_label"] for r in scene_results]}}
