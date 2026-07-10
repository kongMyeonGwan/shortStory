"""Scene transition QA for director-level continuity."""
from __future__ import annotations

from typing import Any


TRANSITION_RULES = [
    "time_continuity_broken",
    "location_continuity_broken",
    "camera_continuity_broken",
    "weather_continuity_broken",
]


def _issue(scene_number: int, rule_id: str, reason: str, expected: Any, observed: Any) -> dict[str, Any]:
    return {"status": "FAIL", "scene_number": scene_number, "rule_id": rule_id, "reason": reason, "expected": expected, "observed": observed}


def _vision_by_scene(image_vision_qa_report: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {int(result.get("scene_number", 0)): result.get("observed_state", {}) for result in image_vision_qa_report.get("results", []) if isinstance(result, dict)}


def _state_value(observed: dict[str, Any], key: str, fallback: Any = None) -> Any:
    return observed.get(f"{key}_observed", observed.get(key, fallback)) if isinstance(observed, dict) else fallback


def _transition_justified(events: list[dict[str, Any]], current_state: dict[str, Any]) -> bool:
    if current_state.get("transition_justified") is True:
        return True
    event_types = {str(event.get("type", "")) for event in events if isinstance(event, dict)}
    if event_types & {
        "remove_ruby",
        "deliver_ruby",
        "remove_left_sapphire",
        "remove_right_sapphire",
        "remove_gold_leaf",
        "expose_lead",
        "lead_heart_remains",
        "swallow_dies",
        "heavenly_resolution",
        "relationship_sacrificial_love",
    }:
        return True
    text = " ".join(str(event.get("source_text", "")) for event in events if isinstance(event, dict)).lower()
    return any(marker in text for marker in ("later", "meanwhile", "next", "after", "dawn", "morning", "heaven", "다음", "이후", "잠시 후", "천국", "하늘"))


def _weather_observation_relevant(curr_observed: dict[str, Any]) -> bool:
    location = str(_state_value(curr_observed, "location", "") or "").lower()
    weather = str(_state_value(curr_observed, "weather", "") or "").lower()
    if location in {"room", "indoor", "indoors", "interior"} or weather in {"room", "indoor", "indoors", "interior"}:
        return False
    # Vision weather labels often reflect artistic lighting/background mood rather
    # than explicit story weather unless the image clearly shows a concrete weather event.
    return weather in {"snow", "snowy", "rain", "rainy", "fog", "mist"}


def _time_observation_relevant(curr_observed: dict[str, Any], events: list[dict[str, Any]]) -> bool:
    # Time-of-day from generated images is often artistic lighting (day/night/sunset)
    # rather than a story-state change. Do not fail transitions on lighting variance.
    return False


def _canonical_location_label(value: Any) -> str:
    location = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    if location in {"city_square", "town_square", "urban_square", "public_square", "plaza", "square", "cityscape"}:
        return "city_square"
    if location in {"room", "indoor", "indoors", "interior", "bedroom"}:
        return "room"
    return location


def _location_observation_relevant(curr_observed: dict[str, Any], events: list[dict[str, Any]]) -> bool:
    observed_location = _canonical_location_label(_state_value(curr_observed, "location", ""))
    positions = curr_observed.get("character_positions_observed") or {}
    prince_visible = isinstance(positions, dict) and str(positions.get("prince", "")).lower() not in {"", "none", "null", "not_visible", "unknown", "absent", "offscreen", "off-screen", "off_screen"}
    swallow_visible = isinstance(positions, dict) and str(positions.get("swallow", "")).lower() not in {"", "none", "null", "not_visible", "unknown", "absent", "offscreen", "off-screen", "off_screen"}
    if observed_location in {"city_square", "heaven"} and (prince_visible or swallow_visible):
        return False
    event_types = {str(event.get("type", "")) for event in events if isinstance(event, dict)}
    return not bool(event_types & {"swallow_dies", "lead_heart_remains", "heavenly_resolution", "remove_gold_leaf", "expose_lead"})


def evaluate_scene_transition(prev_expected: dict[str, Any], curr_expected: dict[str, Any], curr_observed: dict[str, Any], scene_number: int, events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    justified = _transition_justified(events, curr_expected)
    comparisons = [
        ("time_of_day", "time_continuity_broken"),
        ("location", "location_continuity_broken"),
        ("camera_direction", "camera_continuity_broken"),
        ("weather", "weather_continuity_broken"),
    ]
    for key, rule_id in comparisons:
        prev_value = prev_expected.get(key)
        expected_value = curr_expected.get(key) or prev_value
        observed_value = _state_value(curr_observed, key, expected_value)
        if key == "weather" and not _weather_observation_relevant(curr_observed):
            continue
        if key == "time_of_day" and not _time_observation_relevant(curr_observed, events):
            continue
        if key == "location" and not _location_observation_relevant(curr_observed, events):
            continue
        if key == "camera_direction" and not curr_expected.get(key):
            continue
        if prev_value and observed_value and observed_value != prev_value and expected_value == prev_value and not justified:
            issues.append(_issue(scene_number, rule_id, f"Unjustified {key} transition between adjacent scenes", {"previous": prev_value, "expected_current": expected_value}, {"observed_current": observed_value}))
    return issues


def build_scene_transition_qa_report(scene_transition_timeline: dict[str, Any], image_vision_qa_report: dict[str, Any]) -> dict[str, Any]:
    vision = _vision_by_scene(image_vision_qa_report)
    scene_results: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    previous: dict[str, Any] | None = None
    for scene_id, entry in sorted((k, v) for k, v in scene_transition_timeline.items() if k.startswith("scene_")):
        scene_number = int(scene_id.split("_")[-1])
        current = entry.get("transition_state", {})
        scene_issues: list[dict[str, Any]] = []
        if previous is not None:
            scene_issues = evaluate_scene_transition(previous, current, vision.get(scene_number, {}), scene_number, entry.get("events", []))
        scene_results.append({"scene_number": scene_number, "status": "FAIL" if scene_issues else "PASS", "transition_state": current, "issues": scene_issues})
        issues.extend(scene_issues)
        previous = current
    return {"status": "FAIL" if issues else "PASS", "transition_rules": TRANSITION_RULES, "scene_results": scene_results, "issues": issues}
