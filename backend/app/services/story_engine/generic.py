"""Generic fallback story state profile."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from app.models import Script
from app.services.story_engine.base import StoryProfile, no_issues, noop_apply_event, noop_enforce_invariants

GENERIC_RULESET = "generic"
GENERIC_OBJECTS = {
    "apples": ("apple", "apples", "사과", "열매", "fruit", "fruits"),
    "branches": ("branch", "branches", "가지"),
    "leaves": ("leaf", "leaves", "잎"),
    "trunk": ("trunk", "줄기", "몸통"),
}


def initial_state() -> dict[str, Any]:
    return {"character_state": {}, "asset_state": {}, "event_state": {}, "emotion_state": {}, "relationship_state": {}, "memory_state": {}, "consequence_state": {}, "theme_state": {}, "symbol_state": {}, "character_arc_state": {}, "callback_state": {}, "objects": {}, "characters": {}}


def detect(_topic: str, _script: Script) -> bool:
    return True


def extract_events(_scene: Any, _state_before: dict[str, Any]) -> list[dict[str, Any]]:
    return []


def flatten_state(state: dict[str, Any]) -> dict[str, Any]:
    return deepcopy(state)


def render_scene_prompt(scene_number: int, state: dict[str, Any], events: list[dict[str, Any]]) -> str:
    if not events:
        return f"CURRENT SCENE STATE: scene_{scene_number:02d}."
    return f"CURRENT SCENE STATE: scene_{scene_number:02d}. Do not restore removed, destroyed, or given-away items in later scenes."


def drift_qa(_scene_state: dict[str, Any], _observed_state: dict[str, Any], _scene_number: int) -> list[dict[str, Any]]:
    return []


def build_profile() -> StoryProfile:
    return StoryProfile(
        ruleset=GENERIC_RULESET,
        aliases=("generic",),
        initial_state=initial_state,
        detect=detect,
        extract_events=extract_events,
        apply_event=noop_apply_event,
        enforce_invariants=noop_enforce_invariants,
        flatten_state=flatten_state,
        render_scene_prompt=render_scene_prompt,
        continuity_qa=lambda _script, _trace: [],
        vision_observation_fields=(),
        drift_qa=drift_qa,
        final_story_qa=lambda _script, _trace, _linked: [],
    )
