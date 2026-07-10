"""State drift QA for comparing story ledger state against actual vision observations."""
from __future__ import annotations

from typing import Any


def _issue(scene_number: int, rule_id: str, reason: str, expected: Any, observed: Any) -> dict[str, Any]:
    return {
        "status": "FAIL",
        "scene_number": scene_number,
        "rule_id": rule_id,
        "reason": reason,
        "expected": expected,
        "observed": observed,
    }


def evaluate_scene_state_drift(scene_state: dict[str, Any], observed_state: dict[str, Any], scene_number: int) -> list[dict[str, Any]]:
    """Fail when actual image observations restore removed/degraded story state."""
    issues: list[dict[str, Any]] = []
    ruby_attached = observed_state.get("ruby_attached_to_prince", observed_state.get("ruby_visible"))
    left_sapphire_attached = observed_state.get("left_sapphire_attached_to_prince", observed_state.get("left_sapphire_visible"))
    right_sapphire_attached = observed_state.get("right_sapphire_attached_to_prince", observed_state.get("right_sapphire_visible"))
    if scene_state.get("ruby") is False and ruby_attached is True:
        issues.append(_issue(scene_number, "state_drift_ruby_restored_to_prince", "ruby=false but ruby is attached/restored to the prince statue in the generated PNG", {"ruby": False}, {"ruby_attached_to_prince": True}))
    if scene_state.get("left_sapphire") is False and left_sapphire_attached is True:
        issues.append(_issue(scene_number, "state_drift_left_sapphire_restored_to_prince", "left_sapphire=false but left sapphire is attached/restored to the prince eye in the generated PNG", {"left_sapphire": False}, {"left_sapphire_attached_to_prince": True}))
    if scene_state.get("right_sapphire") is False and right_sapphire_attached is True:
        issues.append(_issue(scene_number, "state_drift_right_sapphire_restored_to_prince", "right_sapphire=false but right sapphire is attached/restored to the prince eye in the generated PNG", {"right_sapphire": False}, {"right_sapphire_attached_to_prince": True}))

    ledger_gold = scene_state.get("gold_leaf", scene_state.get("gold"))
    visible_gold = observed_state.get("gold_leaf_on_prince_percent", observed_state.get("gold_leaf_visible_percent"))
    if isinstance(ledger_gold, (int, float)):
        if float(ledger_gold) < 100 and observed_state.get("fully_golden_statue") is True:
            issues.append(_issue(scene_number, "state_drift_gold_restored_full", "gold_leaf decreased but statue appears fully golden again", {"gold_leaf_max": ledger_gold}, {"fully_golden_statue": True}))
        if isinstance(visible_gold, (int, float)) and float(visible_gold) - float(ledger_gold) > 20:
            issues.append(_issue(scene_number, "state_drift_gold_leaf_restored_on_prince", "gold leaf on prince statue is much higher than ledger gold state", {"gold_leaf": ledger_gold}, {"gold_leaf_on_prince_percent": visible_gold}))

    if scene_state.get("lead_exposed") is True and observed_state.get("lead_exposed_visible") is False:
        issues.append(_issue(scene_number, "state_drift_lead_not_visible", "lead_exposed=true but dull lead is not visible in the generated PNG", {"lead_exposed": True}, {"lead_exposed_visible": False}))

    beauty = scene_state.get("prince_beauty_level")
    visible_beauty = observed_state.get("beauty_level_visible_score")
    if isinstance(beauty, (int, float)) and isinstance(visible_beauty, (int, float)):
        vision_beauty_delta = float(visible_beauty) - float(beauty)
        lead_visible = observed_state.get("lead_exposed_visible") is True
        fully_golden = observed_state.get("fully_golden_statue") is True
        if vision_beauty_delta > 25 and (fully_golden or float(visible_beauty) >= 75 or not lead_visible):
            issues.append(_issue(scene_number, "state_drift_beauty_restored", "visible beauty level is much higher than ledger beauty state", {"prince_beauty_level": beauty}, {"beauty_level_visible_score": visible_beauty}))

    relationship = scene_state.get("relationship_state", {}).get("prince_swallow", {}) if isinstance(scene_state.get("relationship_state"), dict) else {}
    loyalty_level = int(relationship.get("loyalty_level", 0) or 0)
    trust_level = int(relationship.get("trust_level", 0) or 0)
    bond = relationship.get("bond")
    committed = relationship.get("swallow_committed_to_prince") is True
    positions = observed_state.get("character_positions_observed")
    has_positions = isinstance(positions, dict) and bool(positions)
    positions = positions if isinstance(positions, dict) else {}
    prince_pos = str(positions.get("prince", "") or "").lower()
    swallow_pos = str(positions.get("swallow", "") or "").lower()
    prince_visible = not has_positions or prince_pos not in {"", "none", "null", "not_visible", "not visible", "absent", "offscreen", "off-screen", "off_screen"}
    swallow_visible = not has_positions or swallow_pos not in {"", "none", "null", "not_visible", "not visible", "absent", "offscreen", "off-screen", "off_screen"}
    both_visible = prince_visible and swallow_visible
    if both_visible and (committed or loyalty_level >= 90) and observed_state.get("prince_swallow_close_together") is False:
        issues.append(_issue(scene_number, "state_drift_relationship_not_close", "relationship_state requires a close committed prince-swallow bond but vision shows they are not close", {"swallow_committed_to_prince": committed, "loyalty_level": loyalty_level}, {"prince_swallow_close_together": False}))
    if swallow_visible and (committed or loyalty_level >= 90) and observed_state.get("swallow_appears_loyal") is False:
        issues.append(_issue(scene_number, "state_drift_relationship_loyalty_missing", "relationship_state requires visible swallow loyalty but vision does not show it", {"loyalty_level": loyalty_level}, {"swallow_appears_loyal": False}))
    if both_visible and (bond in ("devoted_friend", "sacrificial_love") or trust_level >= 90) and observed_state.get("emotional_bond_visible") is False:
        issues.append(_issue(scene_number, "state_drift_relationship_bond_missing", "deep relationship bond is not visible in the generated PNG", {"bond": bond, "trust_level": trust_level}, {"emotional_bond_visible": False}))
    if both_visible and (bond in ("helper", "devoted_friend", "sacrificial_love") or trust_level >= 50) and observed_state.get("characters_appear_unrelated") is True:
        issues.append(_issue(scene_number, "state_drift_relationship_unrelated", "relationship_state shows a meaningful bond but vision shows unrelated characters", {"bond": bond, "trust_level": trust_level}, {"characters_appear_unrelated": True}))
    return issues


