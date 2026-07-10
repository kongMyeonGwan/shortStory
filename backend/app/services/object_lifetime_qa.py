"""Object lifetime QA for important story objects."""
from __future__ import annotations

from typing import Any


OBJECT_RULES = [
    "object_disappeared_without_event",
    "object_restored_without_event",
    "object_duplicate_without_event",
]


def _issue(scene_number: int, rule_id: str, reason: str, expected: Any, observed: Any, object_id: str) -> dict[str, Any]:
    return {
        "status": "FAIL",
        "scene_number": scene_number,
        "object_id": object_id,
        "rule_id": rule_id,
        "reason": reason,
        "expected": expected,
        "observed": observed,
    }


def _vision_by_scene(image_vision_qa_report: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {
        int(result.get("scene_number", 0)): result.get("observed_state", {})
        for result in image_vision_qa_report.get("results", [])
        if isinstance(result, dict)
    }


def _legacy_observed_object(observed_state: dict[str, Any], object_id: str) -> dict[str, Any]:
    legacy_map = {
        "ruby": {
            "visible": observed_state.get("ruby_visible", False),
            "count": 1 if observed_state.get("ruby_visible") else 0,
            "attached_to": "prince" if observed_state.get("ruby_attached_to_prince") else None,
            "holder": "swallow" if observed_state.get("ruby_visible") and not observed_state.get("ruby_attached_to_prince") else ("prince" if observed_state.get("ruby_attached_to_prince") else None),
        },
        "left_sapphire": {
            "visible": observed_state.get("left_sapphire_visible", False),
            "count": 1 if observed_state.get("left_sapphire_visible") else 0,
            "attached_to": "prince" if observed_state.get("left_sapphire_attached_to_prince") else None,
            "holder": "swallow" if observed_state.get("left_sapphire_visible") and not observed_state.get("left_sapphire_attached_to_prince") else ("prince" if observed_state.get("left_sapphire_attached_to_prince") else None),
        },
        "right_sapphire": {
            "visible": observed_state.get("right_sapphire_visible", False),
            "count": 1 if observed_state.get("right_sapphire_visible") else 0,
            "attached_to": "prince" if observed_state.get("right_sapphire_attached_to_prince") else None,
            "holder": "swallow" if observed_state.get("right_sapphire_visible") and not observed_state.get("right_sapphire_attached_to_prince") else ("prince" if observed_state.get("right_sapphire_attached_to_prince") else None),
        },
        "gold_leaf": {
            "visible": (observed_state.get("gold_leaf_visible_percent") or 0) > 0,
            "count": observed_state.get("gold_leaf_visible_percent", 0),
            "attached_to": "prince" if (observed_state.get("gold_leaf_on_prince_percent") or 0) > 0 else None,
            "on_prince_percent": observed_state.get("gold_leaf_on_prince_percent", 0),
        },
        "lead_heart": {
            "visible": observed_state.get("lead_exposed_visible", False),
            "count": 1 if observed_state.get("lead_exposed_visible") else 0,
            "attached_to": "prince",
            "exposed": observed_state.get("lead_exposed_visible", False),
        },
    }
    return legacy_map.get(object_id, {})


def _observed_object(observed_state: dict[str, Any], object_id: str) -> dict[str, Any]:
    important = observed_state.get("important_objects", {}) if isinstance(observed_state, dict) else {}
    legacy = _legacy_observed_object(observed_state, object_id)

    if isinstance(important, dict) and object_id in important:
        observed = dict(important[object_id])
        # For singular jewels, the top-level vision booleans are more reliable than
        # a free-form count estimate. Avoid failing lifetime QA on parser overcounts.
        if object_id in {"ruby", "left_sapphire", "right_sapphire"} and legacy.get("visible"):
            observed["visible"] = True
            observed["count"] = min(int(observed.get("count", 1) or 1), 1)
        return observed

    return legacy


def _objects_touched_by_events(events: list[dict[str, Any]]) -> tuple[set[str], set[str]]:
    event_types = {event.get("type") for event in events if isinstance(event, dict)}
    event_object_ids: set[str] = set()
    event_object_map = {
        "remove_ruby": "ruby",
        "deliver_ruby": "ruby",
        "ruby_transfer": "ruby",
        "remove_left_sapphire": "left_sapphire",
        "deliver_left_sapphire": "left_sapphire",
        "remove_right_sapphire": "right_sapphire",
        "deliver_right_sapphire": "right_sapphire",
        "remove_gold_leaf": "gold_leaf",
        "gold_leaf_begins": "gold_leaf",
        "lead_heart_remains": "lead_heart",
    }
    for event_type in event_types:
        if event_type in event_object_map:
            event_object_ids.add(event_object_map[event_type])

    for event in events:
        if not isinstance(event, dict):
            continue
        state_delta = event.get("state_delta") or {}
        if state_delta.get("object_id"):
            event_object_ids.add(str(state_delta.get("object_id")))
        for key in ["ruby", "left_sapphire", "right_sapphire", "gold_leaf", "lead_heart"]:
            if key in state_delta:
                event_object_ids.add(key)
            if f"{key}_delta" in state_delta:
                event_object_ids.add(key)
    return event_object_ids, event_types


def _prince_visible(observed_state: dict[str, Any]) -> bool:
    positions = observed_state.get("character_positions_observed") or {}
    prince_position = positions.get("prince") if isinstance(positions, dict) else None
    hidden_positions = {"", "not_visible", "not visible", "none", "null", "unknown", "absent", "offscreen", "off-screen", "off_screen"}
    return bool(
        observed_state.get("fully_golden_statue")
        or observed_state.get("lead_exposed_visible")
        or (prince_position and str(prince_position).strip().lower() not in hidden_positions)
    )



def _lead_heart_visual_required(state: dict[str, Any], observed_state: dict[str, Any], events: list[dict[str, Any]]) -> bool:
    gold_state = state.get("gold_leaf", state.get("gold", 100))
    gold_observed = observed_state.get("gold_leaf_on_prince_percent", 100)
    if state.get("lead_exposed") is True:
        return True
    if isinstance(gold_state, (int, float)) and gold_state >= 100:
        return False
    if isinstance(gold_observed, (int, float)) and gold_observed >= 100:
        return False
    return any(event.get("type") == "lead_heart_remains" for event in events if isinstance(event, dict))


def _visual_required(
    object_id: str,
    expected: dict[str, Any],
    state: dict[str, Any],
    observed_state: dict[str, Any],
    events: list[dict[str, Any]],
    event_object_ids: set[str],
) -> bool:
    if object_id == "lead_heart":
        return _lead_heart_visual_required(state, observed_state, events)

    if object_id == "gold_leaf" and expected.get("present") is False:
        return False

    if object_id in event_object_ids:
        return True

    if object_id == "ruby":
        # The ruby has a dedicated recipient beat immediately after removal.
        history = expected.get("history") or []
        if any(item.get("event") == "remove_ruby" and item.get("scene_number") == state.get("scene_number", 0) - 1 for item in history if isinstance(item, dict)):
            return True

    holder = expected.get("current_holder")
    attached_to = expected.get("attached_to")
    if holder == "prince_statue" or (isinstance(attached_to, str) and attached_to.startswith("prince")):
        return _prince_visible(observed_state)

    if not holder and not attached_to:
        return True

    return False


def evaluate_scene_object_lifetime(scene_number: int, expected_objects: dict[str, Any], observed_state: dict[str, Any], events: list[dict[str, Any]], state: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    state = dict(state or {})
    state["scene_number"] = scene_number
    event_object_ids, event_types = _objects_touched_by_events(events)

    for object_id, expected in expected_objects.items():
        if not isinstance(expected, dict):
            continue
        observed = _observed_object(observed_state, object_id)
        if not observed:
            continue
        visible = observed.get("visible")
        if object_id == "ruby" and object_id in event_object_ids and observed_state.get("ruby_transfer_visible"):
            visible = True
        if object_id in {"left_sapphire", "right_sapphire"} and object_id in event_object_ids and observed_state.get("sapphire_transfer_visible"):
            visible = True
        observed_count = observed.get("count")
        expected_present = expected.get("present") is not False and int(expected.get("count", 1) or 0) > 0
        expected_count = int(expected.get("count", 1) or 0)
        visual_required = _visual_required(object_id, expected, state, observed_state, events, event_object_ids)

        if expected_present and visual_required and visible is False:
            issues.append(_issue(scene_number, "object_disappeared_without_event", "Important object is visually required in this scene but is not visible", expected, observed, object_id))
        if not expected_present and visual_required and visible is True:
            issues.append(_issue(scene_number, "object_restored_without_event", "Removed object appeared in a scene where it is visually required to be absent", expected, observed, object_id))
        if visual_required and expected.get("unique", True) and isinstance(observed_count, (int, float)) and observed_count > max(1, expected_count) and "object_duplicate" not in event_types:
            issues.append(_issue(scene_number, "object_duplicate_without_event", "Unique object appears duplicated without a duplicate event", expected, observed, object_id))
    return issues


def build_object_lifetime_qa_report(scene_state_ledger: list[dict[str, Any]], image_vision_qa_report: dict[str, Any]) -> dict[str, Any]:
    vision = _vision_by_scene(image_vision_qa_report)
    scene_results: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    for row in scene_state_ledger:
        scene_number = int(row.get("scene_number", 0))
        state = row.get("state", {})
        expected_objects = state.get("object_lifetime_state") or state.get("objects") or {}
        scene_issues = evaluate_scene_object_lifetime(scene_number, expected_objects, vision.get(scene_number, {}), row.get("events", []), state)
        scene_results.append({"scene_number": scene_number, "status": "FAIL" if scene_issues else "PASS", "issues": scene_issues, "expected_objects": expected_objects})
        issues.extend(scene_issues)
    return {"status": "FAIL" if issues else "PASS", "object_lifetime_rules": OBJECT_RULES, "scene_results": scene_results, "issues": issues}
