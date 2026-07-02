"""Visual consistency QA for literary symbols across image observations."""
from __future__ import annotations

from typing import Any


def _issue(rule_id: str, reason: str, scene_number: int, expected: Any, observed: Any) -> dict[str, Any]:
    return {"status": "FAIL", "rule_id": rule_id, "reason": reason, "scene_number": scene_number, "expected": expected, "observed": observed}


def build_symbol_visual_consistency_report(scene_state_ledger: list[dict[str, Any]], image_vision_qa_report: dict[str, Any]) -> dict[str, Any]:
    state_by_scene = {int(row["scene_number"]): row.get("state", {}) for row in scene_state_ledger}
    checks: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    for result in image_vision_qa_report.get("results", []):
        scene_number = int(result.get("scene_number", 0) or 0)
        observed = result.get("observed_state", {}) if isinstance(result, dict) else {}
        state = state_by_scene.get(scene_number, {})
        symbol_state = state.get("symbol_state", {}) if isinstance(state.get("symbol_state"), dict) else {}
        if symbol_state.get("ruby") == "sacrifice_beginning" and state.get("ruby") is False and observed.get("ruby_attached_to_prince") is True:
            issues.append(_issue("symbol_visual_ruby_restored", "Ruby symbol must remain a detached/removed red sacrifice symbol, not restored to the prince", scene_number, {"ruby_attached_to_prince": False}, observed))
        if (symbol_state.get("left_sapphire") == "deep_sacrifice" and state.get("left_sapphire") is False and observed.get("left_sapphire_attached_to_prince") is True):
            issues.append(_issue("symbol_visual_left_sapphire_restored", "Left sapphire symbol must remain removed after deep sacrifice", scene_number, {"left_sapphire_attached_to_prince": False}, observed))
        if (symbol_state.get("right_sapphire") == "deep_sacrifice" and state.get("right_sapphire") is False and observed.get("right_sapphire_attached_to_prince") is True):
            issues.append(_issue("symbol_visual_right_sapphire_restored", "Right sapphire symbol must remain removed after deep sacrifice", scene_number, {"right_sapphire_attached_to_prince": False}, observed))
        if symbol_state.get("lead_heart") == "true_goodness" and state.get("lead_exposed") is True and observed.get("lead_exposed_visible") is False:
            issues.append(_issue("symbol_visual_lead_not_visible", "Lead/lead heart symbol of inner goodness must remain visually supported when lead is exposed", scene_number, {"lead_exposed_visible": True}, observed))
        checks.append({"scene_number": scene_number, "status": "PASS"})
    return {
        "status": "FAIL" if issues else "PASS",
        "symbol_visual_checks": checks,
        "issues": issues,
        "skipped_signature_fields": ["ruby_color", "ruby_shape", "sapphire_color", "symbol_size_signature"],
    }
