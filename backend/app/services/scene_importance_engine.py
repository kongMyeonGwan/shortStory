"""Scene importance scoring for director candidate planning.

Two strategies, selected by ruleset:

* happy_prince  -> _score_happy_prince_legacy: the original event-name table, kept
  verbatim so Happy Prince scores/stars are unchanged.
* generic       -> _score_generic_scene: title-agnostic scoring from the blueprint
  beat's STRUCTURAL fields only (beat_type / act / scene_role / emotion /
  narrative_purpose). No event names, character names, or story keywords are read,
  so any topic (심청전, 흥부전, 춘향전, 신데렐라, …) scores by the same rules.
"""
from __future__ import annotations

from typing import Any

from app.services.emotion_normalization import normalize_emotion as _normalize_emotion


# ── Happy Prince legacy (isolated; do not use for generic) ──────────────────
# Kept ONLY to preserve Happy Prince's pre-existing importance scores/stars.
_HAPPY_PRINCE_HIGH_IMPORTANCE_EVENTS = {
    "remove_ruby": (100, "transfer", "Ruby sacrifice is a core story beat"),
    "deliver_ruby": (95, "sacrifice", "Ruby delivery pays off the first sacrifice"),
    "remove_left_sapphire": (100, "sacrifice", "Sapphire sacrifice is a core story beat"),
    "remove_right_sapphire": (100, "sacrifice", "Sapphire sacrifice is a core story beat"),
    "remove_sapphire_sequence": (100, "sacrifice", "Sapphire sacrifice is a core story beat"),
    "deliver_left_sapphire": (95, "sacrifice", "Sapphire delivery pays off sacrifice"),
    "deliver_right_sapphire": (95, "sacrifice", "Sapphire delivery pays off sacrifice"),
    "remove_gold_leaf": (90, "sacrifice", "Gold leaf stripping changes the prince visually and symbolically"),
    "swallow_dies": (100, "death", "Swallow death is a climax beat"),
    "lead_heart_remains": (95, "reveal", "Lead heart reveals the core symbol"),
    "heavenly_resolution": (100, "resolution", "Heavenly resolution completes the meaning"),
}

HAPPY_PRINCE_RULESET = "happy_prince"


# ── Generic structural scoring tables (title-agnostic) ──────────────────────
_BASE_SCORE = 20

_BEAT_TYPE_SCORE = {
    "climax": 40,
    "turn": 25,
    "hook": 20,
    "resolution": 20,
    "symbol_reveal": 15,
    "consequence": 15,
    "asset_transfer": 20,
    "relationship": 12,
    "consequence_setup": 10,
    "emotional_aftermath": 8,
    "setup": 5,
}

_ACT_SCORE = {"beginning": 0, "middle": 5, "ending": 10}

_SCENE_ROLE_SCORE = {"event": 15, "symbol": 8, "emotion": 5, "visual_lingering": -5}

# General emotional categories (NOT story-specific words). Higher = more charged.
_EMOTION_INTENSITY = {
    "grief": 15, "tragedy": 15, "triumph": 15,
    "sacrifice": 14, "despair": 14, "awe": 14,
    "fear": 12, "anger": 12, "joy": 12, "wonder": 12, "resolve": 12,
    "hope": 10, "determination": 10, "relief": 10, "tension": 10,
    "sadness": 9, "compassion": 9, "love": 11, "redemption": 13,
    "warmth": 7, "calm": 5, "curiosity": 6, "melancholy": 8,
    "acceptance": 7, "reflection": 6, "serenity": 5, "nostalgia": 7,
    "conflict": 9, "foreboding": 9, "devotion": 10, "passion": 11,
}

_NARRATIVE_PURPOSE_SCORE = 5


def _stars(score: int) -> int:
    if score >= 90:
        return 5
    if score >= 75:
        return 4
    if score >= 55:
        return 3
    if score >= 35:
        return 2
    return 1


def _candidate_count(star_rating: int) -> int:
    return 5 if star_rating >= 5 else 4 if star_rating == 4 else 3 if star_rating == 3 else 1


