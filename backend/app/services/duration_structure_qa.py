"""Duration Structure QA — validates scene count, beat coverage, scene duration,
and story expansion quality against the duration-aware blueprint.

This QA module ensures that longer durations result in genuinely expanded
stories (not just padded versions of the 60-second version).
"""
from __future__ import annotations

from collections import Counter
from typing import Any

from app.models import Script
from app.services.duration_scaling_engine import calculate_target_scene_count


_ACTS = ("beginning", "middle", "ending")


def _issue(rule_id: str, reason: str, expected: Any = None, observed: Any = None, scene_number: int | None = None) -> dict[str, Any]:
    issue = {"status": "FAIL", "rule_id": rule_id, "reason": reason, "expected": expected, "observed": observed}
    if scene_number is not None:
        issue["scene_number"] = scene_number
    return issue


def _duration_band(duration_seconds: int) -> tuple[int, int]:
    """Return (min, max) acceptable scene count for a given duration."""
    target = calculate_target_scene_count(duration_seconds)
    if duration_seconds <= 65:
        return max(3, target - 1), min(11, target + 1)
    if duration_seconds <= 80:
        return 11, 13
    if duration_seconds <= 140:
        return 18, 22
    if duration_seconds <= 200:
        return 27, 32
    # Long-form (> 200s): accept a band around the (now duration-scaled) target
    # so 10-15 min videos aren't rejected for having more than 40 scenes.
    return max(36, target - 4), target + 4


def _event_positions(trace: dict[str, Any]) -> dict[str, int]:
    """Extract event → first scene number mapping from story state trace."""
    positions: dict[str, int] = {}
    for scene in trace.get("scene_states", []) or []:
        scene_number = int(scene.get("scene_number", 0) or 0)
        for event in scene.get("events", []) or []:
            event_type = event.get("type")
            if event_type and event_type not in positions:
                positions[str(event_type)] = scene_number
    return positions


def _unique_narration_content_ratio(script: Script) -> float:
    """Measure how unique each scene's narration is compared to all others.

    Returns a ratio 0.0–1.0 where 1.0 means all scenes are completely distinct.
    """
    import re
    narrations = []
    for scene in script.scenes:
        norm = re.sub(r"\*\*", "", scene.narration or "").lower()
        norm = re.sub(r"[^0-9a-z가-힣\s]", " ", norm)
        norm = re.sub(r"\s+", " ", norm).strip()
        narrations.append(set(norm.split()))

    if len(narrations) <= 1:
        return 1.0

    total_pairs = 0
    unique_pairs = 0
    for i in range(len(narrations)):
        for j in range(i + 1, len(narrations)):
            total_pairs += 1
            union = narrations[i] | narrations[j]
            intersection = narrations[i] & narrations[j]
            if union:
                jaccard = len(intersection) / len(union)
                if jaccard < 0.50:  # Less than 50% overlap = unique
                    unique_pairs += 1
            else:
                unique_pairs += 1

    return unique_pairs / max(1, total_pairs)


def _expected_act_distribution(story_blueprint: dict[str, Any]) -> dict[str, int]:
    qa = story_blueprint.get("qa_expectations", {}) or {}
    duration_plan = story_blueprint.get("duration_plan", {}) or {}
    expected = qa.get("act_distribution") or duration_plan.get("act_distribution") or {}
    return {act: int(expected.get(act, 0) or 0) for act in _ACTS if expected.get(act) is not None}


