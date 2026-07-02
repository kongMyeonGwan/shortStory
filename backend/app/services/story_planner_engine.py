"""Story Planner Engine — source-story planning before scene generation.

The planner produces a deterministic director plan that later layers can turn
into a duration-aware blueprint.  It is intentionally report/dict based to fit
with the existing service contracts and artifact JSON files.
"""
from __future__ import annotations

from typing import Any

from app.services.story_continuity import HAPPY_PRINCE_RULESET, GENERIC_RULESET


_HAPPY_PRINCE_ALIASES = ("행복한왕자", "happyprince")


def _is_happy_prince(topic: str, essence: str | None = None, manual_story: str | None = None) -> bool:
    compact = f"{topic or ''} {essence or ''} {manual_story or ''}".replace(" ", "").lower()
    raw = f"{topic or ''} {essence or ''} {manual_story or ''}".lower()
    return any(alias in compact for alias in _HAPPY_PRINCE_ALIASES) or (
        ("왕자" in raw or "prince" in raw) and ("제비" in raw or "swallow" in raw)
    )


def _density_expectations(duration_seconds: int) -> dict[str, Any]:
    if duration_seconds <= 65:
        return {"min_information_units": 5, "max_information_units": 13, "max_units_per_scene": 2.5}
    if duration_seconds <= 95:
        return {"min_information_units": 8, "max_information_units": 16, "max_units_per_scene": 2.0}
    if duration_seconds <= 150:
        return {"min_information_units": 12, "max_information_units": 24, "max_units_per_scene": 2.0}
    if duration_seconds <= 200:
        return {"min_information_units": 15, "max_information_units": 32, "max_units_per_scene": 2.0}
    return {"min_information_units": 18, "max_information_units": 42, "max_units_per_scene": 2.0}


def _event(
    event_id: str,
    category: str,
    act: str,
    purpose: str,
    emotion: str,
    dependencies: list[str] | None = None,
    consequences: list[str] | None = None,
    theme_tags: list[str] | None = None,
    symbol_tags: list[str] | None = None,
    required_characters: list[str] | None = None,
    required_objects: list[str] | None = None,
    optional: bool = False,
) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "category": category,
        "act": act,
        "purpose": purpose,
        "emotion": emotion,
        "theme_tags": theme_tags or [],
        "symbol_tags": symbol_tags or [],
        "required_characters": required_characters or [],
        "required_objects": required_objects or [],
        "dependencies": dependencies or [],
        "consequences": consequences or [],
        "can_compress_with": [],
        "optional": optional,
    }


