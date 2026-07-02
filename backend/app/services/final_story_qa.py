"""Final story-level QA checks for source fidelity and event order."""
from __future__ import annotations

from typing import Any

from app.models import Script
from app.services.story_continuity import HAPPY_PRINCE_RULESET, detect_story_ruleset


HAPPY_PRINCE_REQUIRED_EVENTS = {
    "remove_ruby": "Happy Prince should give away the ruby",
    "remove_gold_leaf": "Happy Prince should give away his gold leaf",
    "swallow_dies": "The swallow should die in the original ending",
    "heavenly_resolution": "Happy Prince ending should include the original spiritual/heavenly resolution",
}


HAPPY_PRINCE_EVENT_ORDER = [
    "remove_ruby",
    "remove_left_sapphire",
    "remove_sapphire_sequence",
    "remove_right_sapphire",
    "remove_gold_leaf",
    "swallow_dies",
    "lead_heart_remains",
    "heavenly_resolution",
]


def _event_scene(events: list[dict[str, Any]], event_type: str) -> int | None:
    scenes = [int(event.get("scene_number", 0)) for event in events if event.get("type") == event_type]
    return min(scenes) if scenes else None


def _check_order(issues: list[dict[str, Any]], events: list[dict[str, Any]], first: str, second: str, reason: str) -> None:
    first_scene = _event_scene(events, first)
    second_scene = _event_scene(events, second)
    if first_scene is not None and second_scene is not None and second_scene < first_scene:
        issues.append({
            "status": "FAIL",
            "rule_id": f"{first}_before_{second}",
            "reason": reason,
            "expected": f"{first} before {second}",
            "observed": {first: first_scene, second: second_scene},
        })


def _memory_has_callback(memory_state: dict[str, Any], memory_key: str) -> bool:
    entry = memory_state.get(memory_key, {}) if isinstance(memory_state, dict) else {}
    return bool(entry.get("callbacks")) if isinstance(entry, dict) else False


def _add_callback_check(checks: list[dict[str, Any]], issues: list[dict[str, Any]], memory_state: dict[str, Any], memory_key: str, rule_id: str, reason: str) -> None:
    if memory_key not in memory_state:
        return
    passed = _memory_has_callback(memory_state, memory_key)
    checks.append({"rule_id": rule_id, "memory_key": memory_key, "status": "PASS" if passed else "FAIL"})
    if not passed:
        issues.append({"status": "FAIL", "rule_id": rule_id, "reason": reason, "memory_key": memory_key})


def _add_consequence_check(
    checks: list[dict[str, Any]],
    issues: list[dict[str, Any]],
    consequence_state: dict[str, Any],
    key: str,
    expected: dict[str, Any],
) -> None:
    if key not in consequence_state:
        return
    consequence = consequence_state.get(key, {})
    passed = (
        consequence.get("resolved") is True
        and consequence.get("delivery_event") == expected["delivery_event"]
        and consequence.get("beneficiary") == expected["beneficiary"]
        and consequence.get("result") == expected["result"]
    )
    checks.append({"rule_id": f"consequence_{key}_resolved", "consequence_key": key, "status": "PASS" if passed else "FAIL"})
    if not passed:
        issues.append({
            "status": "FAIL",
            "rule_id": f"consequence_{key}_unresolved",
            "reason": expected["reason"],
            "expected": expected,
            "observed": consequence,
        })


def _add_theme_check(checks: list[dict[str, Any]], issues: list[dict[str, Any]], theme_state: dict[str, Any], theme: str, minimum: int) -> None:
    observed = int(theme_state.get(theme, 0) or 0) if isinstance(theme_state, dict) else 0
    passed = observed >= minimum
    checks.append({"rule_id": f"theme_{theme}_threshold", "theme": theme, "minimum": minimum, "observed": observed, "status": "PASS" if passed else "FAIL"})
    if not passed:
        issues.append({
            "status": "FAIL",
            "rule_id": f"theme_qa_failed_{theme}",
            "reason": f"Theme QA FAIL: {theme} score {observed} is below required minimum {minimum}",
            "expected": {theme: minimum},
            "observed": {theme: observed},
        })


