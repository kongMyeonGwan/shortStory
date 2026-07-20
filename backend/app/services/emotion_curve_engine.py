"""Whole-movie emotional curve analysis.

Two strategies, selected by ruleset:

* happy_prince -> _build_happy_prince_legacy_curve: the original event-name label
  table, kept verbatim so Happy Prince's emotion curve is byte-for-byte unchanged.
* generic      -> _build_generic_structural_curve: title-agnostic intensities built
  ONLY from the blueprint beat's STRUCTURAL fields (emotion, beat_type, act,
  scene_role, scene, scene_id). No event names, character names, story keywords,
  or narration are read, and scene_importance_score is never consulted, so any
  topic (심청전, 흥부전, 신데렐라, …) is shaped by the same rules.
"""
from __future__ import annotations

from typing import Any

from app.services.emotion_normalization import normalize_emotion as _normalize_emotion

HAPPY_PRINCE_RULESET = "happy_prince"


# ── Happy Prince legacy (isolated; do not use for generic) ──────────────────
# Kept ONLY to preserve Happy Prince's pre-existing emotion curve.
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


# ── Generic structural tables (title-agnostic) ──────────────────────────────
# Base emotional intensity by normalized emotion token. 'unknown' is a safe
# neutral fallback, never a story-specific default.
GENERIC_EMOTION_INTENSITY = {
    "calm": 22,
    "wonder": 38,
    "hope": 42,
    "relief": 45,
    "sadness": 48,
    "joy": 58,
    "determination": 62,
    "resolve": 65,
    "tension": 72,
    "fear": 74,
    "anger": 76,
    "triumph": 78,
    "grief": 82,
    "tragedy": 88,
    "unknown": 35,
}

BEAT_TYPE_ADJUSTMENT = {
    "setup": -8,
    "hook": 4,
    "turn": 8,
    "climax": 14,
    "resolution": -4,
}

ACT_ADJUSTMENT = {
    "beginning": -4,
    "middle": 0,
    "ending": 3,
}

SCENE_ROLE_ADJUSTMENT = {
    "event": 5,
    "symbol": 1,
    "emotion": 3,
    "visual_lingering": -8,
}

# Scene-to-scene curve smoothing bounds. Random adjustment is forbidden; these
# are the only allowed deltas.
MAX_RISE = 22
MAX_FALL = -22
CLIMAX_RISE = 35          # climax entry may rise more sharply
RESOLUTION_FALL = -28     # resolution entry may fall more sharply

INTENSITY_FLOOR = 15
INTENSITY_CEIL = 95

# Emotions that read as a soft landing after the climax (resolution should decay).
_DECAY_RESOLUTION_EMOTIONS = {"calm", "relief", "hope"}
# Emotions that read as a sustained high after the climax (resolution stays up).
_SUSTAIN_RESOLUTION_EMOTIONS = {"triumph", "joy"}
# Emotions whose lingering weight is legitimately high (resolution may stay high).
_HEAVY_RESOLUTION_EMOTIONS = {"grief", "tragedy", "sadness"}


def normalize_emotion(raw: Any) -> str:
    """Normalize a blueprint emotion string to this engine's token or 'unknown'.

    Thin wrapper over the shared normalizer bound to the generic emotion
    vocabulary, so F2 and F3 share one rule set and never drift.
    """
    return _normalize_emotion(raw, GENERIC_EMOTION_INTENSITY)


# ── Happy Prince legacy strategy (verbatim) ─────────────────────────────────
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


def _build_happy_prince_legacy_curve(
    story_state_trace: dict[str, Any],
    emotion_qa_report: dict[str, Any] | None,
) -> dict[str, Any]:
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
    return {
        "status": "FAIL" if issues else "PASS",
        "strategy": "happy_prince_legacy",
        "scene_results": scene_results,
        "issues": issues,
        "summary": {"total_scenes": len(scene_results), "curve": [r["emotion_label"] for r in scene_results]},
    }


# ── Generic structural strategy ─────────────────────────────────────────────
def _index_blueprint_beats(story_blueprint: dict[str, Any] | None) -> tuple[dict[int, dict], dict[str, dict]]:
    by_scene: dict[int, dict] = {}
    by_scene_id: dict[str, dict] = {}
    if not isinstance(story_blueprint, dict):
        return by_scene, by_scene_id
    for beat in story_blueprint.get("beats", []) or []:
        if not isinstance(beat, dict):
            continue
        try:
            scene_no = int(beat.get("scene") or beat.get("scene_number") or 0)
        except (TypeError, ValueError):
            scene_no = 0
        if scene_no > 0:
            by_scene[scene_no] = beat
        scene_id = beat.get("scene_id")
        if scene_id:
            by_scene_id[str(scene_id)] = beat
    return by_scene, by_scene_id


