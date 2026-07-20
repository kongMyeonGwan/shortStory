"""Duration Scaling Engine — intelligent story blueprint generation for any duration.

Core idea: Instead of stretching a 60-second script, we redistribute original story
beats across the target duration. For longer durations we derive scene-level
ExpandedScene entries from frozen StoryBlueprintBeat objects so each scene has a
parent beat, role, emotional purpose, visual anchor, and concrete visual QA
requirements.

Scene count formula: ~6 seconds per scene, clamped to sensible bands.
"""
from __future__ import annotations

from typing import Any

from app.models import Script, StoryStructure
from app.services.beat_expansion_engine import build_expanded_scenes, mandatory_visual_elements
from app.services.event_dependency_graph import build_event_dependency_graph
from app.services.story_blueprint_engine import StoryBlueprintBeat, act_for_index, build_duration_plan
from app.services.story_continuity import HAPPY_PRINCE_RULESET


# ════════════════════════════════════════════════════════════════
# Happy Prince — granular core beats (21 beats for maximum expansion fidelity)
# Each tuple:
#   (beat_id, beat_type, event, narrative_purpose,
#    required_characters, required_objects, emotion, visual_goal)
# ════════════════════════════════════════════════════════════════

HAPPY_PRINCE_CORE_BEATS = [
    ("hook_sacrifice", "hook", "opening_hook", "Open with the mystery of a statue who gives everything away", ["prince"], [], "curiosity", "mysterious close framing of the prince statue"),
    ("setup_prince_intro", "setup", "prince_intro", "Introduce the Happy Prince statue above the city", ["prince"], [], "hope", "establish city square and golden statue"),
    ("city_suffering", "setup", "city_observation", "Show the prince seeing suffering in the city", ["prince", "swallow"], [], "sorrow", "prince statue looking over poor streets"),
    ("seamstress_child", "consequence_setup", "seamstress_seen", "Reveal the seamstress and sick child who need help", ["seamstress", "child"], [], "compassion", "poor room with seamstress and sick child"),
    ("remove_ruby", "asset_transfer", "remove_ruby", "The prince asks the swallow to remove the ruby", ["prince", "swallow"], ["ruby"], "sacrifice", "close-up after ruby removal: empty ruby socket on the prince statue's sword hilt, no ruby on the prince or sword, swallow carrying the detached red ruby"),
    ("deliver_ruby", "consequence", "deliver_ruby", "The swallow delivers the ruby to the poor family", ["swallow", "seamstress", "child"], ["ruby"], "relief", "swallow delivering ruby in a poor room"),
    ("playwright_suffering", "consequence_setup", "playwright_seen", "Reveal the struggling playwright or student", ["playwright"], [], "sorrow", "cold room with struggling writer"),
    ("remove_left_sapphire", "asset_transfer", "remove_left_sapphire", "The prince sacrifices the first sapphire eye", ["prince", "swallow"], ["left_sapphire"], "quiet first sacrifice with hesitation", "first loss of sight: one empty left sapphire eye socket, the right sapphire still attached and shining, asymmetrical prince statue face"),
    ("deliver_left_sapphire", "consequence", "deliver_left_sapphire", "The sapphire helps the playwright continue", ["swallow", "playwright"], ["left_sapphire"], "hope", "sapphire delivered to writer"),
    ("match_girl_suffering", "consequence_setup", "match_girl_seen", "Reveal the match girl in the cold street", ["match_girl"], [], "compassion", "small match girl in winter street"),
    ("remove_right_sapphire", "asset_transfer", "remove_right_sapphire", "The prince gives his second sapphire eye", ["prince", "swallow"], ["right_sapphire"], "final sacrifice of sight with solemn resolve", "irreversible blindness: both sapphire eye sockets empty, no remaining sight, swallow holding the final sapphire"),
    ("deliver_right_sapphire", "consequence", "deliver_right_sapphire", "The match girl is helped by the sapphire", ["swallow", "match_girl"], ["right_sapphire"], "relief", "match girl receiving blue jewel"),
    ("gold_leaf_begins", "asset_transfer", "remove_gold_leaf", "The prince begins giving away his gold leaf", ["prince", "swallow"], ["gold_leaf"], "sacrifice", "gold leaf being lifted from statue"),
    ("poor_people_receive_gold", "consequence", "deliver_gold_leaf", "Poor people receive pieces of gold leaf", ["swallow", "poor_people"], ["gold_leaf"], "charity", "gold leaf helping poor people"),
    ("lead_statue_revealed", "symbol_reveal", "lead_exposed", "The statue becomes dull lead as beauty fades", ["prince"], ["lead_heart"], "sorrow", "stripped dull lead statue"),
    ("swallow_weakens", "emotional_aftermath", "swallow_weakens", "The swallow weakens in winter but remains loyal", ["swallow", "prince"], [], "devotion", "tired swallow close to stripped statue"),
    ("swallow_stays", "relationship", "relationship_committed", "The swallow chooses to stay with the prince", ["swallow", "prince"], [], "love", "swallow resting near prince with loyalty"),
    ("swallow_dies", "climax", "swallow_dies", "The swallow dies at the prince's feet", ["swallow", "prince"], [], "grief", "quiet farewell at statue base"),
    ("lead_heart_remains", "symbol_reveal", "lead_heart_remains", "The lead heart remains after the statue is rejected", ["prince"], ["lead_heart"], "awe", "broken lead heart symbol"),
    ("heavenly_resolution", "resolution", "heavenly_resolution", "Heaven recognizes the prince and swallow", ["prince", "swallow"], [], "redemption", "heavenly warm resolution"),
]


# ════════════════════════════════════════════════════════════════
# Expansion sub-beats — additional distinct beats for longer durations.
# They are inserted *between* core beats to deepen the story rather
# than repeat existing information. Each sub-beat is tagged with an
# "insert_after" anchor so placement is deterministic.
# ════════════════════════════════════════════════════════════════

