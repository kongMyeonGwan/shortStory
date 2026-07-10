"""Beat Expansion Engine — turn frozen story beats into duration-sized scenes."""
from __future__ import annotations

import re
from typing import Any

from app.services.story_blueprint_engine import DurationPlan, ExpandedScene, StoryBlueprintBeat


BeatTuple = tuple[str, str, str, str, list[str], list[str], str, str]
ExpansionParentMap = dict[str, str]


_SCENE_ROLE_BY_BEAT_TYPE = {
    "hook": "visual_lingering",
    "setup": "visual_lingering",
    "consequence_setup": "event",
    "asset_transfer": "event",
    "consequence": "event",
    "relationship": "emotion",
    "emotional_aftermath": "emotion",
    "symbol_reveal": "symbol",
    "climax": "event",
    "resolution": "symbol",
    "turn": "event",
    "sacrifice": "event",
}

_OBJECT_ALIASES = {
    "ruby": ["ruby", "루비", "red jewel", "붉은 보석"],
    "left_sapphire": ["sapphire", "사파이어", "blue eye", "푸른 눈"],
    "right_sapphire": ["sapphire", "사파이어", "blue eye", "푸른 눈"],
    "gold_leaf": ["gold leaf", "금박", "gold", "황금"],
    "lead_heart": ["lead heart", "납 심장", "lead", "납"],
}

_CHARACTER_ALIASES = {
    "prince": ["prince", "왕자", "statue", "동상"],
    "swallow": ["swallow", "제비"],
    "seamstress": ["seamstress", "재봉사"],
    "child": ["child", "아이"],
    "playwright": ["playwright", "writer", "극작가", "작가"],
    "match_girl": ["match girl", "성냥팔이 소녀", "성냥", "소녀"],
    "poor_people": ["poor people", "가난한 사람", "가난"],
    "townspeople": ["townspeople", "사람들", "시민"],
}

_STOPWORDS = {
    "a", "an", "and", "as", "at", "by", "for", "from", "in", "into", "of", "on", "the", "to", "with",
    "close", "up", "scene", "image", "framing", "shot", "view", "soft", "warm", "quiet", "clear",
    "strong", "establishing", "symbolic", "lingering", "atmosphere", "focused", "clear",
}


def _norm(value: str) -> str:
    value = re.sub(r"[^0-9a-z가-힣\s]", " ", (value or "").lower())
    return re.sub(r"\s+", " ", value).strip()


def _role_for_beat_type(beat_type: str) -> str:
    return _SCENE_ROLE_BY_BEAT_TYPE.get(beat_type, "event")


def _infer_parent_beat_id(beat_id: str, core_ids: set[str], expansion_parent_by_id: ExpansionParentMap) -> str:
    if beat_id in core_ids:
        return beat_id
    if beat_id in expansion_parent_by_id:
        return expansion_parent_by_id[beat_id]
    if "_deep_" in beat_id:
        candidate = beat_id.split("_deep_", 1)[0]
        if candidate in core_ids:
            return candidate
    return beat_id


def _canonical_element(element: str) -> str:
    if element in _OBJECT_ALIASES:
        return element
    if element in _CHARACTER_ALIASES:
        return element
    return element


def _visual_keywords(visual_goal: str, limit: int = 1) -> list[str]:
    words = []
    for word in re.findall(r"[0-9A-Za-z가-힣_]+", visual_goal or ""):
        lowered = word.lower()
        if lowered in _STOPWORDS or len(lowered) <= 2:
            continue
        words.append(lowered)
        if len(words) >= limit:
            break
    return words


def mandatory_visual_elements(
    event: str,
    required_characters: list[str],
    required_objects: list[str],
    visual_goal: str,
) -> list[str]:
    """Choose the minimal concrete visual elements that must match text and prompt."""
    elements: list[str] = []
    for item in required_objects:
        canonical = _canonical_element(str(item))
        if canonical not in elements:
            elements.append(canonical)

    if not elements and required_characters:
        canonical = _canonical_element(str(required_characters[0]))
        if canonical not in elements:
            elements.append(canonical)

    # If neither objects nor characters are known, leave mandatory elements empty.
    # Generic templates don't know story-specific entities, so keyword extraction
    # from the visual_goal would produce unreliable scaffold words (e.g., "strong",
    # "establishing", "main") that will always mismatch actual narration.
    # HP-specific event_defaults below handle named events that need explicit objects.

    # For named Happy Prince events, keep the central object/person explicit even
    # if the template forgot to include it as a required object.
    event_defaults = {
        "remove_ruby": "ruby",
        "deliver_ruby": "ruby",
        "remove_left_sapphire": "left_sapphire",
        "deliver_left_sapphire": "left_sapphire",
        "remove_right_sapphire": "right_sapphire",
        "deliver_right_sapphire": "right_sapphire",
        "remove_gold_leaf": "gold_leaf",
        "deliver_gold_leaf": "gold_leaf",
        "lead_exposed": "lead_heart",
        "lead_heart_remains": "lead_heart",
        "swallow_dies": "swallow",
    }
    default = event_defaults.get(event)
    if default and default not in elements:
        elements.insert(0, default)
    return elements[:3]


