"""Reusable Story Engine profile primitives."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from app.models import Script

SceneLike = Any
State = dict[str, Any]
Event = dict[str, Any]
Issue = dict[str, Any]


@dataclass(frozen=True)
class StoryProfile:
    """A lightweight ruleset definition for story-specific state engines.

    Canonical profile state buckets:
    - character_state: per-character lifecycle/role/emotion state
    - asset_state: asset ownership, attachment, transfer and delivery history
    - event_state: accumulated events and last event indexes
    - emotion_state: quick character_id -> current emotion map
    - relationship_state: per-pair trust, loyalty, affection, commitment and history
    - memory_state: temporal memory of important events, elapsed scenes and callbacks
    - consequence_state: cause -> delivery -> beneficiary/result consequence chains
    - theme_state: accumulated core theme scores and story-level thematic development
    - symbol_state: symbolic meanings currently activated by story events
    - character_arc_state: accumulated literary arc stages per character
    - callback_state: promises, foreshadowing and symbolic setup awaiting later resolution
    """

    ruleset: str
    aliases: tuple[str, ...]
    initial_state: Callable[[], State]
    detect: Callable[[str, Script], bool]
    extract_events: Callable[[SceneLike, State], list[Event]]
    apply_event: Callable[[State, Event], None]
    enforce_invariants: Callable[[State, State], None]
    flatten_state: Callable[[State], State]
    render_scene_prompt: Callable[[int, State, list[Event]], str]
    continuity_qa: Callable[[Script, dict[str, Any]], list[Issue]]
    vision_observation_fields: tuple[str, ...]
    drift_qa: Callable[[State, State, int], list[Issue]]
    final_story_qa: Callable[[Script, dict[str, Any], dict[str, Any]], list[Issue]]
    display_name: str | None = None
    description: str | None = None
    detection_markers: dict[str, Any] = field(default_factory=dict)
    planning: dict[str, Any] = field(default_factory=dict)
    blueprint: dict[str, Any] = field(default_factory=dict)
    state_schema: dict[str, Any] = field(default_factory=dict)
    object_aliases: dict[str, tuple[str, ...]] = field(default_factory=dict)
    event_aliases: dict[str, tuple[str, ...]] = field(default_factory=dict)
    theme_expectations: dict[str, Any] = field(default_factory=dict)
    qa_capabilities: dict[str, bool] = field(default_factory=dict)
    image_prompt_constraints: dict[str, Any] = field(default_factory=dict)


def noop_apply_event(_state: State, _event: Event) -> None:
    return None


def noop_enforce_invariants(_before: State, _after: State) -> None:
    return None


def no_issues(*_args: Any, **_kwargs: Any) -> list[Issue]:
    return []
