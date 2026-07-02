"""Scene Purpose QA — ensure every scene adds a distinct story function."""
from __future__ import annotations

import re
from typing import Any

from app.models import Script


def _norm(value: str) -> str:
    value = re.sub(r"[^0-9a-z가-힣\s]", " ", (value or "").lower())
    return re.sub(r"\s+", " ", value).strip()


def _issue(scene_number: int, rule_id: str, reason: str, expected: Any = None, observed: Any = None) -> dict[str, Any]:
    return {"status": "FAIL", "scene_number": scene_number, "rule_id": rule_id, "reason": reason, "expected": expected, "observed": observed}


def _trace_events_by_scene(trace: dict[str, Any] | None) -> dict[int, list[str]]:
    result: dict[int, list[str]] = {}
    for scene in (trace or {}).get("scene_states", []) or []:
        scene_number = int(scene.get("scene_number", 0) or 0)
        result[scene_number] = [str(event.get("type")) for event in scene.get("events", []) or [] if isinstance(event, dict) and event.get("type")]
    return result


def _purpose_vector(beat: dict[str, Any], scene_events: list[str], seen: dict[str, set[str]]) -> dict[str, bool]:
    event = _norm(str(beat.get("event", "")))
    emotion = _norm(str(beat.get("emotional_purpose") or beat.get("emotion") or ""))
    symbol_items = {_norm(str(item)) for item in beat.get("required_objects", []) or [] if item}
    theme_items = {_norm(str(item)) for item in beat.get("theme_tags", []) or [] if item}
    relationship = "relationship" in _norm(str(beat.get("beat_type", ""))) or "relationship" in _norm(str(beat.get("scene_role", "")))
    visual_anchor = _norm(str(beat.get("visual_anchor") or beat.get("visual_goal") or ""))
    state_change = bool(scene_events)

    return {
        "new_event": bool(event and event not in seen.setdefault("events", set())),
        "new_emotion": bool(emotion and emotion not in seen.setdefault("emotions", set())),
        "new_state_change": state_change,
        "new_symbol": bool(symbol_items - seen.setdefault("symbols", set())),
        "new_theme_progress": bool(theme_items - seen.setdefault("themes", set())),
        "new_relationship_change": bool(relationship),
        "new_visual_anchor": bool(visual_anchor and visual_anchor not in seen.setdefault("visual_anchors", set())),
    }


def _mark_seen(beat: dict[str, Any], seen: dict[str, set[str]]) -> None:
    mappings = {
        "events": [beat.get("event")],
        "emotions": [beat.get("emotional_purpose") or beat.get("emotion")],
        "symbols": beat.get("required_objects", []) or [],
        "themes": beat.get("theme_tags", []) or [],
        "visual_anchors": [beat.get("visual_anchor") or beat.get("visual_goal")],
    }
    for key, values in mappings.items():
        bucket = seen.setdefault(key, set())
        for value in values:
            normed = _norm(str(value or ""))
            if normed:
                bucket.add(normed)


def build_scene_purpose_report(
    story_blueprint: dict[str, Any],
    script: Script,
    story_state_trace: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate that every scene has a non-repeated director/story purpose."""
    beats = [beat for beat in story_blueprint.get("beats", []) or [] if isinstance(beat, dict)]
    trace_events = _trace_events_by_scene(story_state_trace)
    seen: dict[str, set[str]] = {}
    seen_signatures: dict[str, int] = {}
    issues: list[dict[str, Any]] = []
    scene_results: list[dict[str, Any]] = []

    for scene in script.scenes:
        scene_number = int(scene.scene_number)
        beat = beats[scene_number - 1] if scene_number - 1 < len(beats) else {}
        vector = _purpose_vector(beat, trace_events.get(scene_number, []), seen)
        signature = "|".join([
            _norm(str(beat.get("scene_role") or beat.get("beat_type") or "")),
            _norm(str(beat.get("event") or "")),
            _norm(str(beat.get("narrative_purpose") or "")),
            _norm(str(beat.get("visual_anchor") or beat.get("visual_goal") or "")),
        ])
        scene_issues: list[dict[str, Any]] = []
        if not any(vector.values()):
            scene_issues.append(_issue(
                scene_number,
                "scene_purpose_missing_new_information",
                "Scene does not add a new event, emotion, state change, symbol, theme, relationship, or visual meaning",
                "at least one new purpose vector flag",
                vector,
            ))
        if signature and signature in seen_signatures:
            scene_issues.append(_issue(
                scene_number,
                "scene_purpose_repeated",
                "Scene purpose signature repeats an earlier scene",
                "unique scene purpose signature",
                {"first_scene": seen_signatures[signature], "signature": signature},
            ))
        seen_signatures.setdefault(signature, scene_number)
        issues.extend(scene_issues)
        scene_results.append({
            "scene_number": scene_number,
            "status": "FAIL" if scene_issues else "PASS",
            "purpose_vector": vector,
            "purpose_signature": signature,
            "issues": scene_issues,
        })
        _mark_seen(beat, seen)

    return {
        "status": "FAIL" if issues else "PASS",
        "scene_results": scene_results,
        "issues": issues,
        "summary": {"total_scenes": len(script.scenes), "issue_count": len(issues)},
    }
