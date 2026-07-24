"""Prompt translation and scene-contract conflict resolution utilities."""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any


@dataclass(frozen=True)
class PromptSource:
    name: str
    priority: int
    text: str


@dataclass(frozen=True)
class SceneContractState:
    scene_number: int | None = None
    ruby_attached: bool | None = None
    left_sapphire_attached: bool | None = None
    right_sapphire_attached: bool | None = None
    gold_leaf_percent: int | None = None
    lead_heart_present: bool | None = None
    lead_exposed: bool | None = None
    swallow_alive: bool | None = None
    prince_is_statue: bool | None = None
    prince_beauty_level: int | None = None
    spiritual_scene: bool = False


_BOOLEAN_KEYS = {
    "ruby": "ruby_attached",
    "ruby_attached": "ruby_attached",
    "left_sapphire": "left_sapphire_attached",
    "left_sapphire_attached": "left_sapphire_attached",
    "right_sapphire": "right_sapphire_attached",
    "right_sapphire_attached": "right_sapphire_attached",
    "lead_heart": "lead_heart_present",
    "lead_heart_present": "lead_heart_present",
    "lead_exposed": "lead_exposed",
    "swallow_alive": "swallow_alive",
    "prince_is_statue": "prince_is_statue",
}

_SPIRITUAL_MARKERS = ("heaven", "heavenly", "spiritual", "soul", "angel", "천국", "하늘", "영혼", "천사")