def _match_beat(
    scene_number: int,
    scene_id: str,
    by_scene: dict[int, dict],
    by_scene_id: dict[str, dict],
) -> tuple[dict | None, str]:
    """Resolve the blueprint beat for a scene by stable id, never by array index.

    Priority: scene_number <-> beat['scene'], then scene_id <-> beat['scene_id'].
    On failure return (None, 'none') so the caller falls back — it must never
    borrow another scene's beat.
    """
    if scene_number in by_scene:
        return by_scene[scene_number], "scene"
    if scene_id and scene_id in by_scene_id:
        return by_scene_id[scene_id], "scene_id"
    return None, "none"


def _raw_intensity(emotion_norm: str, beat_type: str, act: str, scene_role: str) -> tuple[int, dict[str, Any]]:
    base = GENERIC_EMOTION_INTENSITY.get(emotion_norm, GENERIC_EMOTION_INTENSITY["unknown"])
    bt_adj = BEAT_TYPE_ADJUSTMENT.get(beat_type, 0)
    act_adj = ACT_ADJUSTMENT.get(act, 0)
    role_adj = SCENE_ROLE_ADJUSTMENT.get(scene_role, 0)
    raw = base + bt_adj + act_adj + role_adj
    breakdown = {
        "emotion_base": base,
        "beat_type_adjustment": bt_adj,
        "act_adjustment": act_adj,
        "scene_role_adjustment": role_adj,
    }
    return raw, breakdown


def _detect_unknown_inputs(
    emotion_raw: Any,
    emotion_norm: str,
    beat_type: str,
    act: str,
    scene_role: str,
) -> list[dict[str, Any]]:
    """Flag structural values not registered in this engine's tables.

    Any topic may feed a never-seen token (e.g. emotion 'melancholy', beat_type
    'inciting_incident'). We do NOT branch on the value's meaning or fail — we
    record it so infinite-horizon operation stays observable while the scene keeps
    processing on the safe fallback (adjustment 0 / unknown base intensity).

    An empty/missing field is absent, not 'unknown', so it is not flagged.
    """
    unknown: list[dict[str, Any]] = []

    emotion_text = str(emotion_raw or "").strip()
    if emotion_text and emotion_norm == "unknown":
        unknown.append({
            "field": "emotion",
            "value": emotion_text,
            "fallback": "unknown base intensity",
            "reason": f"emotion '{emotion_text}' not in GENERIC_EMOTION_INTENSITY; used 'unknown' base",
        })

    for field, value, table, table_name in (
        ("beat_type", beat_type, BEAT_TYPE_ADJUSTMENT, "BEAT_TYPE_ADJUSTMENT"),
        ("act", act, ACT_ADJUSTMENT, "ACT_ADJUSTMENT"),
        ("scene_role", scene_role, SCENE_ROLE_ADJUSTMENT, "SCENE_ROLE_ADJUSTMENT"),
    ):
        value = str(value or "").strip()
        if value and value not in table:
            unknown.append({
                "field": field,
                "value": value,
                "fallback": "adjustment=0",
                "reason": f"{field} '{value}' not in {table_name}; applied adjustment 0",
            })

    return unknown


def _clamp_raw(raw: int) -> int:
    return max(INTENSITY_FLOOR, min(INTENSITY_CEIL, raw))


def _smooth(previous: int | None, target: int, beat_type: str) -> int:
    """Apply the scene-to-scene curve bounds. Deterministic; no randomness."""
    if previous is None:
        return target
    delta = target - previous
    rise_cap = CLIMAX_RISE if beat_type == "climax" else MAX_RISE
    fall_cap = RESOLUTION_FALL if beat_type == "resolution" else MAX_FALL
    if delta > rise_cap:
        return previous + rise_cap
    if delta < fall_cap:
        return previous + fall_cap
    return target