def _happy_prince_events() -> list[dict[str, Any]]:
    return [
        _event("prince_intro", "required", "beginning", "Establish the statue and city above which he watches", "wonder", required_characters=["prince"]),
        _event("city_observation", "required", "beginning", "Reveal the city's suffering through the prince's gaze", "sorrow", dependencies=["prince_intro"], theme_tags=["compassion"], required_characters=["prince"]),
        _event("seamstress_seen", "required", "middle", "Show the first human need that demands action", "compassion", dependencies=["city_observation"], consequences=["remove_ruby"], theme_tags=["compassion"], required_characters=["seamstress", "child"]),
        _event("remove_ruby", "required", "middle", "The prince begins real sacrifice by giving the ruby", "sacrifice", dependencies=["seamstress_seen"], consequences=["deliver_ruby"], theme_tags=["sacrifice", "charity"], symbol_tags=["ruby"], required_characters=["prince", "swallow"], required_objects=["ruby"]),
        _event("deliver_ruby", "required", "middle", "The swallow carries the ruby to the poor family", "relief", dependencies=["remove_ruby"], consequences=["ruby_charity_consequence"], theme_tags=["charity"], symbol_tags=["ruby"], required_characters=["swallow", "seamstress", "child"], required_objects=["ruby"]),
        _event("ruby_charity_consequence", "consequence", "middle", "The poor family is helped and the sacrifice has visible meaning", "relief", dependencies=["deliver_ruby"], theme_tags=["charity"], symbol_tags=["ruby"], required_characters=["seamstress", "child"], required_objects=["ruby"]),
        _event("playwright_seen", "required", "middle", "Reveal the second human need", "sorrow", dependencies=["ruby_charity_consequence"], consequences=["remove_left_sapphire"], theme_tags=["compassion"], required_characters=["playwright"]),
        _event("remove_left_sapphire", "required", "middle", "The prince sacrifices the first sapphire eye", "sacrifice", dependencies=["playwright_seen"], consequences=["deliver_left_sapphire"], theme_tags=["sacrifice"], symbol_tags=["left_sapphire"], required_characters=["prince", "swallow"], required_objects=["left_sapphire"]),
        _event("deliver_left_sapphire", "required", "middle", "The sapphire helps the playwright continue", "hope", dependencies=["remove_left_sapphire"], consequences=["left_sapphire_consequence"], theme_tags=["charity"], symbol_tags=["left_sapphire"], required_characters=["swallow", "playwright"], required_objects=["left_sapphire"]),
        _event("left_sapphire_consequence", "consequence", "middle", "The playwright receives hope and help", "hope", dependencies=["deliver_left_sapphire"], theme_tags=["charity"], symbol_tags=["left_sapphire"], required_characters=["playwright"], required_objects=["left_sapphire"]),
        _event("match_girl_seen", "required", "middle", "Reveal the third human need", "compassion", dependencies=["left_sapphire_consequence"], consequences=["remove_right_sapphire"], theme_tags=["compassion"], required_characters=["match_girl"]),
        _event("remove_right_sapphire", "required", "middle", "The prince gives away the second sapphire and becomes blind", "sacrifice", dependencies=["match_girl_seen"], consequences=["deliver_right_sapphire"], theme_tags=["sacrifice"], symbol_tags=["right_sapphire"], required_characters=["prince", "swallow"], required_objects=["right_sapphire"]),
        _event("deliver_right_sapphire", "required", "middle", "The match girl is saved by the sapphire", "relief", dependencies=["remove_right_sapphire"], consequences=["right_sapphire_consequence"], theme_tags=["charity"], symbol_tags=["right_sapphire"], required_characters=["swallow", "match_girl"], required_objects=["right_sapphire"]),
        _event("right_sapphire_consequence", "consequence", "middle", "The match girl's despair turns to relief", "relief", dependencies=["deliver_right_sapphire"], theme_tags=["charity"], symbol_tags=["right_sapphire"], required_characters=["match_girl"], required_objects=["right_sapphire"]),
        _event("remove_gold_leaf", "required", "middle", "The prince gives away the last visible beauty", "sacrifice", dependencies=["right_sapphire_consequence"], consequences=["deliver_gold_leaf"], theme_tags=["sacrifice"], symbol_tags=["gold_leaf"], required_characters=["prince", "swallow"], required_objects=["gold_leaf"]),
        _event("deliver_gold_leaf", "required", "middle", "Gold leaf reaches poor people across the city", "charity", dependencies=["remove_gold_leaf"], consequences=["gold_charity_consequence"], theme_tags=["charity"], symbol_tags=["gold_leaf"], required_characters=["swallow", "poor_people"], required_objects=["gold_leaf"]),
        _event("gold_charity_consequence", "consequence", "middle", "The city poor are visibly helped", "warmth", dependencies=["deliver_gold_leaf"], theme_tags=["charity"], symbol_tags=["gold_leaf"], required_characters=["poor_people"], required_objects=["gold_leaf"]),
        _event("swallow_stays", "required", "ending", "The swallow chooses loyalty over escape", "love", dependencies=["gold_charity_consequence"], consequences=["swallow_dies"], theme_tags=["love"], required_characters=["swallow", "prince"]),
        _event("swallow_dies", "required", "ending", "The loyal swallow dies at the prince's feet", "grief", dependencies=["swallow_stays"], consequences=["lead_heart_remains"], theme_tags=["love", "sacrifice"], required_characters=["swallow", "prince"]),
        _event("lead_heart_remains", "required", "ending", "The lead heart remains as the true symbol of goodness", "awe", dependencies=["swallow_dies"], consequences=["heavenly_resolution"], theme_tags=["redemption"], symbol_tags=["lead_heart"], required_characters=["prince"], required_objects=["lead_heart"]),
        _event("heavenly_resolution", "required", "ending", "Heaven recognizes the prince and swallow", "redemption", dependencies=["lead_heart_remains"], theme_tags=["redemption"], symbol_tags=["lead_heart"], required_characters=["prince", "swallow"]),
    ]