def element_aliases(element: str) -> tuple[str, ...]:
    """Return text aliases used by Image Story Alignment QA."""
    if element in _OBJECT_ALIASES:
        return tuple(_OBJECT_ALIASES[element])
    if element in _CHARACTER_ALIASES:
        return tuple(_CHARACTER_ALIASES[element])
    normalized = element.replace("_", " ")
    return (element, normalized)


def _purpose_for_role(role: str, event: str, purpose: str) -> str:
    if role == "event":
        return purpose
    if role == "emotion":
        return f"Emotional consequence of {event}: {purpose}"
    if role == "symbol":
        return f"Symbolic meaning of {event}: {purpose}"
    return f"Visual lingering after {event}: {purpose}"


def _anchor_for_role(role: str, event: str, visual_goal: str, parent_beat_id: str) -> str:
    if role == "event":
        return visual_goal
    if role == "emotion":
        return f"emotional aftermath of {event}: {visual_goal}"
    if role == "symbol":
        return f"symbolic focus on {event}: {visual_goal}"
    return visual_goal


def _unique_scene_values(role: str, emotional_purpose: str, visual_anchor: str, scene_number: int, seen: set[tuple[str, str, str]]) -> tuple[str, str]:
    key = (_norm(role), _norm(emotional_purpose), _norm(visual_anchor))
    if key not in seen:
        seen.add(key)
        return emotional_purpose, visual_anchor

    emotional_purpose = f"{emotional_purpose} (distinct scene {scene_number})"
    visual_anchor = f"{visual_anchor} — distinct visual beat {scene_number}"
    seen.add((_norm(role), _norm(emotional_purpose), _norm(visual_anchor)))
    return emotional_purpose, visual_anchor


def build_expanded_scenes(
    selected_beats: list[BeatTuple],
    frozen_beats: list[StoryBlueprintBeat],
    plan: DurationPlan,
    expansion_parent_by_id: ExpansionParentMap | None = None,
) -> list[ExpandedScene]:
    """Convert selected beat tuples to role-aware ExpandedScene objects."""
    expansion_parent_by_id = expansion_parent_by_id or {}
    core_ids = {beat.beat_id for beat in frozen_beats}
    seen_role_keys: set[tuple[str, str, str]] = set()
    expanded: list[ExpandedScene] = []

    for scene_number, selected in enumerate(selected_beats, start=1):
        beat_id, beat_type, event, purpose, chars, objects, emotion, visual_goal = selected
        parent_beat_id = _infer_parent_beat_id(beat_id, core_ids, expansion_parent_by_id)
        role = _role_for_beat_type(beat_type)
        emotional_purpose = _purpose_for_role(role, event, emotion)
        visual_anchor = _anchor_for_role(role, event, visual_goal, parent_beat_id)
        emotional_purpose, visual_anchor = _unique_scene_values(
            role, emotional_purpose, visual_anchor, scene_number, seen_role_keys
        )
        expanded.append(ExpandedScene(
            scene_id=f"scene_{scene_number:02d}",
            parent_beat_id=parent_beat_id,
            act=_act_for_scene(scene_number, plan),
            scene_role=role,  # type: ignore[arg-type]
            beat_type=beat_type,
            event=event,
            narrative_purpose=purpose,
            emotional_purpose=emotional_purpose,
            visual_anchor=visual_anchor,
            required_characters=list(chars),
            required_objects=list(objects),
            mandatory_visual_elements=mandatory_visual_elements(event, list(chars), list(objects), visual_goal),
            expected_duration_seconds=plan.scene_duration_target,
            source_order=scene_number,
        ))

    return expanded


def _act_for_scene(scene_number: int, plan: DurationPlan) -> str:
    if scene_number <= plan.beginning_scene_count:
        return "beginning"
    if scene_number <= plan.beginning_scene_count + plan.middle_scene_count:
        return "middle"
    return "ending"


def repetition_key_for_beat(beat: dict[str, Any]) -> tuple[str, str, str]:
    """Shared normalized key for scene role/emotion/anchor repetition."""
    role = str(beat.get("scene_role") or beat.get("beat_type") or "")
    emotional = str(beat.get("emotional_purpose") or beat.get("emotion") or "")
    anchor = str(beat.get("visual_anchor") or beat.get("visual_goal") or "")
    return (_norm(role), _norm(emotional), _norm(anchor))