HAPPY_PRINCE_EXPANSION_BEATS = [
    ("city_nightfall", "setup", "city_nightfall", "Show the city at night as the prince watches from above", ["prince"], [], "melancholy", "prince statue silhouetted against moonlit cityscape", "setup_prince_intro"),
    ("swallow_arrival", "setup", "swallow_arrives", "The swallow arrives in the city seeking shelter", ["swallow"], [], "curiosity", "swallow flying into city at dusk", "city_suffering"),
    ("child_fever_detail", "consequence_setup", "child_fever_detail", "Show the feverish child calling for water the mother cannot afford", ["seamstress", "child"], [], "compassion", "close-up of sick child reaching out", "seamstress_child"),
    ("ruby_aftermath_relief", "emotional_aftermath", "ruby_aftermath", "The seamstress discovers the ruby and the child smiles", ["seamstress", "child"], ["ruby"], "relief", "warm candlelight on relieved mother and child", "deliver_ruby"),
    ("swallow_hesitation", "relationship", "swallow_hesitation", "The swallow considers leaving but feels the prince's sadness", ["swallow", "prince"], [], "conflict", "swallow on the prince's shoulder gazing at the horizon", "deliver_ruby"),
    ("playwright_cold_detail", "consequence_setup", "playwright_cold_detail", "The playwright shivers over unfinished pages, candle burning low", ["playwright"], [], "sorrow", "cold attic with dim candlelight and scattered pages", "playwright_suffering"),
    ("sapphire_left_aftermath", "emotional_aftermath", "sapphire_left_aftermath", "The playwright reads by new light, hope renewed", ["playwright"], ["left_sapphire"], "hope", "warm glow on writer's face as he reads", "deliver_left_sapphire"),
    ("match_girl_cold_detail", "consequence_setup", "match_girl_cold_detail", "The match girl's matches are ruined, tears freezing", ["match_girl"], [], "despair", "close-up of ruined matches and cold hands", "match_girl_suffering"),
    ("sapphire_right_aftermath", "emotional_aftermath", "sapphire_right_aftermath", "The match girl clutches the sapphire in wonder and warmth", ["match_girl"], ["right_sapphire"], "relief", "match girl smiling holding blue gem", "deliver_right_sapphire"),
    ("prince_blindness", "symbol_reveal", "prince_blind", "The prince is now completely blind, relying on the swallow's voice", ["prince", "swallow"], [], "sorrow", "close-up of empty eye sockets on the statue", "deliver_right_sapphire"),
    ("city_warmth_returns", "consequence", "city_warmth", "Poor children laugh as gold leaf pieces reach them", ["poor_people", "swallow"], ["gold_leaf"], "joy", "children playing with golden scraps in the street", "poor_people_receive_gold"),
    ("prince_reflection", "emotional_aftermath", "prince_inner_peace", "The prince feels inner peace despite losing all beauty", ["prince"], [], "acceptance", "close-up of dull lead statue with serene expression", "lead_statue_revealed"),
    ("winter_deepens", "setup", "winter_deepens", "Snow blankets the city as the swallow grows colder", ["swallow"], [], "foreboding", "snow-covered city and shivering swallow", "swallow_weakens"),
    ("city_rejects_statue", "emotional_aftermath", "statue_rejected", "The townspeople discard the ugly lead statue", ["townspeople"], ["lead_heart"], "injustice", "workers tearing down the grey statue", "lead_heart_remains"),
]


ASSET_EVENT_EFFECTS = {
    "remove_ruby": {"ruby": {"attached_to_prince": False, "current_holder": "swallow"}},
    "deliver_ruby": {"ruby": {"attached_to_prince": False, "current_holder": "recipient"}},
    "remove_left_sapphire": {"left_sapphire": {"attached_to_prince": False, "current_holder": "swallow"}},
    "deliver_left_sapphire": {"left_sapphire": {"attached_to_prince": False, "current_holder": "recipient"}},
    "remove_right_sapphire": {"right_sapphire": {"attached_to_prince": False, "current_holder": "swallow"}},
    "remove_sapphire_sequence": {"right_sapphire": {"attached_to_prince": False, "current_holder": "swallow"}},
    "deliver_right_sapphire": {"right_sapphire": {"attached_to_prince": False, "current_holder": "recipient"}},
    "remove_gold_leaf": {"gold_leaf": {"attached_to_prince": False, "current_holder": "swallow", "on_prince_percent": 60}},
    "deliver_gold_leaf": {"gold_leaf": {"attached_to_prince": False, "current_holder": "recipient", "on_prince_percent": 20}},
    "lead_exposed": {"gold_leaf": {"attached_to_prince": False, "on_prince_percent": 0}, "lead_heart": {"visible": True}},
    "lead_heart_remains": {"gold_leaf": {"attached_to_prince": False, "on_prince_percent": 0}, "lead_heart": {"visible": True, "current_holder": "townspeople"}},
}

INITIAL_ASSET_STATE = {
    "ruby": {"present": True, "attached_to_prince": True, "current_holder": "prince_statue"},
    "left_sapphire": {"present": True, "attached_to_prince": True, "current_holder": "prince_statue"},
    "right_sapphire": {"present": True, "attached_to_prince": True, "current_holder": "prince_statue"},
    "gold_leaf": {"present": True, "attached_to_prince": True, "current_holder": "prince_statue", "on_prince_percent": 100},
    "lead_heart": {"present": True, "visible": False, "current_holder": "prince_statue"},
}

ASSET_LABELS = {
    "ruby": "red ruby",
    "left_sapphire": "left blue sapphire",
    "right_sapphire": "right blue sapphire",
    "gold_leaf": "gold leaf",
    "lead_heart": "lead heart",
}