def _generic_events() -> list[dict[str, Any]]:
    return [
        _event("opening_hook", "required", "beginning", "Open the central emotional question", "curiosity"),
        _event("world_intro", "required", "beginning", "Introduce the world and main character", "hope", dependencies=["opening_hook"]),
        _event("central_problem", "required", "middle", "Reveal the central problem", "tension", dependencies=["world_intro"]),
        _event("major_choice", "required", "middle", "Show the key choice or sacrifice", "sacrifice", dependencies=["central_problem"], consequences=["consequence"]),
        _event("consequence", "required", "middle", "Show the result of the choice", "reflection", dependencies=["major_choice"]),
        _event("climax", "required", "ending", "Reach the emotional climax", "awe", dependencies=["consequence"]),
        _event("resolution", "required", "ending", "Resolve the meaning", "afterglow", dependencies=["climax"]),
    ]


def build_story_plan(
    duration_seconds: int,
    topic: str,
    essence: str | None = None,
    manual_story: str | None = None,
) -> dict[str, Any]:
    """Build a source-story plan before any scene expansion begins."""
    is_happy = _is_happy_prince(topic, essence, manual_story)
    ruleset = HAPPY_PRINCE_RULESET if is_happy else GENERIC_RULESET
    events = _happy_prince_events() if is_happy else _generic_events()
    required_events = [event["event_id"] for event in events if event.get("category") == "required"]
    optional_events = [event["event_id"] for event in events if event.get("optional")]

    if is_happy:
        central_question = "What remains when beauty is spent for love?"
        theme_statement = "True beauty is sacrificial compassion that outlives outward splendor."
        emotional_line = {"opening": "curiosity", "rising": "compassion", "crisis": "sacrifice", "climax": "grief", "resolution": "redemption"}
        symbols = [
            {"symbol_id": "ruby", "meaning": "first sacrifice becoming concrete charity"},
            {"symbol_id": "sapphire", "meaning": "sight willingly given for others"},
            {"symbol_id": "gold_leaf", "meaning": "public beauty transformed into help"},
            {"symbol_id": "lead_heart", "meaning": "hidden goodness that cannot be destroyed"},
        ]
        characters = [
            {"character_id": "prince", "arc": ["beautiful", "generous", "stripped", "broken", "redeemed"]},
            {"character_id": "swallow", "arc": ["wandering", "helper", "loyal", "dead", "redeemed"]},
        ]
    else:
        central_question = "What change gives this story its meaning?"
        theme_statement = "The story should preserve its core transformation and consequence."
        emotional_line = {"opening": "curiosity", "rising": "tension", "crisis": "choice", "climax": "awe", "resolution": "afterglow"}
        symbols = [{"symbol_id": "core_symbol", "meaning": "the story's recurring visual meaning"}]
        characters = [{"character_id": "main_character", "arc": ["introduced", "tested", "changed", "resolved"]}]

    density = _density_expectations(duration_seconds)
    return {
        "ruleset": ruleset,
        "topic": topic,
        "duration_seconds": duration_seconds,
        "central_question": central_question,
        "theme_statement": theme_statement,
        "emotional_line": emotional_line,
        "symbols": symbols,
        "characters": characters,
        "events": events,
        "required_events": required_events,
        "optional_events": optional_events,
        "density_expectations": density,
        "qa_expectations": {
            "require_scene_purpose": True,
            "require_event_dependencies": True,
            "require_emotional_line": True,
        },
    }
