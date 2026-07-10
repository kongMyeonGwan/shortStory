"""Generic fallback story state profile."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from app.models import Script
from app.services.story_engine.base import StoryProfile, noop_enforce_invariants

GENERIC_RULESET = "generic"
GENERIC_OBJECTS = {
    "gift": ("gift", "present", "선물"),
    "letter": ("letter", "note", "message", "편지", "쪽지", "메시지"),
    "book": ("book", "책"),
    "flower": ("flower", "rose", "꽃", "장미"),
    "food": ("food", "meal", "bread", "rice", "음식", "밥", "빵"),
    "money": ("money", "coin", "coins", "돈", "동전"),
    "tool": ("tool", "hammer", "knife", "도구", "망치", "칼"),
    "vehicle": ("vehicle", "cart", "carriage", "car", "차", "마차", "수레"),
    "animal": ("animal", "bird", "dog", "cat", "동물", "새", "개", "고양이"),
    "home": ("home", "house", "room", "집", "방"),
}

GENERIC_PLANNING = {
    "central_question": "What change gives this story its meaning?",
    "theme_statement": "Preserve the core transformation, consequence, and emotional resolution.",
    "emotional_line": {
        "opening": "curiosity",
        "rising": "tension",
        "crisis": "choice",
        "climax": "awe",
        "resolution": "afterglow",
    },
    "symbols": [{"symbol_id": "core_symbol", "meaning": "the story's recurring visual meaning"}],
    "characters": [{"character_id": "main_character", "arc": ["introduced", "tested", "changed", "resolved"]}],
}

GENERIC_QA_CAPABILITIES = {
    "continuity": True,
    "object_lifetime": False,
    "state_drift": False,
    "theme_drift": False,
    "callback": False,
    "director_composition": False,
    "visual_coverage": False,
    "meaning": False,
    "final_story": False,
    "profile_specific_final_story": False,
    "profile_specific_vision": False,
    "happy_prince_final_story": False,
}

_APPEAR_MARKERS = ("appeared", "appears", "found", "held", "carried", "등장", "나타", "들고", "쥐고", "보이")
_TRANSFER_MARKERS = ("give", "gave", "hand", "handed", "pass", "passed", "deliver", "delivered", "carry", "carried", "건네", "전해", "전달", "주었", "줬", "나누")
_REMOVE_MARKERS = ("remove", "removed", "lost", "gone", "break", "broken", "버리", "잃", "사라", "없어", "깨", "부서")
_RELATIONSHIP_MARKERS = ("friend", "love", "trust", "betray", "help", "친구", "사랑", "믿", "배신", "도와")
_CHOICE_MARKERS = ("choose", "choice", "decide", "promise", "선택", "결심", "약속")
_CONSEQUENCE_MARKERS = ("because", "therefore", "result", "결국", "그래서", "결과", "때문")
_RESOLUTION_MARKERS = ("finally", "at last", "resolution", "ending", "마침내", "끝내", "결말", "해결")


def _bucket() -> dict[str, Any]:
    return {
        "character_state": {},
        "asset_state": {},
        "event_state": {"events_seen": []},
        "emotion_state": {},
        "relationship_state": {},
        "memory_state": {},
        "consequence_state": {},
        "theme_state": {},
        "symbol_state": {},
        "character_arc_state": {},
        "callback_state": {},
        "objects": {},
        "characters": {},
    }


def initial_state() -> dict[str, Any]:
    return _bucket()


def detect(_topic: str, _script: Script) -> bool:
    return True


def _scene_text(scene: Any) -> str:
    return " ".join([
        getattr(scene, "narration", "") or "",
        getattr(scene, "image_prompt", "") or "",
    ]).lower()


def _has_any(text: str, markers: tuple[str, ...]) -> bool:
    return any(marker.lower() in text for marker in markers)


def _mentioned_objects(text: str) -> list[str]:
    found: list[str] = []
    for object_id, aliases in GENERIC_OBJECTS.items():
        if _has_any(text, aliases):
            found.append(object_id)
    return found


def extract_events(scene: Any, _state_before: dict[str, Any]) -> list[dict[str, Any]]:
    text = _scene_text(scene)
    scene_number = int(getattr(scene, "scene_number", 0) or 0)
    objects = _mentioned_objects(text)
    events: list[dict[str, Any]] = []

    if scene_number == 1:
        events.append({"event_type": "character_introduced", "scene_number": scene_number})
    for object_id in objects:
        if _has_any(text, _TRANSFER_MARKERS):
            events.append({"event_type": "object_transferred", "object_id": object_id, "scene_number": scene_number})
        elif _has_any(text, _REMOVE_MARKERS):
            events.append({"event_type": "object_removed", "object_id": object_id, "scene_number": scene_number})
        elif _has_any(text, _APPEAR_MARKERS):
            events.append({"event_type": "object_introduced", "object_id": object_id, "scene_number": scene_number})
    if _has_any(text, _RELATIONSHIP_MARKERS):
        events.append({"event_type": "relationship_shift", "scene_number": scene_number})
    if _has_any(text, _CHOICE_MARKERS):
        events.append({"event_type": "choice_made", "scene_number": scene_number})
    if _has_any(text, _CONSEQUENCE_MARKERS):
        events.append({"event_type": "consequence_shown", "scene_number": scene_number})
    if _has_any(text, _RESOLUTION_MARKERS):
        events.append({"event_type": "resolution_reached", "scene_number": scene_number})
    return events


def apply_event(state: dict[str, Any], event: dict[str, Any]) -> None:
    event_type = str(event.get("event_type") or "")
    state.setdefault("event_state", {}).setdefault("events_seen", []).append(dict(event))
    object_id = event.get("object_id")
    if object_id:
        asset = state.setdefault("asset_state", {}).setdefault(str(object_id), {"present": True, "history": []})
        asset.setdefault("history", []).append(dict(event))
        if event_type == "object_removed":
            asset.update({"present": False, "current_holder": None})
        elif event_type == "object_transferred":
            asset.update({"present": True, "current_holder": "recipient"})
        elif event_type == "object_introduced":
            asset.update({"present": True})
    if event_type == "character_introduced":
        state.setdefault("character_state", {}).setdefault("main_character", {"introduced": True})
    if event_type == "relationship_shift":
        state.setdefault("relationship_state", {}).setdefault("main_relationship", {"changed": True, "history": []})["history"].append(dict(event))


def flatten_state(state: dict[str, Any]) -> dict[str, Any]:
    return deepcopy(state)


def render_scene_prompt(scene_number: int, state: dict[str, Any], events: list[dict[str, Any]]) -> str:
    constraints = [
        f"CURRENT SCENE STATE: scene_{scene_number:02d}.",
        "Preserve established main character identity and relationships.",
        "Do not restore removed, destroyed, or given-away unique objects unless this scene explicitly shows their return.",
    ]
    asset_state = state.get("asset_state", {}) if isinstance(state, dict) else {}
    if isinstance(asset_state, dict):
        removed = [asset for asset, values in asset_state.items() if isinstance(values, dict) and values.get("present") is False]
        transferred = [asset for asset, values in asset_state.items() if isinstance(values, dict) and values.get("current_holder") == "recipient"]
        if removed:
            constraints.append("Removed objects must stay absent: " + ", ".join(sorted(removed)) + ".")
        if transferred:
            constraints.append("Transferred objects should remain with their recipient unless the story explicitly changes them: " + ", ".join(sorted(transferred)) + ".")
    if events:
        constraints.append("This scene advances: " + ", ".join(str(event.get("event_type")) for event in events) + ".")
    return " ".join(constraints)


def drift_qa(_scene_state: dict[str, Any], _observed_state: dict[str, Any], _scene_number: int) -> list[dict[str, Any]]:
    return []


def build_profile() -> StoryProfile:
    return StoryProfile(
        ruleset=GENERIC_RULESET,
        aliases=("generic",),
        initial_state=initial_state,
        detect=detect,
        extract_events=extract_events,
        apply_event=apply_event,
        enforce_invariants=noop_enforce_invariants,
        flatten_state=flatten_state,
        render_scene_prompt=render_scene_prompt,
        continuity_qa=lambda _script, _trace: [],
        vision_observation_fields=(),
        drift_qa=drift_qa,
        final_story_qa=lambda _script, _trace, _linked: [],
        display_name="Generic Story",
        description="Story-agnostic fallback profile for short-form narrative generation.",
        detection_markers={"positive_markers": (), "negative_markers": ()},
        planning=GENERIC_PLANNING,
        object_aliases=GENERIC_OBJECTS,
        qa_capabilities=GENERIC_QA_CAPABILITIES,
        image_prompt_constraints={
            "preserve_character_identity": True,
            "preserve_unique_objects": True,
            "avoid_restoring_removed_assets": True,
        },
    )