def normalize_emotion(raw: Any) -> str:
    """Normalize a blueprint emotion string to this engine's emotion token or 'unknown'.

    Thin wrapper over the shared normalizer (app.services.emotion_normalization)
    bound to this engine's emotion vocabulary, so F2 and F3 share one rule set and
    never drift. Handles decorated forms like 'Visual lingering after X: sadness'
    and 'sadness (distinct scene 2)' — no story-specific parsing.
    """
    return _normalize_emotion(raw, _EMOTION_INTENSITY)


# ── Blueprint indexing ──────────────────────────────────────────────────────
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


def _match_beat(row: dict[str, Any], by_scene: dict[int, dict], by_scene_id: dict[str, dict]) -> tuple[dict | None, str]:
    """Resolve the blueprint beat for a ledger row by stable id, never by array index."""
    scene_no = int(row.get("scene_number", 0) or 0)
    if scene_no in by_scene:
        return by_scene[scene_no], "scene"
    scene_id = str(row.get("scene_id") or "")
    if scene_id and scene_id in by_scene_id:
        return by_scene_id[scene_id], "scene_id"
    return None, "none"


# ── Scoring strategies ──────────────────────────────────────────────────────
def _score_generic_scene(row: dict[str, Any], beat: dict | None, match_key: str, is_last: bool) -> dict[str, Any]:
    scene_number = int(row.get("scene_number", 0) or 0)
    scene_id = row.get("scene_id", f"scene_{scene_number:02d}")
    breakdown: list[dict[str, Any]] = [{"factor": "base", "value": _BASE_SCORE, "reason": "base score"}]

    if beat is None:
        # Explicit fallback: no blueprint beat -> neutral score, recorded reason.
        score = _BASE_SCORE
        if is_last:
            score += _ACT_SCORE["ending"]
            breakdown.append({"factor": "act", "value": _ACT_SCORE["ending"], "reason": "final scene (act=ending fallback)"})
        star = _stars(score)
        return {
            "scene_number": scene_number,
            "scene_id": scene_id,
            "importance_score": score,
            "star_rating": star,
            "stars": "★" * star,
            "beat_type": None,
            "candidate_count_hint": _candidate_count(star),
            "strategy": "generic_structural",
            "blueprint_match": {"matched": False, "match_key": match_key, "beat_id": None},
            "structural_inputs": {},
            "score_breakdown": breakdown,
            "reason": "No blueprint beat matched this scene; fallback base score applied",
            "event_types": [e.get("type") for e in row.get("events", []) if isinstance(e, dict)],
        }

    beat_type = str(beat.get("beat_type") or "")
    act = str(beat.get("act") or "")
    scene_role = str(beat.get("scene_role") or "")
    emotion_raw = beat.get("emotion")
    emotion_norm = normalize_emotion(emotion_raw)
    narrative_purpose = str(beat.get("narrative_purpose") or "")

    score = _BASE_SCORE

    bt_val = _BEAT_TYPE_SCORE.get(beat_type, 0)
    score += bt_val
    breakdown.append({"factor": "beat_type", "value": bt_val, "reason": f"beat_type={beat_type or 'unknown'}"})

    act_val = _ACT_SCORE.get(act, 0)
    score += act_val
    breakdown.append({"factor": "act", "value": act_val, "reason": f"act={act or 'unknown'}"})

    role_val = _SCENE_ROLE_SCORE.get(scene_role, 0)
    score += role_val
    breakdown.append({"factor": "scene_role", "value": role_val, "reason": f"scene_role={scene_role or 'unknown'}"})

    emo_val = _EMOTION_INTENSITY.get(emotion_norm, 0)
    score += emo_val
    breakdown.append({"factor": "emotion", "value": emo_val, "reason": f"emotion={emotion_norm}"})

    np_val = _NARRATIVE_PURPOSE_SCORE if narrative_purpose.strip() else 0
    score += np_val
    breakdown.append({"factor": "narrative_purpose", "value": np_val, "reason": "narrative_purpose present" if np_val else "narrative_purpose empty"})

    score = max(0, min(100, score))
    star = _stars(score)
    return {
        "scene_number": scene_number,
        "scene_id": scene_id,
        "importance_score": score,
        "star_rating": star,
        "stars": "★" * star,
        "beat_type": beat_type or None,
        "candidate_count_hint": _candidate_count(star),
        "strategy": "generic_structural",
        "blueprint_match": {"matched": True, "match_key": match_key, "beat_id": beat.get("beat_id") or beat.get("scene_id")},
        "structural_inputs": {
            "beat_type": beat_type,
            "act": act,
            "emotion_raw": emotion_raw,
            "emotion_normalized": emotion_norm,
            "scene_role": scene_role,
            "narrative_purpose": narrative_purpose,
        },
        "score_breakdown": breakdown,
        "reason": "; ".join(f"{b['reason']} ({b['value']:+d})" for b in breakdown if b["value"]),
        "event_types": [e.get("type") for e in row.get("events", []) if isinstance(e, dict)],
    }