def build_final_story_qa_report(
    script: Script,
    trace: dict[str, Any],
    image_vision_report: dict | None = None,
    character_consistency_report: dict | None = None,
    story_continuity_report: dict | None = None,
    duration_structure_qa_report: dict | None = None,
    repetition_qa_report: dict | None = None,
    image_story_alignment_report: dict | None = None,
    state_drift_report: dict | None = None,
    object_lifetime_qa_report: dict | None = None,
    scene_transition_qa_report: dict | None = None,
    theme_drift_report: dict | None = None,
    meaning_qa_report: dict | None = None,
    callback_qa_report: dict | None = None,
    emotion_qa_report: dict | None = None,
    symbol_visual_consistency_report: dict | None = None,
    director_composition_qa_report: dict | None = None,
    visual_style_drift_report: dict | None = None,
    score_report: dict | None = None,
    scene_importance_report: dict | None = None,
    shot_plan_report: dict | None = None,
    emotion_curve_report: dict | None = None,
    narrative_pacing_report: dict | None = None,
    visual_memory_report: dict | None = None,
    director_report: dict | None = None,
    event_dependency_report: dict | None = None,
    story_density_report: dict | None = None,
    scene_purpose_report: dict | None = None,
    director_memory_report: dict | None = None,
    scene_diversity_report: dict | None = None,
    visual_coverage_report: dict | None = None,
) -> dict[str, Any]:
    ruleset = trace.get("ruleset") or detect_story_ruleset(script.title, script)
    events = [event for scene in trace.get("scene_states", []) for event in scene.get("events", [])]
    issues: list[dict[str, Any]] = []
    checks: list[dict[str, Any]] = []
    callback_checks: list[dict[str, Any]] = []
    callback_issues: list[dict[str, Any]] = []
    consequence_checks: list[dict[str, Any]] = []
    consequence_issues: list[dict[str, Any]] = []
    theme_checks: list[dict[str, Any]] = []
    theme_issues: list[dict[str, Any]] = []
    arc_checks: list[dict[str, Any]] = []
    arc_issues: list[dict[str, Any]] = []
    missing_events: list[str] = []

    if ruleset == HAPPY_PRINCE_RULESET:
        _check_order(issues, events, "remove_ruby", "remove_left_sapphire", "Ruby should be given before sapphire eyes are removed")
        _check_order(issues, events, "remove_ruby", "remove_right_sapphire", "Ruby should be given before sapphire eyes are removed")
        _check_order(issues, events, "remove_ruby", "remove_gold_leaf", "Ruby should be given before gold leaf is removed")
        _check_order(issues, events, "swallow_dies", "heavenly_resolution", "Swallow death should precede heavenly resolution")

        event_types = {event.get("type") for event in events}
        missing_events = []
        for event_type, reason in HAPPY_PRINCE_REQUIRED_EVENTS.items():
            if event_type not in event_types:
                missing_events.append(event_type)
                issues.append({"status": "FAIL", "rule_id": f"missing_{event_type}", "reason": reason})
        sapphire_removed_count = sum(1 for name in ("remove_left_sapphire", "remove_right_sapphire", "remove_sapphire_sequence") if name in event_types)
        if sapphire_removed_count < 2:
            missing_events.append("two_sapphire_removals")
            issues.append({
                "status": "FAIL",
                "rule_id": "missing_two_sapphire_removals",
                "reason": "Happy Prince should give away both sapphire eyes in the original event sequence",
                "observed_count": sapphire_removed_count,
            })

        final_state = trace.get("final_state", {}).get("prince", {})
        if final_state:
            if final_state.get("ruby") is not False and "remove_ruby" in event_types:
                issues.append({"status": "FAIL", "rule_id": "ruby_state_not_persisted", "reason": "Ruby removal event did not persist to final state"})
            if int(final_state.get("gold_leaf_percent", 100)) >= 100 and "remove_gold_leaf" in event_types:
                issues.append({"status": "FAIL", "rule_id": "gold_state_not_degraded", "reason": "Gold leaf removal did not degrade the statue state"})

        has_heaven = "heavenly_resolution" in event_types
        checks.append({"rule_id": "happy_prince_heavenly_resolution", "status": "PASS" if has_heaven else "FAIL"})

        memory_state = trace.get("final_state", {}).get("memory_state", {})
        _add_callback_check(callback_checks, callback_issues, memory_state, "ruby_removed", "callback_ruby_removed_paid_off", "Ruby removal should be paid off by delivery to the poor woman/family")
        _add_callback_check(callback_checks, callback_issues, memory_state, "left_sapphire_removed", "callback_left_sapphire_removed_paid_off", "Left sapphire removal should be paid off by delivery to the student/writer")
        _add_callback_check(callback_checks, callback_issues, memory_state, "right_sapphire_removed", "callback_right_sapphire_removed_paid_off", "Right sapphire removal should be paid off by delivery to the match girl")
        _add_callback_check(callback_checks, callback_issues, memory_state, "gold_leaf_removed", "callback_gold_leaf_removed_paid_off", "Gold leaf removal should be paid off by helping poor people")
        _add_callback_check(callback_checks, callback_issues, memory_state, "swallow_commitment", "callback_swallow_commitment_resolved", "Swallow commitment should be resolved by sacrifice/death or heavenly resolution")
        _add_callback_check(callback_checks, callback_issues, memory_state, "swallow_death", "callback_swallow_death_resolved", "Swallow death should be resolved by the heavenly ending")
        issues.extend(callback_issues)

        consequence_state = trace.get("final_state", {}).get("consequence_state", {})
        consequence_expectations = {
            "ruby_charity": {"delivery_event": "deliver_ruby", "beneficiary": "poor_child", "result": "poor_child_helped", "reason": "Ruby sacrifice should result in the poor child/family being helped"},
            "left_sapphire_charity": {"delivery_event": "deliver_left_sapphire", "beneficiary": "playwright", "result": "playwright_helped", "reason": "Left sapphire sacrifice should result in the playwright/student being helped"},
            "right_sapphire_charity": {"delivery_event": "deliver_right_sapphire", "beneficiary": "match_girl", "result": "match_girl_helped", "reason": "Right sapphire sacrifice should result in the match girl being helped"},
            "gold_leaf_charity": {"delivery_event": "deliver_gold_leaf", "beneficiary": "poor_people", "result": "poor_people_helped", "reason": "Gold leaf sacrifice should result in poor people being helped"},
        }
        for consequence_key, expected in consequence_expectations.items():
            _add_consequence_check(consequence_checks, consequence_issues, consequence_state, consequence_key, expected)
        issues.extend(consequence_issues)

        theme_state = trace.get("final_state", {}).get("theme_state", {})
        for theme, minimum in {"sacrifice": 3, "compassion": 3, "charity": 3, "love": 1, "redemption": 2}.items():
            _add_theme_check(theme_checks, theme_issues, theme_state, theme, minimum)
        issues.extend(theme_issues)

        arc_state = trace.get("final_state", {}).get("character_arc_state", {})
        arc_requirements = {
            "prince_arc": ("arc_qa_failed_prince", ("generous", "sacrificial", "broken", "redeemed")),
            "swallow_arc": ("arc_qa_failed_swallow", ("loyal", "devoted", "dead", "redeemed")),
        }
        for arc_key, (rule_id, required) in arc_requirements.items():
            arc = arc_state.get(arc_key, []) if isinstance(arc_state, dict) else []
            missing = [stage for stage in required if stage not in arc]
            arc_checks.append({"rule_id": rule_id, "arc": arc_key, "status": "PASS" if not missing else "FAIL", "missing": missing})
            if missing:
                arc_issues.append({"status": "FAIL", "rule_id": rule_id, "reason": f"Character arc incomplete: {arc_key}", "expected": list(required), "observed": arc})
        issues.extend(arc_issues)

    if story_continuity_report and story_continuity_report.get("status") == "FAIL":
        issues.append({
            "status": "FAIL",
            "rule_id": "story_continuity_qa_failed",
            "reason": "Story continuity QA found state propagation mismatches",
            "issues": story_continuity_report.get("issues", []),
        })

    if image_vision_report and image_vision_report.get("status") == "FAIL":
        issues.append({
            "status": "FAIL",
            "rule_id": "image_vision_qa_failed",
            "reason": "Image vision QA found visual state mismatches",
            "issues": image_vision_report.get("issues", []),
        })
    if duration_structure_qa_report and duration_structure_qa_report.get("status") == "FAIL":
        issues.append({"status": "FAIL", "rule_id": "duration_structure_qa_failed", "reason": "Duration Structure QA found scene-count, beat, or scene-duration problems", "issues": duration_structure_qa_report.get("issues", [])})
    if repetition_qa_report and repetition_qa_report.get("status") == "FAIL":
        issues.append({"status": "FAIL", "rule_id": "repetition_qa_failed", "reason": "Repetition QA found repeated narration, scene purpose, or visual goals", "issues": repetition_qa_report.get("issues", [])})
    if image_story_alignment_report and image_story_alignment_report.get("status") == "FAIL":
        issues.append({"status": "FAIL", "rule_id": "image_story_alignment_qa_failed", "reason": "Image-Story Alignment QA found mismatch between narration, prompt, blueprint, or generated image", "issues": image_story_alignment_report.get("issues", [])})
    if character_consistency_report and character_consistency_report.get("status") == "FAIL":
        issues.append({
            "status": "FAIL",
            "rule_id": "character_consistency_qa_failed",
            "reason": "Character consistency QA found cross-scene mismatches",
            "issues": character_consistency_report.get("issues", []),
        })
    if state_drift_report and state_drift_report.get("status") == "FAIL":
        issues.append({
            "status": "FAIL",
            "rule_id": "state_drift_qa_failed",
            "reason": "State Drift QA found actual image state restoration/mismatch",
            "issues": state_drift_report.get("issues", []),
        })
    if object_lifetime_qa_report and object_lifetime_qa_report.get("status") == "FAIL":
        issues.append({
            "status": "FAIL",
            "rule_id": "object_lifetime_qa_failed",
            "reason": "Object Lifetime QA found object disappearance/restoration/duplication drift",
            "issues": object_lifetime_qa_report.get("issues", []),
        })
    if scene_transition_qa_report and scene_transition_qa_report.get("status") == "FAIL":
        issues.append({
            "status": "FAIL",
            "rule_id": "scene_transition_qa_failed",
            "reason": "Scene Transition QA found unjustified scene-to-scene discontinuity",
            "issues": scene_transition_qa_report.get("issues", []),
        })
    if theme_drift_report and theme_drift_report.get("status") == "FAIL":
        issues.append({
            "status": "FAIL",
            "rule_id": "theme_drift_qa_failed",
            "reason": "Theme Drift QA found scene content contradicting established themes",
            "issues": theme_drift_report.get("issues", []),
        })
    if meaning_qa_report and meaning_qa_report.get("status") == "FAIL":
        issues.append({
            "status": "FAIL",
            "rule_id": "meaning_qa_failed",
            "reason": "Meaning QA found incomplete literary meaning",
            "issues": meaning_qa_report.get("meaning_issues", []),
        })
    if callback_qa_report and callback_qa_report.get("status") == "FAIL":
        issues.append({
            "status": "FAIL",
            "rule_id": "callback_resolution_qa_failed",
            "reason": "Callback Resolution QA found unresolved setup/payoff",
            "issues": callback_qa_report.get("callback_issues", []),
        })
    if emotion_qa_report and emotion_qa_report.get("status") == "FAIL":
        issues.append({
            "status": "FAIL",
            "rule_id": "emotion_qa_failed",
            "reason": "Emotion QA found incomplete emotion flow",
            "issues": emotion_qa_report.get("emotion_issues", []),
        })
    if symbol_visual_consistency_report and symbol_visual_consistency_report.get("status") == "FAIL":
        issues.append({
            "status": "FAIL",
            "rule_id": "symbol_visual_consistency_qa_failed",
            "reason": "Symbol Visual Consistency QA found visual symbol drift",
            "issues": symbol_visual_consistency_report.get("issues", []),
        })
    if director_composition_qa_report and director_composition_qa_report.get("status") == "FAIL":
        issues.append({
            "status": "FAIL",
            "rule_id": "director_composition_qa_failed",
            "reason": "Director Composition QA found unclear staging or composition",
            "issues": director_composition_qa_report.get("issues", []),
        })
    if visual_style_drift_report and visual_style_drift_report.get("status") == "FAIL":
        issues.append({
            "status": "FAIL",
            "rule_id": "visual_style_drift_qa_failed",
            "reason": "Visual Style Drift QA found cross-scene style inconsistency",
            "issues": visual_style_drift_report.get("issues", []),
        })
    linked_director_reports = {
        "event_dependency_failed": (event_dependency_report, "Event Dependency Graph found missing or out-of-order causal story events"),
        "story_density_failed": (story_density_report, "Story Density QA found information load mismatched to duration"),
        "scene_purpose_failed": (scene_purpose_report, "Scene Purpose QA found duplicate or empty scene purpose"),
        "director_memory_failed": (director_memory_report, "Director Memory Engine found unusable scene memory constraints"),
        "scene_diversity_failed": (scene_diversity_report, "Scene Diversity QA found repetitive camera, color, emotion, composition, or background patterns"),
        "visual_coverage_failed": (visual_coverage_report, "Visual Coverage QA found whole-video visual imbalance or missing required objects"),
        "cinematic_score_failed": (score_report, "Cinematic Score Engine found score below required floor"),
        "shot_plan_failed": (shot_plan_report, "Shot Planner found unsuitable camera planning"),
        "emotion_curve_failed": (emotion_curve_report, "Emotion Curve Engine found unnatural emotional flow"),
        "narrative_pacing_failed": (narrative_pacing_report, "Narrative Pacing Engine found rhythm problems"),
        "visual_memory_failed": (visual_memory_report, "Visual Memory Engine found cross-scene visual memory problems"),
        "director_report_failed": (director_report, "Movie Director Report found director-level failures"),
    }
    for rule_id, (report, reason) in linked_director_reports.items():
        if report and report.get("status") == "FAIL":
            issues.append({"status": "FAIL", "rule_id": rule_id, "reason": reason, "issues": report.get("issues", [])})

    return {
        "status": "FAIL" if issues else "PASS",
        "ruleset": ruleset,
        "checks": checks,
        "callback_checks": callback_checks,
        "callback_issues": callback_issues,
        "consequence_checks": consequence_checks,
        "consequence_issues": consequence_issues,
        "theme_checks": theme_checks,
        "theme_issues": theme_issues,
        "arc_checks": arc_checks,
        "arc_issues": arc_issues,
        "issues": issues,
        "missing_events": missing_events,
        "state_summary": trace.get("final_state", {}),
        "linked_reports": {
            "story_continuity_qa_status": story_continuity_report.get("status") if story_continuity_report else None,
            "image_vision_qa_status": image_vision_report.get("status") if image_vision_report else None,
            "duration_structure_qa_status": duration_structure_qa_report.get("status") if duration_structure_qa_report else None,
            "repetition_qa_status": repetition_qa_report.get("status") if repetition_qa_report else None,
            "image_story_alignment_status": image_story_alignment_report.get("status") if image_story_alignment_report else None,
            "character_consistency_qa_status": character_consistency_report.get("status") if character_consistency_report else None,
            "state_drift_qa_status": state_drift_report.get("status") if state_drift_report else None,
            "object_lifetime_qa_status": object_lifetime_qa_report.get("status") if object_lifetime_qa_report else None,
            "scene_transition_qa_status": scene_transition_qa_report.get("status") if scene_transition_qa_report else None,
            "theme_drift_qa_status": theme_drift_report.get("status") if theme_drift_report else None,
            "meaning_qa_status": meaning_qa_report.get("status") if meaning_qa_report else None,
            "callback_qa_status": callback_qa_report.get("status") if callback_qa_report else None,
            "emotion_qa_status": emotion_qa_report.get("status") if emotion_qa_report else None,
            "symbol_visual_consistency_status": symbol_visual_consistency_report.get("status") if symbol_visual_consistency_report else None,
            "director_composition_qa_status": director_composition_qa_report.get("status") if director_composition_qa_report else None,
            "visual_style_drift_status": visual_style_drift_report.get("status") if visual_style_drift_report else None,
            "event_dependency_status": event_dependency_report.get("status") if event_dependency_report else None,
            "story_density_status": story_density_report.get("status") if story_density_report else None,
            "scene_purpose_status": scene_purpose_report.get("status") if scene_purpose_report else None,
            "director_memory_status": director_memory_report.get("status") if director_memory_report else None,
            "scene_diversity_status": scene_diversity_report.get("status") if scene_diversity_report else None,
            "visual_coverage_status": visual_coverage_report.get("status") if visual_coverage_report else None,
            "cinematic_score_status": score_report.get("status") if score_report else None,
            "scene_importance_status": scene_importance_report.get("status") if scene_importance_report else None,
            "shot_plan_status": shot_plan_report.get("status") if shot_plan_report else None,
            "emotion_curve_status": emotion_curve_report.get("status") if emotion_curve_report else None,
            "narrative_pacing_status": narrative_pacing_report.get("status") if narrative_pacing_report else None,
            "visual_memory_status": visual_memory_report.get("status") if visual_memory_report else None,
            "director_report_status": director_report.get("status") if director_report else None,
        },
        "event_sequence": [{"type": event.get("type"), "scene_number": event.get("scene_number")} for event in events],
    }
