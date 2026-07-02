"""Story blueprint data structures for duration-aware story expansion."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal


ActName = Literal["beginning", "middle", "ending"]
SceneRole = Literal["event", "emotion", "symbol", "visual_lingering"]


@dataclass(frozen=True)
class DurationPlan:
    """Canonical duration and act-shape plan for one generated story."""

    duration_seconds: int
    target_scene_count: int
    scene_duration_target: float
    beginning_scene_count: int
    middle_scene_count: int
    ending_scene_count: int
    act_distribution: dict[str, int]

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class StoryBlueprintBeat:
    """Frozen source-story beat before scene-level duration expansion."""

    beat_id: str
    act: ActName
    core_event: str
    narrative_purpose: str
    required_characters: list[str]
    required_objects: list[str]
    emotion: str
    visual_goal: str
    mandatory_visual_elements: list[str]
    source_order: int

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class ExpandedScene:
    """Scene-level expansion derived from a StoryBlueprintBeat."""

    scene_id: str
    parent_beat_id: str
    act: ActName
    scene_role: SceneRole
    beat_type: str
    event: str
    narrative_purpose: str
    emotional_purpose: str
    visual_anchor: str
    required_characters: list[str]
    required_objects: list[str]
    mandatory_visual_elements: list[str]
    expected_duration_seconds: float
    source_order: int

    def to_beat_dict(self, scene_number: int) -> dict:
        """Return backward-compatible story_blueprint['beats'] entry."""
        return {
            "scene": scene_number,
            "scene_id": self.scene_id,
            "beat_id": self.scene_id,
            "parent_beat_id": self.parent_beat_id,
            "beat_type": self.beat_type,
            "scene_role": self.scene_role,
            "act": self.act,
            "event": self.event,
            "narrative_purpose": self.narrative_purpose,
            "emotional_purpose": self.emotional_purpose,
            "visual_anchor": self.visual_anchor,
            "required_characters": list(self.required_characters),
            "required_objects": list(self.required_objects),
            "mandatory_visual_elements": list(self.mandatory_visual_elements),
            "emotion": self.emotional_purpose,
            "visual_goal": self.visual_anchor,
            "expected_duration_seconds": self.expected_duration_seconds,
            "source_order": self.source_order,
            "must_not_repeat": [
                "same scene_role + emotional_purpose + visual_anchor",
                "same emotion without new event",
                "same visual anchor without new consequence",
            ],
        }


def build_duration_plan(duration_seconds: int, target_scene_count: int) -> DurationPlan:
    """Create a deterministic 25/50/25 act plan for a target scene count."""
    beginning = max(1, int(target_scene_count * 0.25))
    ending = max(1, int(target_scene_count * 0.25))
    middle = max(1, target_scene_count - beginning - ending)

    # If extremely small counts over-allocate, keep beginning/resolution and shrink middle.
    while beginning + middle + ending > target_scene_count and middle > 1:
        middle -= 1
    while beginning + middle + ending > target_scene_count and beginning > 1:
        beginning -= 1
    while beginning + middle + ending > target_scene_count and ending > 1:
        ending -= 1

    # Put any rounding remainder into the middle act.
    middle += target_scene_count - (beginning + middle + ending)

    scene_duration = round(duration_seconds / max(1, target_scene_count), 2)
    return DurationPlan(
        duration_seconds=duration_seconds,
        target_scene_count=target_scene_count,
        scene_duration_target=scene_duration,
        beginning_scene_count=beginning,
        middle_scene_count=middle,
        ending_scene_count=ending,
        act_distribution={"beginning": beginning, "middle": middle, "ending": ending},
    )


def act_for_index(index: int, total: int) -> ActName:
    """Assign source beat act by position when no DurationPlan is available."""
    if total <= 2:
        return "beginning" if index == 1 else "ending"
    ratio = (index - 1) / max(1, total - 1)
    if ratio < 0.25:
        return "beginning"
    if ratio >= 0.75:
        return "ending"
    return "middle"


def act_for_scene_number(scene_number: int, plan: DurationPlan) -> ActName:
    """Assign expanded scene act from the canonical DurationPlan counts."""
    if scene_number <= plan.beginning_scene_count:
        return "beginning"
    if scene_number <= plan.beginning_scene_count + plan.middle_scene_count:
        return "middle"
    return "ending"