def _validate_expanded_scene_contract(
    beats: list[Any],
    story_blueprint: dict[str, Any],
    qa_expectations: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Validate parent beat, scene role, and 25/50/25 act distribution metadata."""
    issues: list[dict[str, Any]] = []
    blueprint_beats = story_blueprint.get("blueprint_beats", []) or []
    parent_ids = {str(beat.get("beat_id")) for beat in blueprint_beats if isinstance(beat, dict) and beat.get("beat_id")}
    require_parent = bool(qa_expectations.get("require_parent_beat_id") or parent_ids)
    require_role = bool(qa_expectations.get("require_scene_role") or story_blueprint.get("duration_plan"))
    expected_distribution = _expected_act_distribution(story_blueprint)
    observed_distribution: Counter[str] = Counter()

    for index, beat in enumerate(beats, start=1):
        if not isinstance(beat, dict):
            continue
        parent_beat_id = str(beat.get("parent_beat_id") or "").strip()
        scene_role = str(beat.get("scene_role") or "").strip()
        act = str(beat.get("act") or "").strip()

        if require_parent and not parent_beat_id:
            issues.append(_issue(
                "duration_missing_parent_beat_id",
                "Expanded scene is missing parent_beat_id",
                "parent_beat_id referencing blueprint_beats",
                beat,
                index,
            ))
        elif parent_ids and parent_beat_id and parent_beat_id not in parent_ids:
            issues.append(_issue(
                "duration_invalid_parent_beat_id",
                "Expanded scene parent_beat_id does not exist in blueprint_beats",
                sorted(parent_ids),
                parent_beat_id,
                index,
            ))

        if require_role and not scene_role:
            issues.append(_issue(
                "duration_missing_scene_role",
                "Expanded scene is missing scene_role",
                "one of event/emotion/symbol/visual_lingering",
                beat,
                index,
            ))

        if expected_distribution:
            if act not in _ACTS:
                issues.append(_issue(
                    "duration_missing_act",
                    "Expanded scene is missing a valid beginning/middle/ending act",
                    list(_ACTS),
                    act or None,
                    index,
                ))
            else:
                observed_distribution[act] += 1

    if expected_distribution:
        observed = {act: int(observed_distribution.get(act, 0)) for act in _ACTS}
        expected = {act: int(expected_distribution.get(act, 0)) for act in _ACTS}
        if observed != expected:
            issues.append(_issue(
                "duration_act_distribution_mismatch",
                "Duration structure deviates from required 25% / 50% / 25% beginning/middle/ending distribution",
                expected,
                observed,
            ))
    return issues, {act: int(observed_distribution.get(act, 0)) for act in _ACTS}


def build_duration_structure_qa_report(
    story_blueprint: dict[str, Any],
    script: Script,
    story_state_trace: dict[str, Any] | None = None,
    audio_results: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a comprehensive duration structure QA report.

    Checks:
    1. Scene count matches blueprint target (within band)
    2. Blueprint beat count matches target
    3. Long-form requires enough distinct beat types
    4. Long-form scene count must not collapse to short-form
    5. Event order matches blueprint
    6. Per-scene duration within bounds (3.0s–9.0s)
    7. Content uniqueness ratio for long-form
    8. Distinct events count for long-form
    9. Expanded scenes have parent_beat_id and scene_role
    10. Expanded scenes follow 25/50/25 beginning/middle/ending structure
    """
    issues: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    scene_results: list[dict[str, Any]] = []
    duration_seconds = int(story_blueprint.get("duration_seconds", 60) or 60)
    # Scene-count band follows the EFFECTIVE duration (duration × speed) so it agrees
    # with the blueprint's speed-aware target_scene_count.
    effective_seconds = int(story_blueprint.get("effective_seconds", duration_seconds) or duration_seconds)
    target_count = int(story_blueprint.get("target_scene_count", calculate_target_scene_count(effective_seconds)) or 0)
    actual_count = len(script.scenes)
    low, high = _duration_band(effective_seconds)

    # Check 1: Blueprint target within duration band
    if target_count < low or target_count > high:
        issues.append(_issue(
            "duration_scene_count_out_of_band",
            "Blueprint target scene count is outside duration band",
            {"min": low, "max": high}, target_count
        ))

    # Check 2: Actual script matches blueprint target
    if actual_count != target_count:
        issues.append(_issue(
            "duration_scene_count_mismatch",
            "Generated script scene count does not match blueprint",
            target_count, actual_count
        ))

    # Check 3: Blueprint beat count integrity
    beats = story_blueprint.get("beats", []) or []
    if len(beats) != target_count:
        issues.append(_issue(
            "duration_blueprint_beat_missing",
            "Blueprint beat count does not match target scene count",
            target_count, len(beats)
        ))

    qa_expectations = story_blueprint.get("qa_expectations", {}) or {}
    contract_issues, observed_act_distribution = _validate_expanded_scene_contract(beats, story_blueprint, qa_expectations)
    issues.extend(contract_issues)

    # Check 4: Long-form requires distinct beat types
    beat_types = {beat.get("beat_type") for beat in beats if isinstance(beat, dict)}
    min_distinct_beat_types = qa_expectations.get("min_distinct_beat_types", 5 if duration_seconds >= 120 else 3)
    if len(beat_types) < min_distinct_beat_types:
        issues.append(_issue(
            "duration_story_underexpanded",
            f"Long-form story does not contain enough distinct beat types (need >= {min_distinct_beat_types})",
            f">={min_distinct_beat_types} distinct beat types",
            sorted(beat_types)
        ))

    # Check 5: Long-form should not collapse to short-form scene count
    if duration_seconds >= 120 and target_count <= 12:
        issues.append(_issue(
            "duration_story_underexpanded",
            "Long duration collapsed to short-form scene count",
            "more than 12 scenes", target_count
        ))

    # Check 6: Event order from story state trace
    positions = _event_positions(story_state_trace or {})
    expected_order = [
        event for event in qa_expectations.get("expected_order", [])
        if event and event not in {"opening_hook", "prince_intro", "city_observation", "world_intro"}
    ]
    last_seen = -1
    for event in expected_order:
        if event not in positions:
            continue
        if positions[event] < last_seen:
            issue = _issue(
                "duration_beat_order_broken",
                "Story event order broke blueprint order",
                expected_order, positions
            )
            if duration_seconds <= 65 and isinstance(story_state_trace, dict) and story_state_trace.get("ruleset"):
                issue["status"] = "WARN"
                warnings.append(issue)
            else:
                issues.append(issue)
            break
        last_seen = positions[event]

    # Check 7: Distinct events count for long-form
    min_distinct_events = qa_expectations.get("min_distinct_events", 5)
    distinct_events = {beat.get("event") for beat in beats if isinstance(beat, dict) and beat.get("event")}
    if len(distinct_events) < min_distinct_events:
        issues.append(_issue(
            "duration_insufficient_distinct_events",
            f"Blueprint has fewer distinct events than required for {duration_seconds}s",
            f">={min_distinct_events} distinct events",
            {"count": len(distinct_events), "events": sorted(distinct_events)}
        ))

    # Check 8: Content uniqueness ratio for long-form (>= 120s)
    if duration_seconds >= 120 and actual_count >= 10:
        uniqueness = _unique_narration_content_ratio(script)
        if uniqueness < 0.60:
            issues.append(_issue(
                "duration_content_too_repetitive",
                f"Long-form content uniqueness ratio {uniqueness:.2f} is below threshold 0.60",
                ">=0.60 uniqueness ratio",
                round(uniqueness, 3)
            ))
        elif uniqueness < 0.75:
            warnings.append({
                "status": "WARN",
                "rule_id": "duration_content_uniqueness_warning",
                "reason": f"Content uniqueness ratio {uniqueness:.2f} is low for long-form",
                "observed": round(uniqueness, 3)
            })

    # Per-scene duration validation
    actual_duration_by_scene = {}
    if audio_results:
        for index, audio in enumerate(audio_results, start=1):
            actual_duration_by_scene[index] = float(audio.get("duration", 0) or 0)

    for scene in script.scenes:
        scene_number = int(scene.scene_number)
        beat = beats[scene_number - 1] if scene_number - 1 < len(beats) else {}
        expected_duration = float(
            beat.get("expected_duration_seconds", story_blueprint.get("scene_duration_target", 6.0)) or 6.0
        ) if isinstance(beat, dict) else 6.0
        observed_duration = actual_duration_by_scene.get(
            scene_number,
            float(getattr(scene, "duration_hint", expected_duration) or expected_duration)
        )
        scene_issues: list[dict[str, Any]] = []
        hard_min = qa_expectations.get("scene_duration_hard_min", 3.0)
        hard_max = qa_expectations.get("scene_duration_hard_max", 9.0)

        if observed_duration < hard_min:
            scene_issues.append(_issue(
                "scene_duration_too_short",
                "Scene duration is too short for stable pacing",
                f">={hard_min}", observed_duration, scene_number
            ))
        if observed_duration > hard_max:
            scene_issues.append(_issue(
                "scene_duration_too_long",
                "Scene duration is too long and may cause pacing collapse",
                f"<={hard_max}", observed_duration, scene_number
            ))
        if not scene_issues and (observed_duration < 4.5 or observed_duration > 7.5):
            warnings.append({
                "status": "WARN",
                "rule_id": "scene_duration_warning",
                "scene_number": scene_number,
                "reason": "Scene duration is outside preferred 4.5-7.5s band",
                "observed": observed_duration,
            })
        issues.extend(scene_issues)
        scene_results.append({
            "scene_number": scene_number,
            "status": "FAIL" if scene_issues else "PASS",
            "expected_duration_seconds": expected_duration,
            "observed_duration_seconds": observed_duration,
            "beat": beat,
            "issues": scene_issues,
        })

    longform_checks = {
        "duration_seconds": duration_seconds,
        "target_scene_count": target_count,
        "actual_scene_count": actual_count,
        "distinct_beat_types": sorted(str(item) for item in beat_types if item),
        "distinct_events": sorted(str(item) for item in distinct_events if item),
        "expected_act_distribution": _expected_act_distribution(story_blueprint),
        "observed_act_distribution": observed_act_distribution,
        "longform": duration_seconds >= 120,
    }

    return {
        "status": "FAIL" if issues else "PASS",
        "scene_results": scene_results,
        "issues": issues,
        "warnings": warnings,
        "longform_checks": longform_checks,
        "summary": {
            "duration_seconds": duration_seconds,
            "target_scene_count": target_count,
            "actual_scene_count": actual_count,
        },
    }
