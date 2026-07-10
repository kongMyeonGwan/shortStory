"""Happy Prince story profile metadata.

The current production reducer/extractor remains in app.services.story_continuity for
backward compatibility. This module defines the reusable profile boundary and metadata
used by the framework registry.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from app.models import Script
from app.services.story_engine.base import StoryProfile, no_issues, noop_apply_event, noop_enforce_invariants

HAPPY_PRINCE_RULESET = "happy_prince"
HAPPY_PRINCE_INITIAL_STATE: dict[str, Any] = {
    "character_state": {
        "prince": {"is_statue": True, "beauty_level": 100, "emotion": "sorrowful"},
        "swallow": {"alive": True, "is_living_bird": True, "blue_feathers": True, "white_chest": True, "emotion": "loyal"},
    },
    "asset_state": {
        "ruby": {"present": True, "attached_to": "prince_statue", "attached_to_prince": True, "current_holder": "prince_statue", "origin_holder": "prince_statue", "transfer_event": None, "delivery_event": None, "history": []},
        "left_sapphire": {"present": True, "attached_to": "prince_left_eye", "attached_to_prince": True, "current_holder": "prince_statue", "origin_holder": "prince_left_eye", "transfer_event": None, "delivery_event": None, "history": []},
        "right_sapphire": {"present": True, "attached_to": "prince_right_eye", "attached_to_prince": True, "current_holder": "prince_statue", "origin_holder": "prince_right_eye", "transfer_event": None, "delivery_event": None, "history": []},
        "gold_leaf": {"present": True, "attached_to": "prince_statue", "attached_to_prince": True, "current_holder": "prince_statue", "origin_holder": "prince_statue", "transfer_event": None, "delivery_event": None, "on_prince_percent": 100, "history": []},
        "lead_heart": {"present": True, "attached_to": "prince_statue", "current_holder": "prince_statue", "history": []},
    },
    "event_state": {},
    "emotion_state": {"prince": "sorrowful", "swallow": "loyal"},
    "relationship_state": {
        "prince_swallow": {
            "from_character": "prince",
            "to_character": "swallow",
            "relation_type": "companion",
            "met": False,
            "trust_level": 0,
            "loyalty_level": 0,
            "conflict_level": 0,
            "affection_level": 0,
            "commitment": "none",
            "bond": "strangers",
            "swallow_committed_to_prince": False,
            "history": [],
        }
    },
    "memory_state": {},
    "consequence_state": {},
    "theme_state": {"sacrifice": 0, "compassion": 0, "charity": 0, "love": 0, "redemption": 0},
    "symbol_state": {},
    "character_arc_state": {"prince_arc": ["beautiful"], "swallow_arc": ["wandering"]},
    "callback_state": {},
}

VISION_OBSERVATION_FIELDS = (
    "ruby_visible",
    "ruby_attached_to_prince",
    "ruby_transfer_visible",
    "left_sapphire_visible",
    "left_sapphire_attached_to_prince",
    "right_sapphire_visible",
    "right_sapphire_attached_to_prince",
    "sapphire_transfer_visible",
    "swallow_pecking_prince_face",
    "fully_golden_statue",
    "lead_exposed_visible",
    "gold_leaf_visible_percent",
    "gold_leaf_on_prince_percent",
    "beauty_level_visible_score",
    "prince_swallow_close_together",
    "swallow_appears_loyal",
    "emotional_bond_visible",
    "characters_appear_unrelated",
)


def initial_state() -> dict[str, Any]:
    return deepcopy(HAPPY_PRINCE_INITIAL_STATE)


def detect(topic: str, script: Script) -> bool:
    joined = " ".join([
        topic or "",
        script.title or "",
        script.character_sheet or "",
        " ".join((scene.narration or "") + " " + scene.image_prompt for scene in script.scenes),
    ])
    compact = joined.replace(" ", "").lower()
    if any(marker in compact for marker in ("행복한왕자", "happyprince")):
        return True
    joined_lower = joined.lower()
    return ("swallow" in joined_lower or "제비" in joined_lower) and any(
        marker in joined_lower for marker in ("ruby", "sapphire", "동상", "gold", "golden")
    )


def extract_events(_scene: Any, _state_before: dict[str, Any]) -> list[dict[str, Any]]:
    return []


def flatten_state(state: dict[str, Any]) -> dict[str, Any]:
    return deepcopy(state)


def render_scene_prompt(scene_number: int, _state: dict[str, Any], _events: list[dict[str, Any]]) -> str:
    return f"CURRENT SCENE STATE: scene_{scene_number:02d}."


def build_profile() -> StoryProfile:
    return StoryProfile(
        ruleset=HAPPY_PRINCE_RULESET,
        aliases=("happy_prince", "행복한 왕자", "happy prince"),
        initial_state=initial_state,
        detect=detect,
        extract_events=extract_events,
        apply_event=noop_apply_event,
        enforce_invariants=noop_enforce_invariants,
        flatten_state=flatten_state,
        render_scene_prompt=render_scene_prompt,
        continuity_qa=lambda _script, _trace: [],
        vision_observation_fields=VISION_OBSERVATION_FIELDS,
        drift_qa=lambda _scene_state, _observed_state, _scene_number: [],
        final_story_qa=lambda _script, _trace, _linked: [],
        display_name="Happy Prince",
        description="Production baseline profile for The Happy Prince.",
        detection_markers={"positive_markers": ("행복한왕자", "happyprince", "happy prince")},
        planning={
            "central_question": "What remains when beauty is spent for love?",
            "theme_statement": "True beauty is sacrificial compassion that outlives outward splendor.",
            "emotional_line": {"opening": "curiosity", "rising": "compassion", "crisis": "sacrifice", "climax": "grief", "resolution": "redemption"},
            "symbols": [
                {"symbol_id": "ruby", "meaning": "first sacrifice becoming concrete charity"},
                {"symbol_id": "sapphire", "meaning": "sight willingly given for others"},
                {"symbol_id": "gold_leaf", "meaning": "public beauty transformed into help"},
                {"symbol_id": "lead_heart", "meaning": "hidden goodness that cannot be destroyed"},
            ],
            "characters": [
                {"character_id": "prince", "arc": ["beautiful", "generous", "stripped", "broken", "redeemed"]},
                {"character_id": "swallow", "arc": ["wandering", "helper", "loyal", "dead", "redeemed"]},
            ],
        },
        qa_capabilities={
            "continuity": True,
            "object_lifetime": True,
            "state_drift": True,
            "theme_drift": True,
            "profile_specific_final_story": True,
            "profile_specific_vision": True,
            "happy_prince_final_story": True,
        },
        image_prompt_constraints={
            "preserve_statue_identity": True,
            "preserve_swallow_identity": True,
            "track_story_assets": ("ruby", "left_sapphire", "right_sapphire", "gold_leaf", "lead_heart"),
        },
    )