def build_state_drift_qa_report(
    scene_state_ledger: list[dict[str, Any]],
    image_vision_qa_report: dict[str, Any],
    story_continuity_qa_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    state_by_scene = {int(row["scene_number"]): row.get("state", {}) for row in scene_state_ledger}
    vision_by_scene = {int(result.get("scene_number", 0)): result for result in image_vision_qa_report.get("results", [])}
    scene_results: list[dict[str, Any]] = []
    all_issues: list[dict[str, Any]] = []

    for scene_number, scene_state in sorted(state_by_scene.items()):
        vision_result = vision_by_scene.get(scene_number, {})
        observed = vision_result.get("observed_state", {}) if isinstance(vision_result, dict) else {}
        issues = evaluate_scene_state_drift(scene_state, observed, scene_number)
        scene_results.append({
            "scene_number": scene_number,
            "status": "FAIL" if issues else "PASS",
            "ledger_state": scene_state,
            "observed_state": observed,
            "issues": issues,
        })
        all_issues.extend(issues)

    if story_continuity_qa_report and story_continuity_qa_report.get("status") == "FAIL":
        all_issues.append({
            "status": "FAIL",
            "rule_id": "story_continuity_qa_failed",
            "reason": "Story continuity QA already found textual state drift",
            "issues": story_continuity_qa_report.get("issues", []),
        })

    return {
        "status": "FAIL" if all_issues else "PASS",
        "issues": all_issues,
        "scene_results": scene_results,
        "state_drift_rules": [
            "removed ruby/sapphires must not be attached/restored to the prince statue in actual PNG",
            "gold leaf removed from the prince must not be restored on the prince statue",
            "lead exposure and low beauty must be visible on the prince statue when required",
            "committed/deep prince-swallow relationship state must remain visually close, loyal, and emotionally connected",
        ],
        "source_reports": {
            "image_vision_qa_status": image_vision_qa_report.get("status"),
            "story_continuity_qa_status": story_continuity_qa_report.get("status") if story_continuity_qa_report else None,
        },
    }