def _generic_scene_result(
    scene_number: int,
    scene_id: str,
    beat: dict | None,
    match_key: str,
    previous_intensity: int | None,
) -> dict[str, Any]:
    no_beat_fallback: dict[str, Any] | None = None
    if beat is None:
        # Explicit fallback: no blueprint beat matched -> neutral unknown intensity.
        emotion_norm = "unknown"
        beat_type = act = scene_role = ""
        emotion_raw = None
        no_beat_fallback = {
            "field": "blueprint_match",
            "value": None,
            "fallback": "unknown base intensity",
            "reason": (
                "No blueprint beat matched this scene by scene number or scene_id; "
                "neutral 'unknown' intensity applied"
            ),
        }
        blueprint_match = {"matched": False, "match_key": match_key, "beat_id": None}
    else:
        emotion_raw = beat.get("emotion")
        if emotion_raw in (None, ""):
            emotion_raw = beat.get("emotional_purpose")
        emotion_norm = normalize_emotion(emotion_raw)
        beat_type = str(beat.get("beat_type") or "")
        act = str(beat.get("act") or "")
        scene_role = str(beat.get("scene_role") or "")
        blueprint_match = {
            "matched": True,
            "match_key": match_key,
            "beat_id": beat.get("beat_id") or beat.get("scene_id"),
        }

    raw_intensity, breakdown = _raw_intensity(emotion_norm, beat_type, act, scene_role)
    clamped = _clamp_raw(raw_intensity)
    smoothed = _smooth(previous_intensity, clamped, beat_type)
    smoothed = _clamp_raw(smoothed)
    delta = 0 if previous_intensity is None else smoothed - previous_intensity

    naturalness = max(0, 100 - max(0, abs(delta) - MAX_RISE) * 2)

    # Observe (never branch on / fail on) any unregistered structural value so an
    # arbitrary topic keeps flowing to the final short on a safe fallback.
    unknown_inputs = _detect_unknown_inputs(emotion_raw, emotion_norm, beat_type, act, scene_role)

    # fallback_reason is structured (JSON-friendly) so n8n can aggregate it; the
    # human-readable one-liner is kept in fallback_reason_text for logs.
    fallback_reason: list[dict[str, Any]] = []
    if no_beat_fallback is not None:
        fallback_reason.append(no_beat_fallback)
    fallback_reason.extend(unknown_inputs)
    fallback_reason_text = "; ".join(entry["reason"] for entry in fallback_reason) or None

    structural_inputs = {
        "emotion_raw": emotion_raw,
        "emotion_normalized": emotion_norm,
        "beat_type": beat_type,
        "act": act,
        "scene_role": scene_role,
    }
    # normalized_inputs: the raw blueprint value paired with what the engine
    # actually used after normalization/fallback (raw -> used).
    normalized_inputs = {
        "emotion": {"raw": emotion_raw, "normalized": emotion_norm},
        "beat_type": {"raw": beat_type or None, "used": beat_type if beat_type in BEAT_TYPE_ADJUSTMENT else None},
        "act": {"raw": act or None, "used": act if act in ACT_ADJUSTMENT else None},
        "scene_role": {"raw": scene_role or None, "used": scene_role if scene_role in SCENE_ROLE_ADJUSTMENT else None},
    }
    return {
        "scene_number": scene_number,
        "scene_id": scene_id,
        "emotion_label": emotion_norm,
        "emotion_intensity": smoothed,
        "curve_position": None,  # filled in by caller (1-indexed)
        "delta_from_previous": delta,
        "transition_naturalness_score": naturalness,
        "unnatural_jump_flag": False,
        "status": "PASS",
        "issues": [],
        # Generic diagnostics:
        "strategy": "generic_structural",
        "blueprint_match": blueprint_match,
        "structural_inputs": structural_inputs,
        "normalized_inputs": normalized_inputs,
        "raw_intensity": raw_intensity,
        "intensity_breakdown": breakdown,
        "unknown_inputs": unknown_inputs,
        "fallback_reason": fallback_reason,
        "fallback_reason_text": fallback_reason_text,
        "beat_type": beat_type or None,
    }


def _annotate_climax_and_resolution(scene_results: list[dict[str, Any]]) -> None:
    """Record climax-peak and resolution reasoning (diagnostic notes, not gates)."""
    if not scene_results:
        return
    intensities = [r["emotion_intensity"] for r in scene_results]
    peak = max(intensities)
    for result in scene_results:
        beat_type = result.get("beat_type")
        emotion = result.get("emotion_label")
        if beat_type == "climax":
            if result["emotion_intensity"] >= peak:
                result["climax_note"] = "climax at or tied for curve peak"
            else:
                # Allowed exception: a prior tragedy/grief legitimately peaks higher
                # while the climax lands on a calm/relief emotion.
                if emotion in ("calm", "relief"):
                    result["climax_note"] = (
                        f"climax intensity {result['emotion_intensity']} below peak {peak}: "
                        f"climax emotion is '{emotion}' while an earlier heavier emotion peaks — allowed exception"
                    )
                else:
                    result["climax_note"] = (
                        f"climax intensity {result['emotion_intensity']} below peak {peak}"
                    )
        elif beat_type == "resolution":
            if emotion in _DECAY_RESOLUTION_EMOTIONS:
                result["resolution_note"] = f"resolution emotion '{emotion}' decays after climax"
            elif emotion in _SUSTAIN_RESOLUTION_EMOTIONS:
                result["resolution_note"] = f"resolution emotion '{emotion}' sustained near climax"
            elif emotion in _HEAVY_RESOLUTION_EMOTIONS:
                result["resolution_note"] = f"resolution emotion '{emotion}' keeps a high lingering weight"
            else:
                result["resolution_note"] = f"resolution emotion '{emotion}' handled with neutral fallback"


