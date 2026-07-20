"""Story Density QA — validate information load against target duration."""
from __future__ import annotations

from typing import Any

from app.models import Script


_SETUP_EVENTS = {"opening_hook", "world_intro", "prince_intro", "city_observation"}


def _issue(rule_id: str, reason: str, expected: Any = None, observed: Any = None, scene_number: int | None = None) -> dict[str, Any]:
    issue = {"status": "FAIL", "rule_id": rule_id, "reason": reason, "expected": expected, "observed": observed}
    if scene_number is not None:
        issue["scene_number"] = scene_number
    return issue


def _trace_unique(trace: dict[str, Any] | None, state_key: str) -> set[str]:
    final_state = (trace or {}).get("final_state", {}) if isinstance(trace, dict) else {}
    state = final_state.get(state_key, {}) if isinstance(final_state, dict) else {}
    if isinstance(state, dict):
        return {str(key) for key, value in state.items() if value}
    if isinstance(state, list):
        return {str(item) for item in state if item}
    return set()


def _scene_event_counts(trace: dict[str, Any] | None) -> dict[int, int]:
    counts: dict[int, int] = {}
    for scene in (trace or {}).get("scene_states", []) or []:
        scene_number = int(scene.get("scene_number", 0) or 0)
        counts[scene_number] = len(scene.get("events", []) or [])
    return counts


def _expected_band(story_plan: dict[str, Any], story_blueprint: dict[str, Any]) -> dict[str, int]:
    density = story_plan.get("density_expectations") or story_blueprint.get("density_expectations") or story_blueprint.get("qa_expectations", {}).get("density_expectations") or {}
    if density:
        return {"min": int(density.get("min_information_units", 0) or 0), "max": int(density.get("max_information_units", 999) or 999)}
    duration = int(story_blueprint.get("duration_seconds", 60) or 60)
    if duration <= 65:
        return {"min": 5, "max": 13}
    if duration <= 95:
        return {"min": 8, "max": 16}
    if duration <= 150:
        return {"min": 12, "max": 24}
    if duration <= 200:
        return {"min": 15, "max": 32}
    if duration <= 300:
        return {"min": 18, "max": 42}
    # Long-form (> 300s): scale with duration to match _density_expectations.
    return {"min": int(round(duration / 18.0)), "max": int(round(duration / 7.0))}


def build_story_density_report(
    story_plan: dict[str, Any],
    story_blueprint: dict[str, Any],
    script: Script,
    story_state_trace: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a report comparing story information units to target duration."""
    beats = [beat for beat in story_blueprint.get("beats", []) or [] if isinstance(beat, dict)]
    unique_events = {str(beat.get("event")) for beat in beats if beat.get("event") and beat.get("event") not in _SETUP_EVENTS}
    unique_parents = {str(beat.get("parent_beat_id")) for beat in beats if beat.get("parent_beat_id")}
    consequences = _trace_unique(story_state_trace, "consequence_state")
    callbacks = _trace_unique(story_state_trace, "callback_state")
    symbols = _trace_unique(story_state_trace, "symbol_state")
    themes = _trace_unique(story_state_trace, "theme_state")
    purpose_signatures = {
        "|".join([
            str(beat.get("scene_role", "")),
            str(beat.get("event", "")),
            str(beat.get("emotional_purpose", "")),
            str(beat.get("visual_anchor", "")),
        ])
        for beat in beats
    }

    # Primary density is the number of distinct scene-level story functions.
    # Trace buckets add only a small bonus because a single event can update
    # several state machines at once; counting every state key would overpack
    # otherwise healthy 60-second stories.
    state_bonus = min(len(consequences) + len(callbacks) + len(symbols) + len(themes), 4) * 0.25
    information_units = max(len(unique_events), len(unique_parents), len(purpose_signatures)) + state_bonus
    band = _expected_band(story_plan, story_blueprint)
    issues: list[dict[str, Any]] = []
    scene_results: list[dict[str, Any]] = []

    if information_units < band["min"]:
        issues.append(_issue(
            "story_density_too_sparse",
            "Story information load is too low for the requested duration",
            band,
            information_units,
        ))
    if information_units > band["max"]:
        issues.append(_issue(
            "story_density_overpacked",
            "Story information load is too high for the requested duration",
            band,
            information_units,
        ))

    max_units_per_scene = float((story_plan.get("density_expectations") or {}).get("max_units_per_scene", 2.0) or 2.0)
    trace_counts = _scene_event_counts(story_state_trace)
    for scene in script.scenes:
        scene_number = int(scene.scene_number)
        beat = beats[scene_number - 1] if scene_number - 1 < len(beats) else {}
        units = 1.0
        if beat.get("scene_role") in {"event", "symbol"}:
            units += 0.5
        trace_event_count = trace_counts.get(scene_number, 0)
        units += float(trace_event_count) * 0.25
        scene_issues: list[dict[str, Any]] = []
        if trace_event_count >= 5 or units > max_units_per_scene:
            scene_issues.append(_issue(
                "scene_information_overload",
                "Scene carries too many information units for stable short-form pacing",
                f"<={max_units_per_scene}",
                units,
                scene_number,
            ))
        issues.extend(scene_issues)
        scene_results.append({"scene_number": scene_number, "information_units": units, "status": "FAIL" if scene_issues else "PASS", "issues": scene_issues})

    return {
        "status": "FAIL" if issues else "PASS",
        "duration_seconds": story_blueprint.get("duration_seconds"),
        "information_units": round(information_units, 2),
        "expected_band": band,
        "scene_results": scene_results,
        "issues": issues,
        "summary": {
            "unique_events": len(unique_events),
            "unique_parent_beats": len(unique_parents),
            "consequence_count": len(consequences),
            "callback_count": len(callbacks),
            "symbol_count": len(symbols),
            "theme_count": len(themes),
        },
    }