def _bool_from_text(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if value is None:
        return None
    lower = str(value).strip().lower()
    if lower in {"true", "yes", "1", "present", "attached", "alive"}:
        return True
    if lower in {"false", "no", "0", "absent", "missing", "removed", "detached", "dead"}:
        return False
    return None


def _int_from_text(value: Any) -> int | None:
    if isinstance(value, (int, float)):
        return int(value)
    if value is None:
        return None
    match = re.search(r"-?\d+", str(value))
    return int(match.group(0)) if match else None


def _flatten_scene_state(scene_state: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(scene_state, dict):
        return {}
    state = dict(scene_state)
    if isinstance(state.get("state"), dict):
        state.update(state["state"])
    if isinstance(state.get("after"), dict):
        state.update(state["after"])
    return state


def scene_contract_from_state(scene_state: dict[str, Any] | None, continuity_prompt: str | None = None) -> SceneContractState:
    state = _flatten_scene_state(scene_state)
    prince = state.get("prince", {}) if isinstance(state.get("prince"), dict) else {}
    swallow = state.get("swallow", {}) if isinstance(state.get("swallow"), dict) else {}
    character_state = state.get("character_state", {}) if isinstance(state.get("character_state"), dict) else {}
    asset_state = state.get("asset_state", {}) if isinstance(state.get("asset_state"), dict) else {}

    kwargs: dict[str, Any] = {}
    if "scene_number" in state:
        kwargs["scene_number"] = _int_from_text(state.get("scene_number"))

    def asset_attached(asset_id: str, fallback_key: str | None = None) -> bool | None:
        asset = asset_state.get(asset_id, {}) if isinstance(asset_state.get(asset_id), dict) else {}
        attached = _bool_from_text(asset.get("attached_to_prince"))
        if attached is None:
            holder = str(asset.get("current_holder") or asset.get("attached_to") or "").lower()
            if holder:
                attached = "prince" in holder
        if attached is None and fallback_key:
            attached = _bool_from_text(prince.get(fallback_key, state.get(fallback_key)))
        return attached

    kwargs["ruby_attached"] = asset_attached("ruby", "ruby")
    kwargs["left_sapphire_attached"] = asset_attached("left_sapphire", "left_sapphire")
    kwargs["right_sapphire_attached"] = asset_attached("right_sapphire", "right_sapphire")
    kwargs["gold_leaf_percent"] = _int_from_text(
        (asset_state.get("gold_leaf", {}) or {}).get("on_prince_percent") if isinstance(asset_state.get("gold_leaf"), dict) else None
    )
    if kwargs["gold_leaf_percent"] is None:
        kwargs["gold_leaf_percent"] = _int_from_text(prince.get("gold_leaf_percent", state.get("gold_leaf")))
    kwargs["lead_heart_present"] = _bool_from_text(prince.get("lead_heart", state.get("lead_heart")))
    kwargs["lead_exposed"] = _bool_from_text(prince.get("lead_exposed", state.get("lead_exposed")))
    kwargs["swallow_alive"] = _bool_from_text(swallow.get("alive", state.get("swallow_alive")))
    if kwargs["swallow_alive"] is None:
        kwargs["swallow_alive"] = _bool_from_text((character_state.get("swallow", {}) or {}).get("alive") if isinstance(character_state.get("swallow"), dict) else None)
    kwargs["prince_is_statue"] = _bool_from_text(prince.get("is_statue", state.get("prince_is_statue")))
    if kwargs["prince_is_statue"] is None:
        kwargs["prince_is_statue"] = _bool_from_text((character_state.get("prince", {}) or {}).get("is_statue") if isinstance(character_state.get("prince"), dict) else None)
    kwargs["prince_beauty_level"] = _int_from_text(prince.get("beauty_level", state.get("prince_beauty_level")))

    parsed = scene_contract_from_prompt(continuity_prompt or "")
    merged = parsed.__dict__ | {key: value for key, value in kwargs.items() if value is not None}
    if continuity_prompt and any(marker in continuity_prompt.lower() for marker in _SPIRITUAL_MARKERS):
        merged["spiritual_scene"] = True
    return SceneContractState(**merged)


def scene_contract_from_prompt(prompt: str | None) -> SceneContractState:
    text = prompt or ""
    lower = text.lower()
    kwargs: dict[str, Any] = {}
    scene_match = re.search(r"scene[_\s-]*(\d+)", lower)
    if scene_match:
        kwargs["scene_number"] = int(scene_match.group(1))
    for key, attr in _BOOLEAN_KEYS.items():
        match = re.search(rf"\b{re.escape(key)}\s*=\s*(true|false|0|1)\b", lower)
        if match:
            kwargs[attr] = _bool_from_text(match.group(1))
    gold_match = re.search(r"\bgold_leaf\s*=\s*(\d+)", lower)
    if gold_match:
        kwargs["gold_leaf_percent"] = int(gold_match.group(1))
    beauty_match = re.search(r"\bprince_beauty_level\s*=\s*(\d+)", lower)
    if beauty_match:
        kwargs["prince_beauty_level"] = int(beauty_match.group(1))
    if "no ruby" in lower or "ruby is not attached" in lower or "ruby detached" in lower:
        kwargs["ruby_attached"] = False
    if "both sapphire eyes are missing" in lower:
        kwargs["left_sapphire_attached"] = False
        kwargs["right_sapphire_attached"] = False
    if "left sapphire eye is missing" in lower:
        kwargs["left_sapphire_attached"] = False
    if "right sapphire eye is missing" in lower:
        kwargs["right_sapphire_attached"] = False
    if "lead_exposed=true" in lower or "visible dull gray lead" in lower:
        kwargs["lead_exposed"] = True
    if any(marker in lower for marker in _SPIRITUAL_MARKERS):
        kwargs["spiritual_scene"] = True
    return SceneContractState(**kwargs)


def build_happy_prince_canonical_context(contract: SceneContractState | None, prompt_hint: str = "") -> str:
    if contract is None:
        contract = SceneContractState()
    parts = ["Canonical Happy Prince identity: the Happy Prince is a statue, not a living human."]
    gold = contract.gold_leaf_percent
    if gold is None or gold >= 100:
        parts.append("The prince statue may be gilded with intact gold leaf only if the Scene Contract says gold_leaf=100.")
    elif gold <= 20:
        parts.append(f"The prince statue is mostly dull gray lead with only about {gold}% gold leaf remaining.")
    else:
        parts.append(f"The prince statue has reduced, patchy gold leaf at about {gold}% with visible worn areas.")
    if contract.ruby_attached is False:
        parts.append("The ruby is not attached to the prince; the prince has an empty ruby socket and no ruby on sword, hilt, chest, crown, or body.")
    elif contract.ruby_attached is True:
        parts.append("The ruby may be attached to the prince only because the Scene Contract still marks ruby=true.")
    if contract.left_sapphire_attached is False and contract.right_sapphire_attached is False:
        parts.append("Both sapphire eyes are missing; both eye sockets are empty and dull.")
    elif contract.left_sapphire_attached is False:
        parts.append("The left sapphire eye is missing; the left socket is empty and dull.")
    elif contract.right_sapphire_attached is False:
        parts.append("The right sapphire eye is missing; the right socket is empty and dull.")
    if contract.lead_exposed is True:
        parts.append("Visible dull gray lead is exposed; do not restore the statue to polished full gold.")
    if contract.swallow_alive is False and not contract.spiritual_scene:
        parts.append("The swallow is dead in this earthly scene; do not show a living or flying swallow.")
    elif contract.swallow_alive is not False or "swallow" in prompt_hint.lower() or "제비" in prompt_hint:
        parts.append("Canonical Swallow identity: the swallow is a living small bird with blue feathers and a white chest, never a metallic, golden, bronze, stone, or statue bird.")
    return " ".join(parts)


def merge_prompt_sources(sources: list[PromptSource]) -> str:
    ordered = sorted((source for source in sources if source.text and source.text.strip()), key=lambda source: source.priority)
    return ". ".join(source.text.strip().strip(".") for source in ordered) + "."


def _split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text or "")
    return [part.strip() for part in parts if part and part.strip()]


def _is_negative_constraint(lower: str) -> bool:
    return any(marker in lower for marker in ("do not", "don't", "never", "must not", "no ", "not ", "without", "forbid", "avoid", "ignore any earlier"))


def _drop_if_positive(sentence: str, patterns: list[str]) -> bool:
    lower = sentence.lower()
    if _is_negative_constraint(lower):
        return False
    return any(re.search(pattern, lower) for pattern in patterns)


def _has_sapphire_remaining_conflict(sentence: str, patterns: list[str]) -> bool:
    lower = sentence.lower()
    return any(re.search(pattern, lower) for pattern in patterns)


def _normalized_contract_block(contract: SceneContractState) -> str:
    parts = ["NORMALIZED SCENE CONTRACT:" ]
    if contract.scene_number is not None:
        parts.append(f"scene_{contract.scene_number:02d}")
    if contract.ruby_attached is False:
        parts.append("ruby_attached=false; no ruby on prince/sword/hilt/body/chest")
    elif contract.ruby_attached is True:
        parts.append("ruby_attached=true")
    if contract.left_sapphire_attached is False:
        parts.append("left_sapphire_attached=false; left eye socket empty")
    elif contract.left_sapphire_attached is True:
        parts.append("left_sapphire_attached=true")
    if contract.right_sapphire_attached is False:
        parts.append("right_sapphire_attached=false; right eye socket empty")
    elif contract.right_sapphire_attached is True:
        parts.append("right_sapphire_attached=true")
    if contract.gold_leaf_percent is not None:
        parts.append(f"gold_leaf={contract.gold_leaf_percent}")
    if contract.lead_exposed is True:
        parts.append("lead_exposed=true; visible dull gray lead")
    if contract.swallow_alive is False and not contract.spiritual_scene:
        parts.append("swallow_alive=false; no living/flying swallow in this earthly scene")
    elif contract.swallow_alive is True:
        parts.append("swallow_alive=true; swallow is living non-metallic bird")
    # Only emit the Happy-Prince "statue, not a living human" clause when the state
    # EXPLICITLY says so (is True). Previously this used `is not False`, so it also
    # fired for None — i.e. every non-Happy-Prince story (a rabbit, an ant, …) got
    # "prince is not a living human" injected, which contradicts the scene and can
    # trip the image safety filter. None (unset) now means "not applicable".
    if contract.prince_is_statue is True:
        parts.append("prince_is_statue=true; prince is not a living human")
    # No concrete state fields set (e.g. a non-Happy-Prince / user's own story where
    # the whole contract is unset) → emit nothing instead of a bare empty header that
    # would just bloat every prompt.
    if len(parts) == 1:
        return ""
    return " ".join(parts) + "."


def resolve_prompt_conflicts(prompt: str, contract: SceneContractState | None) -> str:
    if contract is None:
        return prompt
    sentences: list[str] = []
    for sentence in _split_sentences(prompt):
        if contract.ruby_attached is False and _drop_if_positive(sentence, [
            r"ruby\s+(?:attached|on|in|at)",
            r"(?:has|with|wearing|bearing|holds?)\s+(?:a\s+)?(?:red\s+)?ruby",
            r"ruby[^.?!]*(?:sword|hilt|chest|body|crown|prince|statue)",
            r"(?:sword|hilt|chest|body|crown)[^.?!]*(?:ruby|red jewel)",
        ]):
            continue
        sapphire_remaining_patterns = [
            r"(?:only\s+the\s+)?(?:left|right)\s+sapphire\s+eye\s+(?:still\s+)?remains?",
            r"one\s+sapphire\s+eye\s+(?:still\s+)?remains?",
            r"sapphire\s+eye\s+still\s+remains?",
            r"remaining\s+sapphire\s+eye",
        ]
        if (contract.left_sapphire_attached is False or contract.right_sapphire_attached is False) and (
            _drop_if_positive(sentence, [
                r"sapphire\s+eyes?\s+(?:intact|present|gleaming|bright|blue)",
                r"(?:intact|gleaming|bright|blue)\s+sapphire\s+eyes?",
                r"both\s+sapphire\s+eyes?",
                r"blue\s+jewel\s+eyes?",
            ])
            or _has_sapphire_remaining_conflict(sentence, sapphire_remaining_patterns)
        ):
            continue
        if contract.left_sapphire_attached is False and (
            _drop_if_positive(sentence, [r"left[^.?!]*(?:sapphire|blue jewel)[^.?!]*(?:eye|socket)"])
            or _has_sapphire_remaining_conflict(sentence, [r"(?:only\s+the\s+)?left\s+sapphire\s+eye\s+(?:still\s+)?remains?"])
        ):
            continue
        if contract.right_sapphire_attached is False and (
            _drop_if_positive(sentence, [r"right[^.?!]*(?:sapphire|blue jewel)[^.?!]*(?:eye|socket)"])
            or _has_sapphire_remaining_conflict(sentence, [r"(?:only\s+the\s+)?right\s+sapphire\s+eye\s+(?:still\s+)?remains?"])
        ):
            continue
        if contract.gold_leaf_percent is not None and contract.gold_leaf_percent < 100 and _drop_if_positive(sentence, [
            r"fully\s+golden",
            r"entirely\s+gold",
            r"complete(?:ly)?\s+gold",
            r"intact\s+gold",
            r"perfect\s+gold",
            r"splendid\s+gold",
            r"polished\s+gold(?:en)?\s+statue",
        ]):
            continue
        if contract.lead_exposed is True and _drop_if_positive(sentence, [r"restored[^.?!]*(?:gold|splendor)", r"polished\s+full\s+gold", r"fully\s+restored"]):
            continue
        if contract.swallow_alive is False and not contract.spiritual_scene and _drop_if_positive(sentence, [
            r"living\s+swallow",
            r"swallow\s+(?:flies|flying|alive|soars)",
            r"flying\s+swallow",
        ]):
            continue
        if contract.swallow_alive is not False and _drop_if_positive(sentence, [
            r"(?:metallic|golden|bronze|stone)\s+(?:swallow|bird)",
            r"(?:swallow|bird)[^.?!]*(?:metallic|golden statue|bronze|stone|statue bird)",
        ]):
            continue
        if contract.prince_is_statue is not False and _drop_if_positive(sentence, [r"living\s+prince", r"real-life\s+human\s+prince", r"prince\s+as\s+a\s+living\s+human"]):
            continue
        sentences.append(sentence.strip().strip("."))
    normalized = ". ".join(sentences).strip()
    if normalized and not normalized.endswith("."):
        normalized += "."
    return f"{normalized} {_normalized_contract_block(contract)}".strip()