def _score_happy_prince_legacy(row: dict[str, Any], index: int, total: int) -> dict[str, Any]:
    """Original Happy Prince scoring — preserved verbatim so scores/stars are unchanged."""
    scene_number = int(row.get("scene_number", index + 1) or index + 1)
    events = row.get("events", []) or []
    event_types = [event.get("type") for event in events if isinstance(event, dict)]
    score = 25
    beat_type = "setup" if index == 0 else "bridge"
    reasons: list[str] = []
    for event_type in event_types:
        if event_type in _HAPPY_PRINCE_HIGH_IMPORTANCE_EVENTS:
            event_score, event_beat, reason = _HAPPY_PRINCE_HIGH_IMPORTANCE_EVENTS[event_type]
            if event_score > score:
                score = event_score
                beat_type = event_beat
            reasons.append(reason)
        elif str(event_type).startswith("object_transfer"):
            score = max(score, 75)
            beat_type = "transfer"
            reasons.append("Important object transfer")
        elif str(event_type).startswith("object_remove"):
            score = max(score, 70)
            beat_type = "sacrifice"
            reasons.append("Important object removal")
    state = row.get("state", {})
    if state.get("callback_state") or state.get("consequence_state"):
        score = max(score, 60)
        reasons.append("Callback/consequence state is active")
    if index == total - 1:
        score = max(score, 80)
        beat_type = "resolution" if beat_type == "bridge" else beat_type
        reasons.append("Final scene carries resolution weight")
    star_rating = _stars(score)
    return {
        "scene_number": scene_number,
        "scene_id": row.get("scene_id", f"scene_{scene_number:02d}"),
        "importance_score": score,
        "star_rating": star_rating,
        "stars": "★" * star_rating,
        "beat_type": beat_type,
        "candidate_count_hint": _candidate_count(star_rating),
        "strategy": "happy_prince_legacy",
        "reason": "; ".join(dict.fromkeys(reasons)) or "Context or setup scene",
        "event_types": event_types,
    }


def build_scene_importance_report(scene_state_ledger: list[dict[str, Any]], story_blueprint: dict[str, Any] | None = None) -> dict[str, Any]:
    ruleset = str((story_blueprint or {}).get("ruleset") or "")
    total = len(scene_state_ledger)
    scene_results: list[dict[str, Any]] = []

    if ruleset == HAPPY_PRINCE_RULESET:
        for index, row in enumerate(scene_state_ledger):
            scene_results.append(_score_happy_prince_legacy(row, index, total))
        strategy = "happy_prince_legacy"
    else:
        by_scene, by_scene_id = _index_blueprint_beats(story_blueprint)
        for index, row in enumerate(scene_state_ledger):
            beat, match_key = _match_beat(row, by_scene, by_scene_id)
            is_last = index == total - 1
            scene_results.append(_score_generic_scene(row, beat, match_key, is_last))
        strategy = "generic_structural"

    return {
        "status": "PASS",
        "strategy": strategy,
        "ruleset": ruleset or None,
        "blueprint_present": story_blueprint is not None,
        "scene_results": scene_results,
        "issues": [],
        "summary": {
            "total_scenes": len(scene_results),
            "five_star_scenes": [r["scene_number"] for r in scene_results if r["star_rating"] == 5],
        },
    }