EVENT_CONTRACT_REFINEMENTS = {
    "remove_ruby": {
        "mandatory_visual_elements": [
            "empty ruby socket on the sword hilt",
            "no ruby on the prince statue, sword, hilt, body, chest, hands, or crown",
            "swallow holding the detached red ruby in its beak or feet",
            "ruby transfer readable at a glance",
        ],
        "forbidden_visual_elements": [
            "red ruby still attached to the prince statue",
            "ruby still attached to the sword hilt",
            "ruby on the prince chest, body, hands, or crown",
            "ruby touching the statue",
        ],
        "visual_goal_suffix": "show the after-removal state clearly: the prince statue has a visibly empty ruby socket on the sword hilt, no ruby anywhere on the prince or sword, and the swallow is carrying the detached red ruby",
        "camera_goal": "Close-up or mid-shot with the prince statue, the empty ruby socket, and the living swallow carrying the red ruby all visible in one frame",
        "emotion_goal": "First sacrifice made visually unmistakable: the ruby has left the prince and is now with the swallow",
        "continuity_constraints": [
            "ruby_attached=false",
            "the ruby is not attached to the prince, sword, hilt, body, chest, hands, or crown",
            "the empty ruby socket must be visible",
            "the swallow must carry the red ruby in its beak or feet",
        ],
    },
    "remove_left_sapphire": {
        "mandatory_visual_elements": [
            "first loss of sight",
            "one sapphire eye missing",
            "one sapphire eye still attached",
            "asymmetrical prince statue face",
        ],
        "forbidden_visual_elements": [
            "both sapphire eyes missing",
            "fully blind statue",
        ],
        "visual_goal_suffix": "show partial sight loss, not total blindness: one empty eye socket and the opposite sapphire still shining",
        "camera_goal": "Close-up on the prince statue face emphasizing one missing sapphire eye, one remaining blue sapphire, and facial asymmetry",
        "emotion_goal": "Quiet first sacrifice, sorrow with hesitation",
        "continuity_constraints": [
            "left sapphire is gone but right sapphire remains attached",
            "the prince is not fully blind yet",
        ],
    },
    "remove_right_sapphire": {
        "mandatory_visual_elements": [
            "both sapphire eyes missing",
            "prince statue fully blind",
            "final sapphire carried away",
            "no remaining sight",
        ],
        "forbidden_visual_elements": [
            "one sapphire eye still attached",
            "remaining seeing eye",
        ],
        "visual_goal_suffix": "show irreversible blindness: both eye sockets empty, no remaining blue sapphire eyes, final sapphire in the swallow's beak",
        "camera_goal": "Frontal shot of the fully blind prince statue with two empty eye sockets while the swallow holds the final sapphire",
        "emotion_goal": "Final sacrifice of sight, solemn resolve",
        "continuity_constraints": [
            "both sapphire eyes are gone",
            "the prince has no remaining sight",
        ],
    },
}