def _build_generic_structural_curve(
    story_state_trace: dict[str, Any],
    emotion_qa_report: dict[str, Any] | None,
    story_blueprint: dict[str, Any] | None,
) -> dict[str, Any]:
    by_scene, by_scene_id = _index_blueprint_beats(story_blueprint)
    scene_results: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    previous_intensity: int | None = None

    for scene in story_state_trace.get("scene_states", []) or []:
        scene_number = int(scene.get("scene_number", 0) or 0)
        scene_id = str(scene.get("scene_id") or f"scene_{scene_number:02d}")
        beat, match_key = _match_beat(scene_number, scene_id, by_scene, by_scene_id)
        result = _generic_scene_result(scene_number, scene_id, beat, match_key, previous_intensity)
        result["curve_position"] = len(scene_results) + 1
        scene_results.append(result)
        previous_intensity = result["emotion_intensity"]

    _annotate_climax_and_resolution(scene_results)

    if emotion_qa_report and emotion_qa_report.get("status") == "FAIL":
        issues.append({"status": "FAIL", "rule_id": "emotion_qa_failed_in_curve", "reason": "Existing Emotion QA failed", "issues": emotion_qa_report.get("emotion_issues", [])})

    summary = _summarize_unknown_inputs(scene_results)
    summary.update({"total_scenes": len(scene_results), "curve": [r["emotion_label"] for r in scene_results]})

    return {
        # unknown inputs alone never fail the report — an arbitrary topic must
        # still reach the final short on the fallback path.
        "status": "FAIL" if issues else "PASS",
        "strategy": "generic_structural",
        "scene_results": scene_results,
        "issues": issues,
        "summary": summary,
    }


def _summarize_unknown_inputs(scene_results: list[dict[str, Any]], top_n: int = 5) -> dict[str, Any]:
    """Aggregate per-scene unknown_inputs for infinite-horizon observability.

    Deterministic: values are sorted/deduped and ranking ties break on
    (field, value), so identical input always yields an identical summary (no
    randomness, no set-ordering leakage).
    """
    total_scenes = len(scene_results)
    total_unknown = 0
    scenes_with_unknown = 0
    values_by_field: dict[str, set[str]] = {}
    frequency: dict[tuple[str, str], int] = {}
    for result in scene_results:
        unknowns = result.get("unknown_inputs") or []
        if unknowns:
            scenes_with_unknown += 1
        total_unknown += len(unknowns)
        for entry in unknowns:
            field = str(entry.get("field"))
            value = str(entry.get("value"))
            values_by_field.setdefault(field, set()).add(value)
            frequency[(field, value)] = frequency.get((field, value), 0) + 1

    unknown_input_values = {field: sorted(values) for field, values in sorted(values_by_field.items())}
    # Per-value occurrence counts, keyed by field then value (JSON-friendly, sorted).
    unknown_input_frequency: dict[str, dict[str, int]] = {}
    for (field, value), count in frequency.items():
        unknown_input_frequency.setdefault(field, {})[value] = count
    unknown_input_frequency = {
        field: {value: unknown_input_frequency[field][value] for value in sorted(unknown_input_frequency[field])}
        for field in sorted(unknown_input_frequency)
    }
    # Most frequent unknown values first; ties broken deterministically.
    top_unknown_values = [
        {"field": field, "value": value, "count": count}
        for (field, value), count in sorted(frequency.items(), key=lambda kv: (-kv[1], kv[0][0], kv[0][1]))
    ][:top_n]
    unknown_input_rate = round(scenes_with_unknown / total_scenes, 4) if total_scenes else 0.0
    return {
        "unknown_input_count": total_unknown,
        "unknown_input_values": unknown_input_values,
        "unknown_input_frequency": unknown_input_frequency,
        "top_unknown_values": top_unknown_values,
        "unknown_input_rate": unknown_input_rate,
        "scenes_with_unknown_input": scenes_with_unknown,
    }


def build_emotion_curve_report(
    story_state_trace: dict[str, Any],
    emotion_qa_report: dict[str, Any] | None = None,
    story_blueprint: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the whole-movie emotion curve report.

    ``story_blueprint`` is optional so existing callers keep working. When the
    ruleset is happy_prince the legacy label curve is used verbatim; otherwise the
    generic structural curve is built from the blueprint's structural fields.
    """
    ruleset = str(
        (story_state_trace or {}).get("ruleset")
        or (story_blueprint or {}).get("ruleset")
        or ""
    )
    if ruleset == HAPPY_PRINCE_RULESET:
        return _build_happy_prince_legacy_curve(story_state_trace, emotion_qa_report)
    return _build_generic_structural_curve(story_state_trace, emotion_qa_report, story_blueprint)
