"""Story Planner Engine — source-story planning before scene generation.

The planner produces a deterministic director plan that later layers can turn
into a duration-aware blueprint.  It is intentionally report/dict based to fit
with the existing service contracts and artifact JSON files.
"""
from __future__ import annotations

from typing import Any

from app.models import Script, StoryStructure
from app.services.story_continuity import HAPPY_PRINCE_RULESET, GENERIC_RULESET
from app.services.story_engine.profiles import get_profile, list_profiles


_HAPPY_PRINCE_ALIASES = ("행복한왕자", "happyprince")


def _is_happy_prince(topic: str, essence: str | None = None, manual_story: str | None = None) -> bool:
    return _resolve_profile(topic, essence, manual_story).ruleset == HAPPY_PRINCE_RULESET


def _script_for_detection(topic: str, essence: str | None, manual_story: str | None) -> Script:
    joined = "\n".join(part for part in (essence, manual_story) if part)
    return Script(title=topic or "", character_sheet=joined, scenes=[])


def _resolve_profile(topic: str, essence: str | None = None, manual_story: str | None = None, requested_ruleset: str | None = None):
    if requested_ruleset:
        return get_profile(requested_ruleset)
    return get_profile(GENERIC_RULESET)


def _density_expectations(duration_seconds: int) -> dict[str, Any]:
    if duration_seconds <= 65:
        return {"min_information_units": 5, "max_information_units": 13, "max_units_per_scene": 2.5}
    if duration_seconds <= 95:
        return {"min_information_units": 8, "max_information_units": 16, "max_units_per_scene": 2.0}
    if duration_seconds <= 150:
        return {"min_information_units": 12, "max_information_units": 24, "max_units_per_scene": 2.0}
    if duration_seconds <= 200:
        return {"min_information_units": 15, "max_information_units": 32, "max_units_per_scene": 2.0}
    if duration_seconds <= 300:
        return {"min_information_units": 18, "max_information_units": 42, "max_units_per_scene": 2.0}
    # Long-form (> 300s / 5 min): scale information units with duration so a
    # 10-15 min story is expected to carry proportionally more plot content.
    return {
        "min_information_units": int(round(duration_seconds / 18.0)),
        "max_information_units": int(round(duration_seconds / 7.0)),
        "max_units_per_scene": 2.0,
    }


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


def _events_from_structure(structure: StoryStructure) -> list[dict[str, Any]]:
    """Convert an LLM-extracted StoryStructure into planner event dicts.

    This is the data-driven replacement for the hardcoded _happy_prince_events():
    the causal beats come from the story itself instead of a fixed template.

    Defensive: the LLM sometimes puts asset ids or unknown names into
    dependencies/consequences. Those must reference real event ids only, or the
    event dependency graph breaks — so we drop any that aren't valid event ids.
    """
    valid_event_ids = {event.id for event in structure.events}
    asset_ids = {asset.id for asset in structure.assets}

    def _clean_links(links: list[str], self_id: str) -> list[str]:
        cleaned: list[str] = []
        for link in links:
            link = str(link or "").strip()
            if link and link != self_id and link in valid_event_ids and link not in cleaned:
                cleaned.append(link)
        return cleaned

    events: list[dict[str, Any]] = []
    for event in structure.events:
        category = event.category or ("optional" if event.optional else "required")
        # Collect the assets this event needs (declared + transferred).
        required_objects = list(event.required_objects)
        for transfer in event.asset_transfers:
            asset_id = str(transfer.get("asset_id") or "").strip()
            if asset_id and asset_id not in required_objects:
                required_objects.append(asset_id)
        # Keep only real asset ids in required_objects (drop hallucinated names).
        required_objects = [obj for obj in required_objects if obj in asset_ids] if asset_ids else required_objects
        events.append(_event(
            event_id=event.id,
            category=category,
            act=event.act or "middle",
            purpose=event.purpose,
            emotion=event.emotion,
            dependencies=_clean_links(list(event.dependencies), event.id),
            consequences=_clean_links(list(event.consequences), event.id),
            theme_tags=list(event.theme_tags),
            symbol_tags=list(event.symbol_tags),
            required_characters=list(event.required_characters),
            required_objects=required_objects,
            optional=event.optional,
        ))
    return events


def _characters_from_structure(structure: StoryStructure) -> list[dict[str, Any]]:
    if not structure.characters:
        return [{"character_id": "main_character", "arc": ["introduced", "tested", "changed", "resolved"]}]
    return [
        {"character_id": character.id, "arc": ["introduced", "tested", "changed", "resolved"]}
        for character in structure.characters
    ]


def _symbols_from_structure(structure: StoryStructure) -> list[dict[str, Any]]:
    symbols: list[dict[str, Any]] = []
    for asset in structure.assets:
        meaning = ", ".join(asset.symbol_tags) if asset.symbol_tags else asset.display_name
        symbols.append({"symbol_id": asset.id, "meaning": meaning})
    if not symbols:
        symbols = [{"symbol_id": "core_symbol", "meaning": "the story's recurring visual meaning"}]
    return symbols


def build_story_plan(
    duration_seconds: int,
    topic: str,
    essence: str | None = None,
    manual_story: str | None = None,
    requested_ruleset: str | None = None,
    story_structure: StoryStructure | None = None,
) -> dict[str, Any]:
    """Build a source-story plan before any scene expansion begins."""
    profile = _resolve_profile(topic, essence, manual_story, requested_ruleset)
    is_happy = profile.ruleset == HAPPY_PRINCE_RULESET
    ruleset = profile.ruleset
    use_structure = (not is_happy) and story_structure is not None and bool(story_structure.events)

    if is_happy:
        events = _happy_prince_events()
    elif use_structure:
        events = _events_from_structure(story_structure)
    else:
        events = _generic_events()
    required_events = [event["event_id"] for event in events if event.get("category") == "required"]
    optional_events = [event["event_id"] for event in events if event.get("optional")]

    planning = profile.planning or {}
    if use_structure:
        central_question = story_structure.central_question or planning.get("central_question", "What change gives this story its meaning?")
        theme_statement = story_structure.theme_statement or planning.get("theme_statement", "The story should preserve its core transformation and consequence.")
        emotional_line = story_structure.emotional_line or planning.get("emotional_line", {"opening": "curiosity", "rising": "tension", "crisis": "choice", "climax": "awe", "resolution": "afterglow"})
        symbols = _symbols_from_structure(story_structure)
        characters = _characters_from_structure(story_structure)
    else:
        central_question = planning.get("central_question", "What change gives this story its meaning?")
        theme_statement = planning.get("theme_statement", "The story should preserve its core transformation and consequence.")
        emotional_line = planning.get("emotional_line", {"opening": "curiosity", "rising": "tension", "crisis": "choice", "climax": "awe", "resolution": "afterglow"})
        symbols = planning.get("symbols", [{"symbol_id": "core_symbol", "meaning": "the story's recurring visual meaning"}])
        characters = planning.get("characters", [{"character_id": "main_character", "arc": ["introduced", "tested", "changed", "resolved"]}])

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