def _copy_asset_state(asset_state: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {asset: dict(values) for asset, values in asset_state.items()}


def _apply_asset_transition(
    asset_state: dict[str, dict[str, Any]],
    event: str,
    asset_event_effects: dict[str, dict[str, dict[str, Any]]] | None = None,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    event_effects = asset_event_effects if asset_event_effects is not None else ASSET_EVENT_EFFECTS
    next_state = _copy_asset_state(asset_state)
    transitions: list[dict[str, Any]] = []
    for asset, changes in event_effects.get(event, {}).items():
        before = dict(next_state.get(asset, {"present": True}))
        after = dict(before)
        after.update(changes)
        next_state[asset] = after
        transitions.append({"asset": asset, "before": before, "after": after})
    return next_state, transitions


def _visual_elements_from_transition(transition: dict[str, Any], asset_labels: dict[str, str] | None = None) -> list[str]:
    labels = asset_labels if asset_labels is not None else ASSET_LABELS
    asset = str(transition.get("asset", ""))
    label = labels.get(asset, asset.replace("_", " "))
    before = transition.get("before", {}) or {}
    after = transition.get("after", {}) or {}
    elements: list[str] = []
    if before.get("attached_to_prince") is True and after.get("attached_to_prince") is False:
        elements.append(f"detached {label}")
    holder = after.get("current_holder")
    if holder == "swallow":
        elements.append(f"swallow carrying {label}")
    elif holder == "recipient":
        elements.append(f"recipient holding {label}")
    if asset == "gold_leaf" and after.get("on_prince_percent", before.get("on_prince_percent", 100)) < before.get("on_prince_percent", 100):
        elements.append("gold leaf visibly removed from the prince statue")
    if asset == "lead_heart" and after.get("visible") is True and before.get("visible") is not True:
        elements.append("visible lead heart")
    return elements


def _forbidden_elements_from_transition(transition: dict[str, Any], asset_labels: dict[str, str] | None = None) -> list[str]:
    labels = asset_labels if asset_labels is not None else ASSET_LABELS
    asset = str(transition.get("asset", ""))
    label = labels.get(asset, asset.replace("_", " "))
    before = transition.get("before", {}) or {}
    after = transition.get("after", {}) or {}
    forbidden: list[str] = []
    if before.get("attached_to_prince") is True and after.get("attached_to_prince") is False:
        forbidden.append(f"{label} still attached to the prince statue")
    if asset == "gold_leaf" and after.get("on_prince_percent", 100) < 100:
        forbidden.append("fully intact gold-covered prince statue")
    return forbidden


def _continuity_constraints_from_state(asset_state: dict[str, dict[str, Any]], asset_labels: dict[str, str] | None = None) -> list[str]:
    labels = asset_labels if asset_labels is not None else ASSET_LABELS
    constraints: list[str] = []
    for asset, state in asset_state.items():
        label = labels.get(asset, asset.replace("_", " "))
        if state.get("attached_to_prince") is False:
            constraints.append(f"{label} is not attached to the prince statue")
        if asset == "gold_leaf" and int(state.get("on_prince_percent", 100) or 0) < 100:
            constraints.append(f"gold leaf remaining on prince is about {state.get('on_prince_percent')} percent")
        if asset == "lead_heart" and state.get("visible") is True:
            constraints.append("lead heart is visible")
    return constraints


def _scene_contract_for_beat(
    beat: dict[str, Any],
    before_state: dict[str, dict[str, Any]],
    after_state: dict[str, dict[str, Any]],
    transitions: list[dict[str, Any]],
    event_contract_refinements: dict[str, dict[str, Any]] | None = None,
    asset_labels: dict[str, str] | None = None,
) -> dict[str, Any]:
    refinements = event_contract_refinements if event_contract_refinements is not None else EVENT_CONTRACT_REFINEMENTS
    event = str(beat.get("event", "") or "")
    refinement = refinements.get(event, {})
    transition_mandatory: list[str] = []
    transition_forbidden: list[str] = []
    for transition in transitions:
        transition_mandatory.extend(_visual_elements_from_transition(transition, asset_labels))
        transition_forbidden.extend(_forbidden_elements_from_transition(transition, asset_labels))
    mandatory = list(dict.fromkeys((beat.get("mandatory_visual_elements") or []) + transition_mandatory + list(refinement.get("mandatory_visual_elements", []))))
    forbidden = list(dict.fromkeys(transition_forbidden + list(refinement.get("forbidden_visual_elements", []))))
    visual_goal = str(beat.get("visual_anchor") or beat.get("visual_goal") or "")
    if refinement.get("visual_goal_suffix"):
        visual_goal = f"{visual_goal}; {refinement['visual_goal_suffix']}"
    if transition_mandatory:
        visual_goal = f"{visual_goal}; audience clearly understands: {', '.join(transition_mandatory)}"
    continuity_constraints = _continuity_constraints_from_state(after_state, asset_labels)
    continuity_constraints = list(dict.fromkeys(continuity_constraints + list(refinement.get("continuity_constraints", []))))
    return {
        "event": beat.get("event"),
        "asset_state_before": before_state,
        "asset_state_after": after_state,
        "asset_transitions": transitions,
        "mandatory_visual_elements": mandatory,
        "forbidden_visual_elements": forbidden,
        "required_characters": list(beat.get("required_characters") or []),
        "required_objects": list(beat.get("required_objects") or []),
        "visual_goal": visual_goal,
        "camera_goal": refinement.get("camera_goal") or beat.get("visual_anchor") or beat.get("visual_goal"),
        "emotion_goal": refinement.get("emotion_goal") or beat.get("emotional_purpose") or beat.get("emotion"),
        "continuity_constraints": continuity_constraints,
    }


def _asset_contract_data_from_structure(structure: StoryStructure) -> dict[str, Any]:
    """Derive generic asset contract tables from an LLM-extracted StoryStructure.

    Mirrors the hardcoded Happy Prince tables (INITIAL_ASSET_STATE / ASSET_EVENT_EFFECTS /
    ASSET_LABELS) but built from the story's own assets and per-event asset_transfers, so
    the scene contracts and continuity ledger track real objects (rickshaw, seolleongtang).
    """
    initial_asset_state: dict[str, dict[str, Any]] = {}
    asset_labels: dict[str, str] = {}
    for asset in structure.assets:
        holder = asset.initial_holder or "scene"
        initial_asset_state[asset.id] = {
            "present": True,
            "current_holder": holder,
            "origin_holder": holder,
        }
        asset_labels[asset.id] = asset.display_name or asset.id.replace("_", " ")

    asset_event_effects: dict[str, dict[str, dict[str, Any]]] = {}
    for event in structure.events:
        effects: dict[str, dict[str, Any]] = {}
        for transfer in event.asset_transfers:
            asset_id = str(transfer.get("asset_id") or "").strip()
            to = str(transfer.get("to") or "").strip()
            if not asset_id:
                continue
            if to == "gone":
                effects[asset_id] = {"present": False, "current_holder": "gone"}
            elif to:
                effects[asset_id] = {"present": True, "current_holder": to}
        if effects:
            asset_event_effects[event.id] = effects

    return {
        "initial_asset_state": initial_asset_state,
        "asset_event_effects": asset_event_effects,
        "asset_labels": asset_labels,
        "event_contract_refinements": {},
    }


def _asset_contract_data_for_ruleset(ruleset: str | None, story_structure: StoryStructure | None = None) -> dict[str, Any]:
    if ruleset == HAPPY_PRINCE_RULESET:
        return {
            "initial_asset_state": INITIAL_ASSET_STATE,
            "asset_event_effects": ASSET_EVENT_EFFECTS,
            "asset_labels": ASSET_LABELS,
            "event_contract_refinements": EVENT_CONTRACT_REFINEMENTS,
        }
    if story_structure is not None and story_structure.assets:
        return _asset_contract_data_from_structure(story_structure)
    return {
        "initial_asset_state": {},
        "asset_event_effects": {},
        "asset_labels": {},
        "event_contract_refinements": {},
    }


def _attach_scene_contracts(beats: list[dict[str, Any]], ruleset: str | None = None, story_structure: StoryStructure | None = None) -> list[dict[str, Any]]:
    contract_data = _asset_contract_data_for_ruleset(ruleset, story_structure)
    asset_state = _copy_asset_state(contract_data["initial_asset_state"])
    for beat in beats:
        before = _copy_asset_state(asset_state)
        asset_state, transitions = _apply_asset_transition(
            asset_state,
            str(beat.get("event", "") or ""),
            contract_data["asset_event_effects"],
        )
        after = _copy_asset_state(asset_state)
        beat["scene_contract"] = _scene_contract_for_beat(
            beat,
            before,
            after,
            transitions,
            contract_data["event_contract_refinements"],
            contract_data["asset_labels"],
        )
    return beats


GENERIC_CORE_BEATS = [
    ("hook", "hook", "opening_hook", "Open with the central mystery or emotional question", [], [], "curiosity", "a striking visual moment that captures attention — dramatic lighting, unexpected angle, or bold color palette"),
    ("setup_world", "setup", "world_intro", "Introduce the world and main character", [], [], "hope", "wide establishing shot of the story's setting with atmospheric details and mood"),
    ("desire_or_problem", "setup", "central_problem", "Reveal the central desire or problem", [], [], "tension", "close-up on the character's face revealing the internal conflict or challenge"),
    ("first_turn", "turn", "first_turn", "Show the first meaningful change", [], [], "concern", "a sudden shift in the scene — new character enters, weather changes, or perspective flips"),
    ("sacrifice_or_choice", "sacrifice", "major_choice", "Show the key choice or sacrifice", [], [], "sacrifice", "tight framing on the decisive moment with dramatic contrast between light and shadow"),
    ("consequence", "consequence", "consequence", "Show the consequence of the choice", [], [], "reflection", "a quieter, more intimate scene showing the emotional aftermath of the decision"),
    ("climax", "climax", "climax", "Reach the emotional climax", [], [], "awe", "cinematic wide shot with dynamic composition capturing peak tension or revelation"),
    ("resolution", "resolution", "resolution", "Resolve the story meaning", [], [], "afterglow", "gentle closing image with warm, calming tones and a sense of closure"),
]

GENERIC_EXPANSION_BEATS = [
    ("world_detail", "setup", "world_detail", "Deepen the world with a specific detail or atmosphere", [], [], "immersion", "close-up environmental detail — weather, texture, or atmosphere that sets the mood", "setup_world"),
    ("character_depth", "setup", "character_depth", "Show the character's inner state before the problem", [], [], "empathy", "intimate portrait showing the character's emotional depth through expression and gesture", "setup_world"),
    ("problem_escalation", "turn", "problem_escalation", "The problem intensifies or a new obstacle appears", [], [], "tension", "dynamic composition with rising action — movement, changing light, or new threat entering the frame", "desire_or_problem"),
    ("ally_or_mentor", "relationship", "ally_encounter", "An ally, mentor, or friend appears", [], [], "warmth", "warm interaction scene between two characters with contrasting visual tones", "first_turn"),
    ("internal_conflict", "emotional_aftermath", "internal_conflict", "The character wrestles with doubt or fear", [], [], "conflict", "dual-tone scene showing inner turmoil — shadow and light competing on the character", "sacrifice_or_choice"),
    ("consequence_ripple", "consequence", "consequence_ripple", "The consequence affects others or spreads", [], [], "reflection", "wider shot showing the ripple of impact beyond the main character", "consequence"),
    ("dark_moment", "emotional_aftermath", "dark_moment", "The lowest point before the climax", [], [], "despair", "bleak, desaturated scene with heavy shadows and sparse composition", "climax"),
    ("meaning_revealed", "symbol_reveal", "meaning_revealed", "The deeper meaning becomes clear", [], [], "insight", "symbolic close-up — a small detail that reveals the story's deeper meaning", "resolution"),
]


# ════════════════════════════════════════════════════════════════
# Scene count calculation
# ════════════════════════════════════════════════════════════════

def calculate_target_scene_count(duration_seconds: int) -> int:
    """Return the ideal scene count for a given duration.

    Target: ~6 seconds per scene, clamped to sensible bands.
    """
    base = int(round(duration_seconds / 6.0))
    if duration_seconds <= 65:
        return max(3, min(11, base))
    if duration_seconds <= 80:
        return max(11, min(13, base))
    if duration_seconds <= 140:
        return max(18, min(22, base))
    if duration_seconds <= 200:
        return max(27, min(32, base))
    # Long-form (> 200s): keep scaling continuously so 10-15 min stories get
    # proportional scene density instead of flattening at ~40 scenes. Target
    # ~15s per scene above the 200s band to keep image/TTS cost reasonable.
    return max(36, int(round(duration_seconds / 15.0)))


# ════════════════════════════════════════════════════════════════
# Template selection helpers
# ════════════════════════════════════════════════════════════════

def _is_happy_prince_topic(topic: str, essence: str | None = None) -> bool:
    text = f"{topic or ''} {essence or ''}".replace(" ", "").lower()
    return "행복한왕자" in text or "happyprince" in text


BeatTuple = tuple[str, str, str, str, list[str], list[str], str, str]
ExpansionTuple = tuple[str, str, str, str, list[str], list[str], str, str, str]


def _beat_type_for_event(event, index: int, total: int) -> str:
    """Classify a structure event into a beat_type used for trimming priority."""
    if event.asset_transfers:
        return "asset_transfer"
    act = (event.act or "").lower()
    if index == 0 or act == "beginning":
        return "hook" if index == 0 else "setup"
    if index >= total - 1 or act == "ending":
        return "resolution" if index >= total - 1 else "climax"
    category = (event.category or "").lower()
    if category == "consequence":
        return "consequence"
    return "turn"


def _core_beats_from_structure(structure: StoryStructure) -> list[BeatTuple]:
    """Turn an LLM-extracted StoryStructure into duration-engine core beats.

    Data-driven replacement for GENERIC_CORE_BEATS / HAPPY_PRINCE_CORE_BEATS:
    the beats are the story's own events, so long-form expansion redistributes
    the real narrative instead of a fixed abstract skeleton.
    """
    beats: list[BeatTuple] = []
    total = len(structure.events)
    for index, event in enumerate(structure.events):
        beat_type = _beat_type_for_event(event, index, total)
        required_objects = list(event.required_objects)
        for transfer in event.asset_transfers:
            asset_id = str(transfer.get("asset_id") or "").strip()
            if asset_id and asset_id not in required_objects:
                required_objects.append(asset_id)
        visual_goal = event.purpose or "a meaningful story moment"
        beats.append((
            event.id,
            beat_type,
            event.id,
            event.purpose,
            list(event.required_characters),
            required_objects,
            event.emotion or "neutral",
            visual_goal,
        ))
    return beats


def _select_template(
    topic: str,
    essence: str | None = None,
    story_plan: dict[str, Any] | None = None,
    story_structure: StoryStructure | None = None,
) -> tuple[str, list[BeatTuple], list[ExpansionTuple]]:
    """Return (ruleset, core_beats, expansion_beats)."""
    requested_ruleset = (story_plan or {}).get("ruleset")
    is_happy = requested_ruleset == HAPPY_PRINCE_RULESET or (
        not requested_ruleset and _is_happy_prince_topic(topic, essence)
    )
    if is_happy:
        return HAPPY_PRINCE_RULESET, HAPPY_PRINCE_CORE_BEATS, HAPPY_PRINCE_EXPANSION_BEATS
    if story_structure is not None and story_structure.events:
        ruleset = str(requested_ruleset or "generic")
        return ruleset, _core_beats_from_structure(story_structure), GENERIC_EXPANSION_BEATS
    if requested_ruleset:
        return str(requested_ruleset), GENERIC_CORE_BEATS, GENERIC_EXPANSION_BEATS
    return "generic", GENERIC_CORE_BEATS, GENERIC_EXPANSION_BEATS


# ════════════════════════════════════════════════════════════════
# Beat selection logic
# ════════════════════════════════════════════════════════════════

def _expanded_beats(
    core_beats: list[BeatTuple],
    expansion_beats: list[ExpansionTuple],
    target_scene_count: int,
) -> list[BeatTuple]:
    """Select source beats to reach *target_scene_count*.

    Strategy:
    1. Start with the frozen core beat list.
    2. If we need more scenes, insert expansion beats at designated anchors.
    3. If we still need more, generate synthetic deepening beats via round-robin.
    4. If we need fewer scenes, trim by importance while keeping source order.
    """
    if target_scene_count <= 0:
        return list(core_beats)

    if target_scene_count < len(core_beats):
        hook = core_beats[0]
        resolution = core_beats[-1]
        middle = list(enumerate(core_beats[1:-1], start=1))
        priority = {
            "climax": 100,
            "asset_transfer": 95,
            "sacrifice": 95,
            "symbol_reveal": 85,
            "consequence": 75,
            "turn": 70,
            "consequence_setup": 65,
            "relationship": 60,
            "emotional_aftermath": 55,
            "setup": 50,
        }
        keep_slots = max(0, target_scene_count - 2)
        must_keep_rank = {"remove_ruby": 0, "remove_gold_leaf": 1, "swallow_dies": 2, "heavenly_resolution": 3}
        must_keep_candidates = sorted(
            [(idx, beat) for idx, beat in middle if beat[2] in must_keep_rank],
            key=lambda item: must_keep_rank[item[1][2]],
        )
        selected_indexes = {idx for idx, _beat in must_keep_candidates[:keep_slots]}
        remaining_slots = max(0, keep_slots - len(selected_indexes))
        selected_indexes.update(
            idx for idx, _beat in sorted(
                [item for item in middle if item[0] not in selected_indexes],
                key=lambda item: (priority.get(item[1][1], 40), -item[0]),
                reverse=True,
            )[:remaining_slots]
        )
        selected_middle = [beat for idx, beat in middle if idx in selected_indexes]
        return [hook] + selected_middle + [resolution]

    beats = list(core_beats)
    if target_scene_count > len(beats) and expansion_beats:
        beat_id_to_idx = {b[0]: i for i, b in enumerate(beats)}
        for exp_beat in expansion_beats:
            if len(beats) >= target_scene_count:
                break
            anchor = exp_beat[8]
            anchor_idx = beat_id_to_idx.get(anchor)
            if anchor_idx is not None:
                insert_pos = min(anchor_idx + 1, len(beats) - 1)
                new_beat: BeatTuple = exp_beat[:8]  # type: ignore[assignment]
                beats.insert(insert_pos, new_beat)
                beat_id_to_idx = {b[0]: i for i, b in enumerate(beats)}

    if len(beats) < target_scene_count:
        idx = 0
        used_suffixes: set[str] = set()
        while len(beats) < target_scene_count:
            source = core_beats[idx % len(core_beats)]
            beat_id, beat_type, event, purpose, chars, objects, emotion, visual_goal = source
            suffix_num = len(beats) + 1
            suffix_key = f"{beat_id}_deep_{suffix_num}"
            while suffix_key in used_suffixes:
                suffix_num += 1
                suffix_key = f"{beat_id}_deep_{suffix_num}"
            used_suffixes.add(suffix_key)

            if beat_type in {"asset_transfer", "sacrifice", "climax", "resolution"}:
                new_type = "emotional_aftermath"
                new_purpose = f"Show the emotional weight after: {purpose}"
            elif beat_type == "consequence_setup":
                new_type = "setup"
                new_purpose = f"Deepen the specific human need before the action: {purpose}"
            elif beat_type == "consequence":
                new_type = "emotional_aftermath"
                new_purpose = f"Show the lasting impact of: {purpose}"
            elif beat_type == "symbol_reveal":
                new_type = "symbol_reveal"
                new_purpose = f"Hold on the symbol and its meaning: {purpose}"
            else:
                new_type = "setup"
                new_purpose = f"Add distinct context enriching: {purpose}"

            insert_at = min(len(beats) - 1, (idx % max(1, len(beats) - 1)) + 1)
            beats.insert(insert_at, (suffix_key, new_type, event, new_purpose, chars, objects, emotion, visual_goal))
            idx += 1

    return beats[:target_scene_count]


# ════════════════════════════════════════════════════════════════
# Emotion curve distribution
# ════════════════════════════════════════════════════════════════

def _distribute_emotions(beats: list[dict[str, Any]], duration_seconds: int) -> None:
    """Ensure the emotion curve doesn't stagnate across consecutive scenes."""
    emotion_alternatives = {
        "sorrow": ["melancholy", "ache", "wistfulness"],
        "sacrifice": ["devotion", "selflessness", "resolve"],
        "compassion": ["empathy", "tenderness", "pity"],
        "hope": ["warmth", "optimism", "anticipation"],
        "relief": ["gratitude", "comfort", "lightness"],
    }
    for i in range(1, len(beats) - 1):
        prev_emo = beats[i - 1].get("emotion", "")
        curr_emo = beats[i].get("emotion", "")
        next_emo = beats[i + 1].get("emotion", "") if i + 1 < len(beats) else ""
        if prev_emo == curr_emo == next_emo and curr_emo in emotion_alternatives:
            alts = emotion_alternatives[curr_emo]
            beats[i]["emotion"] = alts[(i - 1) % len(alts)]


def _expansion_parent_map(expansion_template: list[ExpansionTuple]) -> dict[str, str]:
    return {beat_id: insert_after for beat_id, *_rest, insert_after in expansion_template}


def _template_to_blueprint_beats(core_template: list[BeatTuple]) -> list[StoryBlueprintBeat]:
    total = len(core_template)
    beats: list[StoryBlueprintBeat] = []
    for source_order, (beat_id, _beat_type, event, purpose, chars, objects, emotion, visual_goal) in enumerate(core_template, start=1):
        beats.append(StoryBlueprintBeat(
            beat_id=beat_id,
            act=act_for_index(source_order, total),
            core_event=event,
            narrative_purpose=purpose,
            required_characters=list(chars),
            required_objects=list(objects),
            emotion=emotion,
            visual_goal=visual_goal,
            mandatory_visual_elements=mandatory_visual_elements(event, list(chars), list(objects), visual_goal),
            source_order=source_order,
        ))
    return beats


def _min_distinct_events(duration_seconds: int) -> int:
    # The requirement must never exceed the number of scenes we actually generate,
    # or short videos become impossible (e.g. a 20s video makes 3 scenes but the old
    # flat "5" required 5 distinct events → guaranteed QA failure). Cap the target at
    # the scene count so a 3-scene video needs at most 3 distinct events.
    #
    # Bands are keyed on *effective* seconds. A nominal 60s video becomes ~66-78s
    # effective once voice_speed_factor (>1.0) is applied, so the "60s tier" must
    # extend past 65s — otherwise a plain 60s request lands in the long-form band
    # and demands 8 distinct events, which a well-formed 7-beat 60s story cannot
    # satisfy (a scene reuses events; distinct-event *types* stay ~5-7). Ramp the
    # requirement gradually rather than jumping 5→8 at a hard 65s cliff.
    if duration_seconds <= 85:
        base = 6
    elif duration_seconds <= 120:
        base = 8
    elif duration_seconds <= 180:
        base = 12
    elif duration_seconds <= 300:
        base = 15
    else:
        # Long-form: ~1 distinct event per 20s so a 10-15 min story keeps a
        # steadily growing set of events (still capped at scene_count below).
        base = int(round(duration_seconds / 20.0))
    scene_count = calculate_target_scene_count(duration_seconds)
    return max(1, min(base, scene_count))


# ════════════════════════════════════════════════════════════════
# Public API
# ════════════════════════════════════════════════════════════════

def build_story_blueprint(
    duration_seconds: int,
    topic: str,
    essence: str | None = None,
    script: Script | None = None,
    story_plan: dict[str, Any] | None = None,
    story_structure: StoryStructure | None = None,
    voice_speed_factor: float = 1.0,
) -> dict[str, Any]:
    """Build a duration-aware Story Blueprint and expanded scene plan.

    Scene count follows the EFFECTIVE duration (duration × voice_speed_factor): at a
    faster playback speed more narration is spoken in the same wall-clock time, so
    the story needs proportionally more scenes to actually fill the requested
    seconds. This value flows into script generation and every duration QA gate, so
    they all stay consistent.
    """
    effective_seconds = max(1, int(round(duration_seconds * max(0.1, voice_speed_factor))))
    target_scene_count = calculate_target_scene_count(effective_seconds)
    plan = build_duration_plan(duration_seconds, target_scene_count)
    ruleset, core_template, expansion_template = _select_template(topic, essence, story_plan, story_structure)
    frozen_beats = _template_to_blueprint_beats(core_template)
    selected = _expanded_beats(core_template, expansion_template, target_scene_count)
    expanded_scenes = build_expanded_scenes(
        selected_beats=selected,
        frozen_beats=frozen_beats,
        plan=plan,
        expansion_parent_by_id=_expansion_parent_map(expansion_template),
    )
    beats = [scene.to_beat_dict(index) for index, scene in enumerate(expanded_scenes, start=1)]

    if duration_seconds >= 70:
        _distribute_emotions(beats, duration_seconds)
        for beat in beats:
            beat["emotional_purpose"] = beat.get("emotion", beat.get("emotional_purpose", ""))
    _attach_scene_contracts(beats, ruleset, story_structure)

    non_setup_events = {
        b["event"] for b in beats
        if b["event"] not in {"opening_hook", "world_intro", "prince_intro", "city_observation"}
    }
    expected_order = [b["event"] for b in beats]
    # The distinct-event requirement can never exceed the number of distinct events
    # the blueprint actually contains. Long-form expansion adds scenes by *reusing*
    # core events (deepening beats), so a story whose source structure only has N
    # distinct events can never surface more than N — demanding >N is unsatisfiable
    # and fails Duration Structure QA for every well-formed script. QA (Check 7)
    # counts distinct beat['event'] values, so cap on exactly that set.
    available_distinct_events = len({b.get("event") for b in beats if b.get("event")})
    event_dependency_graph = build_event_dependency_graph(story_plan) if story_plan else None
    density_expectations = (story_plan or {}).get("density_expectations", {})

    return {
        "duration_seconds": duration_seconds,
        # Effective seconds (duration × speed) drives scene count / band checks so a
        # faster speed produces more scenes to fill the same wall-clock duration.
        "effective_seconds": effective_seconds,
        "target_scene_count": target_scene_count,
        "scene_duration_target": plan.scene_duration_target,
        "duration_plan": plan.to_dict(),
        "ruleset": ruleset,
        "key_terms": list(story_structure.key_terms) if story_structure is not None else [],
        "story_plan": story_plan,
        "event_dependency_graph": event_dependency_graph,
        "density_expectations": density_expectations,
        "scene_purpose_expectations": {"require_unique_purpose": True, "require_new_information": True},
        "blueprint_beats": [beat.to_dict() for beat in frozen_beats],
        "beats": beats,
        "qa_expectations": {
            "required_events": sorted(non_setup_events),
            "expected_order": expected_order,
            "forbidden_repetition": True,
            "require_parent_beat_id": True,
            "require_scene_role": True,
            "forbid_repeated_role_emotion_anchor": True,
            "require_mandatory_visual_alignment": True,
            "act_distribution": dict(plan.act_distribution),
            "require_event_dependencies": bool(story_plan),
            "require_scene_purpose": True,
            "density_expectations": density_expectations,
            "scene_duration_hard_min": 3.0,
            "scene_duration_hard_max": 9.0,
            "min_distinct_events": min(_min_distinct_events(effective_seconds), available_distinct_events),
            "min_distinct_beat_types": 5 if duration_seconds >= 120 else 3,
        },
    }


def retarget_story_blueprint_to_scene_count(story_blueprint: dict[str, Any], scene_count: int, duration_seconds: int | None = None) -> dict[str, Any]:
    """Adjust a blueprint for externally supplied scripts with fixed scene count."""
    duration = int(duration_seconds or story_blueprint.get("duration_seconds", 60) or 60)
    plan = build_duration_plan(duration, scene_count)
    story_blueprint["duration_seconds"] = duration
    story_blueprint["target_scene_count"] = scene_count
    story_blueprint["scene_duration_target"] = plan.scene_duration_target
    story_blueprint["duration_plan"] = plan.to_dict()
    beats = list(story_blueprint.get("beats", []) or [])[:scene_count]
    for index, beat in enumerate(beats, start=1):
        if isinstance(beat, dict):
            beat["scene"] = index
            beat["scene_id"] = f"scene_{index:02d}"
            beat["expected_duration_seconds"] = plan.scene_duration_target
            if index <= plan.beginning_scene_count:
                beat["act"] = "beginning"
            elif index <= plan.beginning_scene_count + plan.middle_scene_count:
                beat["act"] = "middle"
            else:
                beat["act"] = "ending"
    story_blueprint["beats"] = _attach_scene_contracts(beats, story_blueprint.get("ruleset"))
    qa = story_blueprint.setdefault("qa_expectations", {})
    qa["act_distribution"] = dict(plan.act_distribution)
    qa["require_parent_beat_id"] = True
    qa["require_scene_role"] = True
    qa["forbid_repeated_role_emotion_anchor"] = True
    qa["require_mandatory_visual_alignment"] = True
    return story_blueprint


def concise_blueprint_for_prompt(story_blueprint: dict[str, Any]) -> str:
    """Generate a compact text summary of the blueprint for LLM prompts."""
    plan = story_blueprint.get("duration_plan", {}) or {}
    act_distribution = plan.get("act_distribution") or story_blueprint.get("qa_expectations", {}).get("act_distribution", {})
    story_plan = story_blueprint.get("story_plan") or {}
    dependency_edges = (story_blueprint.get("event_dependency_graph") or {}).get("edges", []) or []
    dependency_text = ", ".join(
        f"{edge.get('from')}→{edge.get('to')}"
        for edge in dependency_edges[:12]
        if isinstance(edge, dict) and edge.get("from") and edge.get("to")
    )
    lines = [
        f"Duration blueprint: {story_blueprint.get('duration_seconds')}s, exactly {story_blueprint.get('target_scene_count')} scenes, about {story_blueprint.get('scene_duration_target')}s per scene.",
        f"Required structure: beginning/middle/ending scene counts = {act_distribution} (25% / 50% / 25%).",
    ]
    if story_plan:
        lines.append(f"Story plan central question: {story_plan.get('central_question')}")
        lines.append(f"Theme statement: {story_plan.get('theme_statement')}")
        lines.append(f"Density expectation: {story_plan.get('density_expectations')}")
    if dependency_text:
        lines.append(f"Required event dependency chain examples: {dependency_text}")
    lines.append(
        "⚑ HIGHEST-PRIORITY STRUCTURE (overrides plot-matching for these two scenes only): "
        "Scene 1 is a swipe-stopping HOOK — it must NOT begin narrating the story, must hide character "
        "names, and must provoke '왜?' curiosity within 3 seconds. The FINAL scene is a closing "
        "REALIZATION — its last card must deliver a clear moral / life lesson / warm lingering "
        "reflection (교훈·여운), never a flat action or an abrupt stop. Both scenes' visual_tone MUST be "
        "'emotional'. All scenes BETWEEN them follow the plot beats faithfully and in order."
    )
    lines.append("Each generated scene MUST match the expanded scene with the same scene number:")
    blueprint_beats = list(story_blueprint.get("beats", []))
    total_scenes = len(blueprint_beats)
    for beat_index, beat in enumerate(blueprint_beats, start=1):
        contract = beat.get("scene_contract", {}) if isinstance(beat, dict) else {}
        scene_number = beat.get("scene") or beat_index
        # The blueprint is framed to the model as the single source of truth, so the
        # HOOK (first scene) and the closing REALIZATION (last scene) must be enforced
        # HERE — otherwise the beat's story-content fields push the model to simply
        # start/finish narrating the plot and the separate hook/lesson bullets lose.
        role_override = ""
        if beat_index == 1:
            role_override = (
                " ⚑ SCENE_ROLE OVERRIDE — THIS IS THE HOOK SCENE, NOT THE STORY START: "
                "ignore any instinct to begin narrating the plot here. Its ONLY job is to stop the "
                "swipe in 3 seconds. Do NOT introduce characters chronologically or set the scene "
                "('옛날 옛적에', '어느 날', '한 소년이 살았습니다' 등 금지). HIDE all character names (use "
                "'그', '그녀', '한 소년'). Deliver a shocking/emotional/philosophical/sacrificial hook, "
                "then a twist, then a curiosity question ('왜…?', '…했을까요?'). visual_tone MUST be "
                "'emotional'. The event/visual_anchor below is only the emotional SUBJECT of the hook — "
                "render it as a teaser, never as the opening of the plot."
            )
        elif beat_index == total_scenes and total_scenes > 1:
            role_override = (
                " ⚑ SCENE_ROLE OVERRIDE — THIS IS THE CLOSING REALIZATION SCENE: after faithfully "
                "landing the story's factual ending, the FINAL card MUST deliver the takeaway — a clear "
                "moral, life lesson, or warm lingering realization (교훈/여운). Do NOT end on a bare "
                "physical action ('그는 떠났습니다') or trail off; end on a deep, poetic, complete "
                "reflection that states what the whole story MEANS. visual_tone MUST be 'emotional'."
            )
        lines.append(
            ("Scene {scene}: parent_beat_id={parent}; scene_role={role}; act={act}; "
            "event={event}; original_beat_type={beat_type}; emotional_purpose={emotion}; "
            "purpose={purpose}; visual_anchor={anchor}; characters={characters}; objects={objects}; "
            "SCENE_CONTRACT mandatory_visual_elements={contract_visuals}; forbidden_visual_elements={forbidden}; "
            "asset_state_after={asset_after}; camera_goal={camera}; emotion_goal={emotion_goal}; continuity_constraints={continuity}" + role_override).format(
                scene=beat.get("scene"),
                parent=beat.get("parent_beat_id") or beat.get("beat_id"),
                role=beat.get("scene_role") or beat.get("beat_type"),
                act=beat.get("act"),
                event=beat.get("event"),
                beat_type=beat.get("beat_type"),
                emotion=beat.get("emotional_purpose") or beat.get("emotion"),
                purpose=beat.get("narrative_purpose"),
                anchor=beat.get("visual_anchor") or beat.get("visual_goal"),
                characters=contract.get("required_characters", beat.get("required_characters", [])),
                objects=contract.get("required_objects", beat.get("required_objects", [])),
                contract_visuals=contract.get("mandatory_visual_elements", beat.get("mandatory_visual_elements", [])),
                forbidden=contract.get("forbidden_visual_elements", []),
                asset_after=contract.get("asset_state_after", {}),
                camera=contract.get("camera_goal"),
                emotion_goal=contract.get("emotion_goal"),
                continuity=contract.get("continuity_constraints", []),
            )
        )
    lines.append("")
    lines.append("CRITICAL EXPANSION RULES FOR DURATION:")
    lines.append("• 60s is the base density; 70s+ must add distinct original-story beats, not padded repeats.")
    lines.append("• Every scene MUST provide NEW story information — never repeat an earlier scene's meaning in different words.")
    lines.append("• Match each scene's parent_beat_id, scene_role, event, emotional_purpose, visual_anchor, and SCENE_CONTRACT.")
    lines.append("• Image prompts must translate SCENE_CONTRACT exactly: include mandatory_visual_elements, exclude forbidden_visual_elements, and obey asset_state_after.")
    lines.append("• Do not merge, skip, reorder, or repeat expanded scenes.")
    lines.append("• The same scene_role + emotional_purpose + visual_anchor combination is forbidden.")
    lines.append("• Mandatory visual elements MUST appear concretely in BOTH narration and image_prompt.")
    lines.append("• event scenes advance plot; emotion scenes show aftermath; symbol scenes focus symbolic objects; visual_lingering scenes create visual pause without repeating narration.")
    lines.append("• Every scene must satisfy its Scene Purpose contract: add at least one new event, emotion, consequence, symbol, theme movement, relationship change, or visual meaning.")
    lines.append("• Do not show a consequence before its prerequisite event; Ruby delivery must happen after Ruby removal and create a visible consequence.")
    return "\n".join(lines)
