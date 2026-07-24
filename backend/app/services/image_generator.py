"""
Image Generator — Uses OpenAI GPT Image model to generate
scene images in 9:16 portrait format.
"""
from __future__ import annotations
import asyncio
import base64
import json
import logging
import re
from pathlib import Path
from typing import Optional
from openai import AsyncOpenAI
from app.config import settings
from app.models import ScriptScene
from app.services.story_engine.profiles import get_profile
from app.services.prompt_translation import (
    PromptSource,
    build_happy_prince_canonical_context,
    merge_prompt_sources,
    resolve_prompt_conflicts,
    scene_contract_from_state,
)

logger = logging.getLogger(__name__)

client = AsyncOpenAI(api_key=settings.openai_api_key)


def _extract_scene_meta_tags(image_prompt: str) -> tuple[str, str | None, str | None]:
    """
    Extract and strip [CHARACTERS_IN_SCENE: ...] and [VISUAL_STATE: ...] meta-tags
    from an image_prompt.

    Returns:
        (cleaned_prompt, characters_in_scene, visual_state)
        - cleaned_prompt: image_prompt with meta-tags removed
        - characters_in_scene: extracted character info or None
        - visual_state: extracted visual state info or None
    """
    import re

    # The inner capture allows nested single-level [...] groups (e.g. life-stage
    # labels like [AS_ADULT] embedded inside the tag). A naive '.+?\]' would stop at
    # the first inner ']' and truncate the character list.
    characters_match = re.search(
        r'\[CHARACTERS_IN_SCENE:\s*((?:[^\[\]]|\[[^\[\]]*\])*)\]',
        image_prompt,
        re.IGNORECASE
    )
    visual_state_match = re.search(
        r'\[VISUAL_STATE:\s*((?:[^\[\]]|\[[^\[\]]*\])*)\]',
        image_prompt,
        re.IGNORECASE
    )

    characters_in_scene = characters_match.group(1).strip() if characters_match else None
    visual_state = visual_state_match.group(1).strip() if visual_state_match else None

    # Remove meta-tags from the prompt (they are for internal use, not for DALL-E)
    cleaned = re.sub(r'\[CHARACTERS_IN_SCENE:\s*(?:[^\[\]]|\[[^\[\]]*\])*\]', '', image_prompt, flags=re.IGNORECASE)
    cleaned = re.sub(r'\[VISUAL_STATE:\s*(?:[^\[\]]|\[[^\[\]]*\])*\]', '', cleaned, flags=re.IGNORECASE)
    cleaned = cleaned.strip().rstrip(',').strip()

    return cleaned, characters_in_scene, visual_state


def _is_happy_prince_context(*parts: str | None) -> bool:
    joined_raw = " ".join(part or "" for part in parts).lower()
    joined = joined_raw.replace(" ", "")
    explicit = any(marker in joined for marker in ("행복한왕자", "happyprince"))
    inferred = (
        ("swallow" in joined_raw or "제비" in joined_raw)
        and any(marker in joined_raw for marker in ("as_statue", "gold", "golden", "sapphire", "ruby", "statue", "동상"))
    )
    return explicit or inferred


def _mentions_swallow(*parts: str | None) -> bool:
    joined = " ".join(part or "" for part in parts).lower()
    return any(marker in joined for marker in ("제비", "swallow", "small bird", " bird", "새"))


# Words that mean "many people / vessels in one frame" — a crowd/army/fleet scene.
# Korean and English both, since prompts mix languages.
_CROWD_MARKERS = (
    "soldiers", "troops", "army", "armies", "warriors", "fleet", "ships", "vessels",
    "warships", "panokseon", "panokseons", "crowd", "villagers", "peasants", "militia",
    "cavalry", "infantry", "battalion", "sailors", "rowers", "oarsmen", "battle",
    "병사", "병사들", "군사", "군대", "수군", "함대", "전선", "함선", "판옥선", "안택선",
    "군중", "무리", "다수", "여러 명", "여러명", "떼", "왜군", "적군", "적선", "기병", "보병",
)

# Camera phrasings that force a tight single-subject frame — fatal for a crowd/fleet
# scene (you get one soldier, one ship). We rewrite these to a wide establishing shot.
_CLOSEUP_MARKERS = (
    "close-up", "close up", "closeup", "extreme close", "macro shot",
    "tight shot", "클로즈업", "얼굴 클로즈업", "근접",
)


def _mentions_crowd(*parts: str | None) -> bool:
    joined = " ".join(part or "" for part in parts).lower()
    return any(marker in joined for marker in _CROWD_MARKERS)


def _prompt_has_closeup(*parts: str | None) -> bool:
    joined = " ".join(part or "" for part in parts).lower()
    return any(marker in joined for marker in _CLOSEUP_MARKERS)


def apply_happy_prince_character_constraints(
    prompt: str,
    scene: ScriptScene | None = None,
    character_sheet: str | None = None,
) -> str:
    """Reinforce canonical Happy Prince identities, especially living swallow vs statue prince."""
    scene_text = ""
    if scene is not None:
        scene_text = " ".join([
            getattr(scene, "narration", "") or "",
            getattr(scene, "image_prompt", "") or "",
        ])
    if not _is_happy_prince_context(prompt, scene_text, character_sheet):
        return prompt

    prompt_lower = prompt.lower()
    ruby_removed = any(marker in prompt_lower for marker in ("ruby=false", "no ruby", "ruby is not attached", "ruby detached", "detached red ruby"))
    sapphire_removed = any(marker in prompt_lower for marker in ("sapphire=false", "sapphires detached", "both sapphires detached", "left_sapphire=false", "right_sapphire=false"))
    gold_removed = any(marker in prompt_lower for marker in ("gold_leaf=0", "gold leaf 0", "gold leaf removed", "fully intact gold-covered prince statue"))
    canonical = "Canonical Happy Prince identity: the Happy Prince is a gilded gold-leaf statue."
    if ruby_removed:
        canonical += " In this scene the ruby is NOT attached to the prince; ignore any earlier draft or character-sheet wording that says the prince has a ruby on his body, sword, chest, or hilt. Any red ruby must be detached and carried by the swallow or recipient."
    else:
        canonical += " In intact early scenes he has a ruby and sapphire eyes/details."
    if sapphire_removed:
        canonical += " Removed sapphire eyes must remain empty; ignore any earlier draft or character-sheet wording that says all sapphire eyes are intact."
    if gold_removed:
        canonical += " Removed gold leaf must not be restored; show dull lead/stripped surfaces as required by the scene contract."
    constraints = [canonical]
    if _mentions_swallow(prompt, scene_text, character_sheet):
        constraints.append(
            "Canonical Swallow identity: the swallow is a living small bird with blue feathers and a white chest. "
            "The swallow must NEVER be a statue, golden statue, metallic bird, bronze bird, or stone bird. "
            "Clear distinction: only the prince is the statue; the swallow is alive, soft-feathered, non-metallic, and bird-sized."
        )
    return f"{prompt}. {' '.join(constraints)}"


def _write_final_image_prompt_trace(output_path: Path, prompt: str) -> None:
    trace_path = output_path.with_name(f"{output_path.stem}_final_prompt.txt")
    trace_path.write_text(prompt, encoding="utf-8")


def _vision_issue(rule_id: str, reason: str, evidence: str = "") -> dict:
    return {"rule_id": rule_id, "reason": reason, "evidence": evidence}


def evaluate_happy_prince_vision_observation(scene_state: dict, observed_state: dict) -> list[dict]:
    """Apply deterministic Happy Prince vision QA rules to a model observation."""
    issues: list[dict] = []
    ruby_attached = observed_state.get("ruby_attached_to_prince", observed_state.get("ruby_visible"))
    left_sapphire_attached = observed_state.get("left_sapphire_attached_to_prince", observed_state.get("left_sapphire_visible"))
    right_sapphire_attached = observed_state.get("right_sapphire_attached_to_prince", observed_state.get("right_sapphire_visible"))
    if scene_state.get("ruby") is False and ruby_attached is True:
        issues.append(_vision_issue("ruby_absent", "ruby=false but ruby is attached to the prince statue"))
    if scene_state.get("left_sapphire") is False and left_sapphire_attached is True:
        issues.append(_vision_issue("left_sapphire_absent", "left_sapphire=false but left eye jewel is attached to the prince statue"))
    if scene_state.get("right_sapphire") is False and right_sapphire_attached is True:
        issues.append(_vision_issue("right_sapphire_absent", "right_sapphire=false but right eye jewel is attached to the prince statue"))
    ledger_gold = int(scene_state.get("gold_leaf", 100))
    vision_gold = observed_state.get("gold_leaf_on_prince_percent", observed_state.get("gold_leaf_visible_percent"))
    if isinstance(vision_gold, (int, float)) and float(vision_gold) - ledger_gold > 20:
        issues.append(_vision_issue(
            "gold_leaf_percent_mismatch",
            f"gold_leaf ledger={ledger_gold} but vision estimated {vision_gold}% gold leaf on prince statue",
        ))
    if ledger_gold <= 10 and observed_state.get("fully_golden_statue") is True:
        issues.append(_vision_issue("gold_leaf_low_not_full_gold", "gold_leaf<=10 but statue appears fully golden"))
    if scene_state.get("lead_exposed") is True and observed_state.get("lead_exposed_visible") is False:
        issues.append(_vision_issue("lead_exposed_missing", "lead_exposed=true but dull lead statue look is not visible"))
    beauty_level = scene_state.get("prince_beauty_level")
    visible_beauty = observed_state.get("beauty_level_visible_score")
    if isinstance(beauty_level, (int, float)) and isinstance(visible_beauty, (int, float)):
        vision_beauty_delta = float(visible_beauty) - float(beauty_level)
        lead_visible = observed_state.get("lead_exposed_visible") is True
        fully_golden = observed_state.get("fully_golden_statue") is True
        # Pixar/storybook renders can remain aesthetically warm even after the
        # statue is narratively stripped. Treat beauty as a hard drift only when
        # the image appears restored/splendid, not merely stylized.
        if vision_beauty_delta > 25 and (fully_golden or float(visible_beauty) >= 75 or not lead_visible):
            issues.append(_vision_issue(
                "beauty_level_mismatch",
                f"prince_beauty_level ledger={beauty_level} but vision estimated {visible_beauty}",
            ))
    if isinstance(beauty_level, (int, float)) and float(beauty_level) <= 30 and isinstance(visible_beauty, (int, float)) and float(visible_beauty) >= 85:
        issues.append(_vision_issue("beauty_level_low_appears_splendid", "beauty_level<=30 but statue still appears too splendid/beautiful"))
    event_types = {event.get("type") for event in scene_state.get("events", []) if isinstance(event, dict)}
    if "remove_ruby" in event_types and observed_state.get("ruby_transfer_visible") is not True:
        issues.append(_vision_issue("ruby_transfer_missing", "remove_ruby scene must show the ruby transfer: visible red ruby gemstone carried by the swallow or clearly detached in transfer"))
    sapphire_removal_event = bool({"remove_left_sapphire", "remove_right_sapphire", "remove_sapphire_sequence"} & event_types)
    if sapphire_removal_event and observed_state.get("sapphire_transfer_visible") is not True:
        issues.append(_vision_issue("sapphire_transfer_missing", "sapphire removal scene must show transfer: visible blue sapphire gemstone carried by the swallow or clearly detached in transfer"))
    if observed_state.get("swallow_pecking_prince_face") is True:
        issues.append(_vision_issue("swallow_pecking_prince_face", "Asset transfer scene must not look like the swallow is pecking the prince face"))
    relationship = scene_state.get("relationship_state", {}).get("prince_swallow", {}) if isinstance(scene_state.get("relationship_state"), dict) else {}
    loyalty_level = int(relationship.get("loyalty_level", 0) or 0)
    trust_level = int(relationship.get("trust_level", 0) or 0)
    bond = relationship.get("bond")
    committed = relationship.get("swallow_committed_to_prince") is True
    positions = observed_state.get("character_positions_observed")
    has_positions = isinstance(positions, dict) and bool(positions)
    positions = positions if isinstance(positions, dict) else {}
    prince_pos = str(positions.get("prince", "") or "").lower()
    swallow_pos = str(positions.get("swallow", "") or "").lower()
    prince_visible = not has_positions or prince_pos not in {"", "none", "null", "not_visible", "not visible", "absent", "offscreen", "off-screen", "off_screen"}
    swallow_visible = not has_positions or swallow_pos not in {"", "none", "null", "not_visible", "not visible", "absent", "offscreen", "off-screen", "off_screen"}
    both_visible = prince_visible and swallow_visible
    if both_visible and (committed or loyalty_level >= 90) and observed_state.get("prince_swallow_close_together") is False:
        issues.append(_vision_issue("relationship_committed_not_close", "swallow_committed_to_prince/high loyalty requires the swallow to appear close or attentive to the prince"))
    if swallow_visible and (committed or loyalty_level >= 90) and observed_state.get("swallow_appears_loyal") is False:
        issues.append(_vision_issue("relationship_loyalty_not_visible", "high loyalty relationship requires visible loyal swallow body language"))
    if both_visible and (bond in ("devoted_friend", "sacrificial_love") or trust_level >= 90) and observed_state.get("emotional_bond_visible") is False:
        issues.append(_vision_issue("relationship_bond_not_visible", "deep prince-swallow bond must be emotionally visible in the image"))
    if both_visible and (bond in ("helper", "devoted_friend", "sacrificial_love") or trust_level >= 50) and observed_state.get("characters_appear_unrelated") is True:
        issues.append(_vision_issue("relationship_appears_unrelated", "relationship_state shows a meaningful bond but characters appear unrelated/like strangers"))
    return issues


def _json_from_vision_text(text: str) -> dict:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text or "", re.DOTALL)
        if match:
            return json.loads(match.group(0))
        raise


def _structure_assets_from_scene_state(scene_state: dict) -> dict[str, dict]:
    """Return the story's tracked assets for this scene from the ledger row."""
    asset_state = scene_state.get("asset_state")
    return asset_state if isinstance(asset_state, dict) else {}


def build_generic_vision_qa_prompt(scene_state: dict, final_prompt: str | None, example_render: str) -> str:
    """Build a story-agnostic vision QA prompt driven by the scene's tracked assets.

    Unlike the Happy Prince prompt, this asks the model only to observe each tracked
    object generically (visible / holder / present), so continuity can be checked for
    any story without per-story fields.
    """
    assets = _structure_assets_from_scene_state(scene_state)
    asset_lines = []
    for asset_id, values in assets.items():
        label = values.get("display_name") or asset_id.replace("_", " ")
        holder = values.get("current_holder")
        present = values.get("present", True)
        expectation = (
            f"expected GONE/destroyed (not on screen)" if present is False
            else f"expected present, held by '{holder}'" if holder and holder not in ("scene", None)
            else "expected present in the scene"
        )
        asset_lines.append(f"    - {asset_id} (\"{label}\"): {expectation}")
    asset_block = "\n".join(asset_lines) if asset_lines else "    (no tracked objects this scene)"

    return (
        "You are a strict visual QA inspector for a generated short-form story image. "
        "You MUST inspect the actual image pixels, not the prompt. "
        "Do not invent or infer objects that are not visible; use the prompt only as comparison context. "
        "Report what you actually see for each tracked object below.\n"
        "Tracked objects and their expected continuity state this scene:\n"
        f"{asset_block}\n\n"
        "Return ONLY this JSON object shape, no markdown, no extra keys:\n"
        "{\n"
        '  "important_objects": {"<object_id>": {"visible": true, "count": 1, "holder": "<who holds/wears it or none>", "location": "<where in frame>"}},\n'
        '  "primary_subject_clear": true,\n'
        '  "composition_quality_score": 80,\n'
        '  "focus_confusion": false,\n'
        '  "time_of_day_observed": "<time_or_none>",\n'
        '  "weather_observed": "<weather_or_none>",\n'
        '  "location_observed": "<location_or_background>",\n'
        '  "camera_direction_observed": "<shot_scale_e.g._close_up_medium_wide>",\n'
        f'  "render_style_observed": "{example_render}",\n'
        '  "color_grading_observed": "<dominant_colors_or_grading>",\n'
        '  "lighting_style_observed": "<lighting_e.g._sunset_daylight_moonlit>",\n'
        '  "confidence": 0.9,\n'
        '  "reason": "<brief_visual_evidence>"\n'
        "}\n"
        "important_objects MUST include one entry for every tracked object id listed above, "
        "with visible/count/holder/location based only on the pixels you see. "
        "If an object is not visible, set visible=false. "
        f"CURRENT SCENE STATE: {json.dumps(scene_state, ensure_ascii=False)}\n"
        f"Final prompt excerpt: {(final_prompt or '')[:1500]}"
    )


def evaluate_generic_vision_observation(scene_state: dict, observed_state: dict) -> list[dict]:
    """Deterministic, story-agnostic vision QA: verify tracked object continuity.

    Flags the two continuity failures that matter for any story:
      1. an object the ledger says is GONE/destroyed still visibly present, and
      2. an object the ledger says was transferred away from its origin still shown
         with its original holder.
    """
    issues: list[dict] = []
    assets = _structure_assets_from_scene_state(scene_state)
    observed_objects = observed_state.get("important_objects")
    observed_objects = observed_objects if isinstance(observed_objects, dict) else {}

    for asset_id, values in assets.items():
        label = values.get("display_name") or asset_id.replace("_", " ")
        obs = observed_objects.get(asset_id)
        obs = obs if isinstance(obs, dict) else {}
        obs_visible = obs.get("visible")
        obs_holder = str(obs.get("holder") or "").strip().lower()

        # Rule 1: destroyed/gone asset must not be visibly present.
        if values.get("present") is False and obs_visible is True:
            issues.append(_vision_issue(
                "asset_gone_but_visible",
                f"{label} is gone/destroyed in the story state but is visibly present in the image",
            ))
            continue

        # Rule 2: an asset transferred away from its origin should not still read as
        # held by its original owner. Only check when the ledger recorded a move.
        origin = str(values.get("origin_holder") or "").strip().lower()
        holder = str(values.get("current_holder") or "").strip().lower()
        moved_from_origin = bool(origin) and bool(holder) and holder != origin and holder not in ("scene",)
        if moved_from_origin and obs_holder and obs_holder == origin:
            issues.append(_vision_issue(
                "asset_still_with_original_holder",
                f"{label} was transferred to '{holder}' but the image still shows it held by '{origin}'",
            ))
    return issues


async def _run_generic_vision_qa(
    scene: ScriptScene,
    image_path: Path,
    image_b64: str,
    scene_state: dict,
    qa_prompt: str,
) -> dict:
    """Run vision QA for a structure-driven (generic) story image."""
    last_error: Exception | None = None
    data: dict | None = None
    for attempt in range(1, 4):
        try:
            model = settings.thinking_model
            logger.info("LLM route=thinking model=%s function=generic_vision_qa scene=%s attempt=%s", model, scene.scene_number, attempt)
            response = await client.chat.completions.create(
                model=model,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": qa_prompt},
                            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_b64}"}},
                        ],
                    }
                ],
                temperature=0.0,
                response_format={"type": "json_object"},
            )
            content = response.choices[0].message.content or "{}"
            candidate = _json_from_vision_text(content)
            observed = candidate.get("observed_state") if isinstance(candidate.get("observed_state"), dict) else candidate
            if not isinstance(observed.get("important_objects"), dict):
                last_error = ValueError("Vision QA response missing important_objects")
                continue
            data = candidate
            break
        except Exception as exc:
            last_error = exc
            continue
    if data is None:
        return {
            "status": "FAIL",
            "scene_number": scene.scene_number,
            "observed_state": {},
            "issues": [_vision_issue("vision_qa_error", f"Generic vision QA failed closed after retries: {last_error}")],
            "input_type": "actual_png_image",
            "image_path": str(image_path),
            "vision_input_mode": "data_image_url_base64",
        }
    observed = data.get("observed_state") if isinstance(data.get("observed_state"), dict) else data
    observed.setdefault("important_objects", {})
    issues = evaluate_generic_vision_observation(scene_state, observed)
    return {
        "status": "FAIL" if issues else "PASS",
        "scene_number": scene.scene_number,
        "observed_state": observed,
        "issues": issues,
        "llm_route": "thinking",
        "model_used": settings.thinking_model,
        "input_type": "actual_png_image",
        "image_path": str(image_path),
        "image_bytes": image_path.stat().st_size,
        "vision_input_mode": "data_image_url_base64",
        "prompt_used_only_as_context": True,
    }


async def qa_scene_image_with_vision(
    scene: ScriptScene,
    image_path: Path,
    scene_state: dict,
    final_prompt: str | None = None,
    visual_style: str | None = None,
    ruleset: str | None = None,
) -> dict:
    """Use a vision-capable model to verify a generated image against the scene state ledger."""
    is_happy_prince = ruleset == "happy_prince" or (scene_state and "ruby" in scene_state)
    generic_assets = _structure_assets_from_scene_state(scene_state) if scene_state else {}
    # Happy Prince needs its ruby/sapphire fields; generic stories need tracked assets.
    # Skip only when neither observation target exists.
    if not scene_state or (not is_happy_prince and not generic_assets):
        return {
            "status": "PASS",
            "scene_number": scene.scene_number,
            "observed_state": {},
            "issues": [],
            "skipped": True,
            "reason": "No trackable scene state provided",
        }

    example_render = "storybook painterly"
    example_brush = "soft painterly"
    example_texture = "painted canvas"

    style_normalized = None
    if visual_style:
        style_lower = visual_style.lower()
        if any(marker in style_lower for marker in ("3d", "pixar", "cgi", "render", "dreamworks", "disney", "arcane")):
            style_normalized = "three_d"
        elif any(marker in style_lower for marker in ("anime", "shinkai", "ghibli", "애니", "manga")):
            style_normalized = "anime"
        elif any(marker in style_lower for marker in ("photo", "photoreal", "realistic", "실사", "cinematic")):
            style_normalized = "photoreal"
        elif any(marker in style_lower for marker in ("watercolor", "수채화")):
            style_normalized = "watercolor"

    if style_normalized == "three_d":
        example_render = "3D digital cartoon animation"
        example_brush = "none"
        example_texture = "smooth digital render"
    elif style_normalized == "anime":
        example_render = "cel-shaded anime"
        example_brush = "clean linework"
        example_texture = "digital art"
    elif style_normalized == "photoreal":
        example_render = "cinematic photograph"
        example_brush = "none"
        example_texture = "photorealistic"
    elif style_normalized == "watercolor":
        example_render = "watercolor illustration"
        example_brush = "watercolor wash"
        example_texture = "textured paper"

    image_b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")

    if not is_happy_prince:
        # Story-agnostic vision QA driven by the structure's tracked assets.
        generic_prompt = build_generic_vision_qa_prompt(scene_state, final_prompt, example_render)
        return await _run_generic_vision_qa(scene, image_path, image_b64, scene_state, generic_prompt)

    qa_prompt = (
        "You are a strict visual QA inspector for a generated image from The Happy Prince. "
        "You MUST inspect the actual image pixels, not the prompt. "
        "Compare the visible image against the machine-readable CURRENT SCENE STATE. "
        "This is not a story-writing task: do not invent or rewrite story content, do not infer objects or events that are not visible, and use the prompt only as comparison context. "
        "Return ONLY this JSON object shape, with no markdown and no extra wrapper keys:\n"
        "{\n"
        "  \"ruby_visible\": true,\n"
        "  \"ruby_attached_to_prince\": true,\n"
        "  \"left_sapphire_visible\": true,\n"
        "  \"left_sapphire_attached_to_prince\": true,\n"
        "  \"right_sapphire_visible\": true,\n"
        "  \"right_sapphire_attached_to_prince\": true,\n"
        "  \"fully_golden_statue\": false,\n"
        "  \"lead_exposed_visible\": true,\n"
        "  \"gold_leaf_visible_percent\": 80,\n"
        "  \"gold_leaf_on_prince_percent\": 80,\n"
        "  \"ruby_transfer_visible\": false,\n"
        "  \"sapphire_transfer_visible\": false,\n"
        "  \"swallow_pecking_prince_face\": false,\n"
        "  \"beauty_level_visible_score\": 70,\n"
        "  \"prince_swallow_close_together\": true,\n"
        "  \"swallow_appears_loyal\": true,\n"
        "  \"emotional_bond_visible\": true,\n"
        "  \"characters_appear_unrelated\": false,\n"
        "  \"important_objects\": {\"ruby\": {\"visible\": true, \"count\": 1, \"holder\": \"swallow\", \"location\": \"beak\", \"attached_to\": null}},\n"
        "  \"time_of_day_observed\": \"<observed_time_of_day_or_none>\",\n"
        "  \"weather_observed\": \"<observed_weather_or_none>\",\n"
        "  \"location_observed\": \"<observed_location_or_background_setting>\",\n"
        "  \"camera_direction_observed\": \"<observed_camera_direction_or_shot_scale_e.g._close_up_medium_wide>\",\n"
        "  \"character_positions_observed\": {\"prince\": \"<observed_position_or_not_visible>\", \"swallow\": \"<observed_position_or_not_visible>\"},\n"
        "  \"transfer_action_clear\": true,\n"
        "  \"primary_subject_clear\": true,\n"
        "  \"important_object_visibility\": {\"ruby\": true},\n"
        "  \"composition_quality_score\": 82,\n"
        "  \"focus_confusion\": false,\n"
        f"  \"render_style_observed\": \"{example_render}\",\n"
        "  \"color_grading_observed\": \"<observed_color_grading_or_dominant_colors>\",\n"
        f"  \"brush_style_observed\": \"{example_brush}\",\n"
        "  \"lighting_style_observed\": \"<observed_lighting_style_e.g._sunset_daylight_moonlit>\",\n"
        f"  \"texture_style_observed\": \"{example_texture}\",\n"
        "  \"confidence\": 0.92,\n"
        "  \"reason\": \"<brief_visual_evidence_and_reasoning_for_the_above_fields>\"\n"
        "}\n"
        "Definitions: ruby_visible means a red ruby jewel is visible anywhere in the image; ruby_attached_to_prince means the red ruby is physically attached/restored to the prince statue. "
        "left_sapphire_visible/right_sapphire_visible mean blue sapphire jewels are visible anywhere; left_sapphire_attached_to_prince/right_sapphire_attached_to_prince mean the blue jewels are attached/restored to the statue's left/right eye from the statue's own perspective. If the side is ambiguous, use your best visual judgment and explain in reason. "
        "Rubies or sapphires carried by the swallow or held by poor people are allowed and must NOT count as attached_to_prince. "
        "fully_golden_statue means the prince statue still appears essentially complete/fully gold rather than stripped. "
        "lead_exposed_visible means dull gray lead/metal areas are visibly exposed on the prince statue. "
        "gold_leaf_visible_percent means an image-wide estimate of visible gold leaf; gold_leaf_on_prince_percent must estimate what percent of the prince statue surface still visibly has gold leaf. Gold pieces elsewhere do not count as on_prince. "
        "ruby_transfer_visible is true only when this scene visibly shows the removed ruby as a detached red gemstone being transferred, preferably in the swallow's beak. "
        "sapphire_transfer_visible is true only when this scene visibly shows a removed blue sapphire gemstone being transferred, preferably in the swallow's beak. "
        "swallow_pecking_prince_face is true if the swallow appears to peck/attack the prince face rather than carry a detached gemstone. "
        "prince_swallow_close_together is true when the swallow is visibly close to or attentively oriented toward the prince statue. "
        "swallow_appears_loyal is true when the swallow's pose/body language reads as loyal, caring, or devoted rather than indifferent. "
        "emotional_bond_visible is true when the composition shows a clear emotional connection between the prince and swallow. "
        "characters_appear_unrelated is true if they appear like disconnected strangers or unrelated background elements. "
        "beauty_level_visible_score must be an integer 0-100 estimating how splendid/beautiful the statue looks visually, where 100 is pristine and 0 is ruined/shabby lead. "
        "important_objects must include every object listed in CURRENT SCENE STATE object_lifetime_state/objects, with visible/count/holder/location/attached_to based only on pixels. "
        "Transition fields describe the visible time, weather, location, camera direction, and positions. "
        "Composition fields judge whether required transfer actions, primary subjects, important objects, and focus are clear. composition_quality_score is 0-100. "
        "Style fields describe render style, color grading, brush, lighting, and texture for cross-scene drift detection. "
        "If uncertain, choose the safer QA value and explain uncertainty in reason. "
        f"CURRENT SCENE STATE: {json.dumps(scene_state, ensure_ascii=False)}\n"
        f"Final prompt excerpt: {(final_prompt or '')[:1500]}"
    )

    required_observed_keys = {
        "ruby_visible", "ruby_attached_to_prince", "left_sapphire_visible", "left_sapphire_attached_to_prince",
        "right_sapphire_visible", "right_sapphire_attached_to_prince",
        "fully_golden_statue", "lead_exposed_visible", "gold_leaf_visible_percent", "gold_leaf_on_prince_percent",
        "ruby_transfer_visible", "sapphire_transfer_visible", "swallow_pecking_prince_face", "beauty_level_visible_score",
        "prince_swallow_close_together", "swallow_appears_loyal", "emotional_bond_visible", "characters_appear_unrelated",
    }
    last_error: Exception | None = None
    data: dict | None = None
    for attempt in range(1, 4):
        try:
            model = settings.thinking_model
            logger.info("LLM route=thinking model=%s function=qa_scene_image_with_vision scene=%s attempt=%s", model, scene.scene_number, attempt)
            response = await client.chat.completions.create(
                model=model,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": qa_prompt},
                            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_b64}"}},
                        ],
                    }
                ],
                temperature=0.0,
                response_format={"type": "json_object"},
            )
            content = response.choices[0].message.content or "{}"
            candidate = _json_from_vision_text(content)
            observed_candidate = candidate.get("observed_state") if isinstance(candidate.get("observed_state"), dict) else candidate
            missing = sorted(required_observed_keys - set(observed_candidate.keys()))
            if missing:
                last_error = ValueError(f"Vision QA response missing observed_state keys: {', '.join(missing)}")
                continue
            data = candidate
            break
        except Exception as exc:
            last_error = exc
            continue
    if data is None:
        return {
            "status": "FAIL",
            "scene_number": scene.scene_number,
            "observed_state": {},
            "issues": [_vision_issue("vision_qa_error", f"Vision QA failed closed after retries: {last_error}")],
            "input_type": "actual_png_image",
            "image_path": str(image_path),
            "image_bytes": image_path.stat().st_size,
            "vision_input_mode": "data_image_url_base64",
            "prompt_used_only_as_context": True,
        }

    observed = data.get("observed_state") if isinstance(data.get("observed_state"), dict) else data
    observed.setdefault("important_objects", {})
    observed.setdefault("time_of_day_observed", None)
    observed.setdefault("weather_observed", None)
    observed.setdefault("location_observed", None)
    observed.setdefault("camera_direction_observed", None)
    observed.setdefault("character_positions_observed", {})
    observed.setdefault("transfer_action_clear", None)
    observed.setdefault("primary_subject_clear", None)
    observed.setdefault("important_object_visibility", {})
    observed.setdefault("composition_quality_score", None)
    observed.setdefault("focus_confusion", None)
    observed.setdefault("render_style_observed", None)
    observed.setdefault("color_grading_observed", None)
    observed.setdefault("brush_style_observed", None)
    observed.setdefault("lighting_style_observed", None)
    observed.setdefault("texture_style_observed", None)
    observed.setdefault("primary_subject_observed", None)
    observed.setdefault("shot_scale_observed", None)
    observed.setdefault("background_type_observed", None)
    observed.setdefault("composition_type_observed", None)
    observed.setdefault("dominant_character_observed", None)
    observed.setdefault("dominant_color_observed", None)
    raw_issues = data.get("issues") or []
    if data.get("status") == "FAIL" and data.get("reason") and not raw_issues:
        raw_issues = [_vision_issue("vision_model_issue", str(data.get("reason")))]
    issues = [
        issue if isinstance(issue, dict) else _vision_issue("vision_model_issue", str(issue))
        for issue in raw_issues
    ]
    issues.extend(evaluate_happy_prince_vision_observation(scene_state, observed))
    status = "FAIL" if issues else "PASS"
    return {
        "status": status,
        "scene_number": scene.scene_number,
        "observed_state": observed,
        "issues": issues,
        "raw_status": data.get("status"),
        "llm_route": "thinking",
        "model_used": settings.thinking_model,
        "input_type": "actual_png_image",
        "image_path": str(image_path),
        "image_bytes": image_path.stat().st_size,
        "vision_input_mode": "data_image_url_base64",
        "prompt_used_only_as_context": True,
    }


async def build_image_vision_qa_report(
    scenes: list[ScriptScene],
    image_paths: list[Path],
    scene_state_ledger: list[dict],
    ruleset: str | None = None,
    visual_style: str | None = None,
) -> dict:
    """Run vision QA for generated scene images using ledger rows."""
    # Zero-cost test mode: the images are local placeholders with no real scene
    # content, so pixel-level vision QA is meaningless AND would call the paid vision
    # model. Skip it (PASS) so the pipeline proceeds to video assembly.
    if settings.use_mock_apis:
        logger.info("[MOCK] skipping image vision QA (placeholder images) — %d scenes", len(scenes))
        return {
            "ruleset": get_profile(ruleset).ruleset,
            "status": "PASS",
            "results": [
                {"status": "PASS", "scene_number": s.scene_number, "observed_state": {},
                 "issues": [], "skipped": True, "reason": "USE_MOCK_APIS: placeholder image"}
                for s in scenes
            ],
            "issues": [],
            "total_scenes": len(scenes),
            "mocked": True,
        }

    state_by_scene = {
        int(row["scene_number"]): {**row.get("state", {}), "events": row.get("events", [])}
        for row in scene_state_ledger
    }
    path_by_scene = {int(path.stem.split("_")[-1]): path for path in image_paths if path.stem.startswith("scene_")}
    results: list[dict] = []
    for scene in scenes:
        image_path = path_by_scene.get(scene.scene_number)
        if not image_path:
            results.append({
                "status": "FAIL",
                "scene_number": scene.scene_number,
                "observed_state": {},
                "issues": [_vision_issue("missing_scene_image", "Scene image missing for vision QA")],
            })
            continue
        final_prompt_path = image_path.with_name(f"{image_path.stem}_final_prompt.txt")
        final_prompt = final_prompt_path.read_text(encoding="utf-8") if final_prompt_path.exists() else None
        results.append(await qa_scene_image_with_vision(scene, image_path, state_by_scene.get(scene.scene_number, {}), final_prompt, visual_style=visual_style, ruleset=ruleset))
    issues = [issue for result in results for issue in result.get("issues", [])]
    profile = get_profile(ruleset)
    return {
        "ruleset": profile.ruleset,
        "profile_vision_fields": list(profile.vision_observation_fields),
        "status": "FAIL" if issues else "PASS",
        "results": results,
        "issues": issues,
        "total_scenes": len(scenes),
        "uses_actual_generated_png": True,
        "checks_prompt_only": False,
        "vision_input_mode": "data_image_url_base64",
        "prompt_used_only_as_context": True,
    }


def _split_characters_in_scene(life_stage_label: str) -> list[str]:
    """
    Split a [CHARACTERS_IN_SCENE: ...] tag body into ONE segment per person.

    A single scene can legitimately contain MULTIPLE distinct characters (e.g. a
    mother AND her adult son in the same frame). The generator formats each person
    as "AS_<LABEL> — <appearance>" and joins them, so the tag body can look like:

        "AS_OLD_MOTHER — 70s, graying bob, AS_YOUNG_ADULT — 30s, black hair"

    We detect a new person at every "AS_<LABEL>" token that is immediately followed
    by a dash (— / – / -), which is how a person header is written. Generic
    life-stage markers embedded INSIDE an appearance (e.g. a bracketed "[AS_ADULT]"
    used as an age hint) are NOT followed by a dash and so are not treated as new
    people.

    Fallback for the dash-less form the model sometimes emits — a bare, comma-only
    list of labels like "AS_ISUNSHIN, AS_SOLDIERS, AS_JAPANESE_SHIPS" (no dash, no
    appearance): each comma-separated chunk that starts with an AS_ label is treated
    as its own person, so crowds/enemies (soldiers, enemy troops) are not collapsed
    into just the first character. This is what made 이순신 scenes render only the
    admiral and drop the soldiers/Japanese forces.

    Returns the list of per-person segments (each still starting with its AS_
    header). If neither form yields multiple people, the whole label is returned as
    a single segment.
    """
    import re

    if not life_stage_label:
        return []

    # Preferred form: person headers = an AS_ token directly followed by a dash.
    headers = [
        m.start()
        for m in re.finditer(r'\bAS_\w+\s*[-—–]', life_stage_label)
    ]
    if len(headers) > 1:
        segments: list[str] = []
        for idx, start in enumerate(headers):
            end = headers[idx + 1] if idx + 1 < len(headers) else len(life_stage_label)
            segment = life_stage_label[start:end].strip().rstrip(',').strip()
            if segment:
                segments.append(segment)
        return segments

    # Fallback form: no dash headers, but a comma-separated list of AS_ labels.
    # Only split this way when EVERY non-empty chunk is a bare AS_ label (so we
    # don't wrongly split "AS_X — a man, holding a sword" appearance text on its
    # internal comma — that case already matched the dash branch above).
    chunks = [c.strip() for c in life_stage_label.split(",") if c.strip()]
    if len(chunks) > 1 and all(re.match(r'^\[?AS_\w+\]?$', c, re.IGNORECASE) for c in chunks):
        return chunks

    return [life_stage_label.strip()]


def _stage_key_from_segment(segment: str) -> str | None:
    """Return the person's [AS_XXX] key that begins a CHARACTERS_IN_SCENE segment."""
    import re

    embedded = re.match(r'\s*\[?(AS_\w+)\]?', segment, re.IGNORECASE)
    if embedded:
        return embedded.group(1)
    fallback = segment.split('—')[0].split('–')[0].split('-')[0].strip().strip('[]').strip()
    return fallback or None


def _extract_life_stage_description(character_sheet: str, life_stage_label: str | None) -> str | None:
    """
    Extract the character description(s) named by a [CHARACTERS_IN_SCENE: ...] tag
    from a character_sheet that uses [AS_CHILD], [AS_MOTHER], [AS_OLD_MAN]… labels.

    Handles BOTH cases:
      • one person in the scene  → returns that person's sheet description
      • several people (e.g. mother + adult son) → returns every present person's
        description joined with '; ', so no one is silently dropped.

    If the character_sheet doesn't use life stage labels, or none of the named
    labels resolve, returns None (caller falls back appropriately).
    """
    import re

    if not character_sheet or not life_stage_label:
        return None

    # Check if the character_sheet uses life stage labels at all
    has_labels = bool(re.search(r'\[AS_\w+\]', character_sheet))
    if not has_labels:
        return None

    descriptions: list[str] = []
    for segment in _split_characters_in_scene(life_stage_label):
        stage_key = _stage_key_from_segment(segment)
        if not stage_key:
            continue
        # [AS_LABEL]: description  (until the next [AS_ header or end of string)
        pattern = rf'\[{re.escape(stage_key)}\]:\s*(.+?)(?=\[AS_|\Z)'
        match = re.search(pattern, character_sheet, re.IGNORECASE | re.DOTALL)
        if match:
            descriptions.append(match.group(1).strip().rstrip('.'))
        else:
            # The sheet has no matching entry for this person; keep the tag's own
            # inline appearance so the person is still described rather than lost.
            inline = segment.strip().rstrip('.')
            if inline:
                descriptions.append(inline)

    if not descriptions:
        return None
    # De-duplicate while preserving order (same person may be tagged twice).
    seen: set[str] = set()
    unique = [d for d in descriptions if not (d in seen or seen.add(d))]
    return '; '.join(unique)


# Style keywords whose native look is soft/painterly. These get a much lighter
# sharpen so post-processing does NOT re-introduce the hard digital edges the
# soft styles (watercolor/storybook/oil) are specifically chosen to avoid.
_SOFT_STYLE_MARKERS = (
    "storybook", "watercolor", "수채", "little_prince", "fairytale", "ghibli",
    "oil_painting", "유화", "korean_picture_book", "picture_book", "childrens_book",
    "european_fairytale", "illustrated_novel", "renaissance", "vintage",
)


def _postprocess_image(path: Path, visual_style: str | None) -> None:
    """Upscale + gentle sharpen a finished PNG in place to improve perceived
    sharpness of the medium-tier render before it reaches the video encoder.

    Supersampling (upscale above the 1080x1920 video target, then let ffmpeg
    downscale during compose) plus a mild unsharp mask crisps edges and reduces
    aliasing WITHOUT changing the art direction or paying for a higher quality
    tier. Soft/painterly styles get a lighter unsharp so their look is kept.

    Best-effort and non-fatal: any failure leaves the original image untouched.
    """
    if not settings.image_postprocess:
        return
    try:
        from PIL import Image, ImageFilter
    except Exception as e:  # Pillow not installed → silently keep original
        logger.warning("Pillow unavailable; skipping image post-process: %s", e)
        return
    try:
        with Image.open(path) as im:
            im = im.convert("RGB")
            scale = settings.image_postprocess_scale
            if scale and scale > 1.0:
                im = im.resize(
                    (int(im.width * scale), int(im.height * scale)),
                    Image.LANCZOS,
                )
            style_lower = (visual_style or "").lower()
            is_soft = any(m in style_lower for m in _SOFT_STYLE_MARKERS)
            # Gentle for soft styles; a bit stronger for crisp styles (anime,
            # webtoon, cinematic) that tolerate — and benefit from — more edge contrast.
            unsharp = (
                ImageFilter.UnsharpMask(radius=1.5, percent=45, threshold=3)
                if is_soft
                else ImageFilter.UnsharpMask(radius=2.0, percent=100, threshold=3)
            )
            im = im.filter(unsharp)
            im.save(path, format="PNG")
        logger.info(
            "Post-processed image (scale=%s, soft_style=%s): %s",
            scale, is_soft, path.name,
        )
    except Exception as e:
        logger.warning("Image post-process failed (keeping original): %s", e)


async def generate_single_image(
    scene: ScriptScene,
    output_path: Path,
    character_sheet: Optional[str] = None,
    visual_style: Optional[str] = None,
    continuity_prompt: Optional[str] = None,
    scene_state: Optional[dict] = None,
    image_size: str = "1024x1536",
) -> Path:
    """
    Generate a single image for one scene.

    Uses scene-level meta-tags to extract ONLY the relevant character life stage
    instead of passing the full character_sheet (which may contain descriptions
    of multiple life stages, causing DALL-E to draw all ages in one image).

    Args:
        scene: ScriptScene with image_prompt
        output_path: Where to save the generated image
        character_sheet: Optional design sheet detailing character features
        visual_style: Optional visual style key (e.g., 'pixar', 'ghibli')
        continuity_prompt: Optional accumulated scene-to-scene state constraints

    Returns:
        Path to the saved image file
    """
    import re

    # Zero-cost test mode: skip the paid image API entirely and emit a local
    # placeholder. The prompt trace is still written so downstream vision QA (which
    # reads <stem>_final_prompt.txt) has its input; only the network call is faked.
    if settings.use_mock_apis:
        await _generate_mock_scene_image(scene, output_path)
        _write_final_image_prompt_trace(output_path, f"[MOCK] scene {scene.scene_number}: {scene.image_prompt or ''}")
        logger.info(f"[MOCK] scene {scene.scene_number} placeholder image → {output_path}")
        return output_path

    # 1. Extract meta-tags from image_prompt
    raw_prompt = scene.image_prompt
    cleaned_prompt, characters_in_scene, visual_state = _extract_scene_meta_tags(raw_prompt)

    if characters_in_scene:
        logger.info(
            f"Scene {scene.scene_number} meta-tags: "
            f"CHARACTERS={characters_in_scene}, VISUAL_STATE={visual_state}"
        )

    # 2. Sanitize prompt (remove trademarked words and fix broken style prefixes)
    # First, handle the common "3D Pixar/DreamWorks style high-quality animation" pattern cleanly
    sanitized_prompt = re.sub(
        r'\b3D\s+(?:pixar|dreamworks|disney|ghibli)(?:/(?:pixar|dreamworks|disney|ghibli))*\s+style\s+high-quality\s+animation\b',
        'Stylized 3D digital animation style',
        cleaned_prompt,
        flags=re.IGNORECASE
    )
    # Then sanitize any remaining trademarks individually
    sanitized_prompt = re.sub(
        r'\b(pixar|dreamworks|disney|ghibli|marvel|dc\s*comics)\b',
        '3D animation',
        sanitized_prompt,
        flags=re.IGNORECASE
    )

    # 3. Determine the character context to append
    # Priority: scene meta-tag life stage > full character_sheet (backward compat)
    scene_character_context = None
    # Person segmentation is also read later by the crowd-composition check, so
    # default it here for the paths that don't populate it below.
    person_segments = _split_characters_in_scene(characters_in_scene) if characters_in_scene else []
    multi_character = len(person_segments) > 1

    if characters_in_scene and character_sheet:
        # A scene can contain MULTIPLE distinct characters (e.g. mother + adult son).
        # Count the person-headers so the directive matches: "show ONLY this one"
        # is correct for a solo scene but WRONG for a multi-person scene (it makes
        # the model drop everyone but the first person — the cause of a man turning
        # into just the woman in a two-person frame).

        # Try to extract the specific life stage(s) from character_sheet
        stage_desc = _extract_life_stage_description(character_sheet, characters_in_scene)
        chosen_desc = stage_desc or characters_in_scene

        if multi_character:
            scene_character_context = (
                f"Characters in this scene (draw ALL of them, each as a separate person): {chosen_desc}. "
                f"IMPORTANT: This scene contains {len(person_segments)} distinct characters — "
                f"render every one of them together in the frame with their described gender, age, and appearance. "
                f"Do NOT merge them into one person, do NOT omit any of them, and do NOT change anyone's gender or age. "
                f"Show each character at the specific age described for them; do NOT show any other age version of a character."
            )
        else:
            scene_character_context = (
                f"Character in this scene: {chosen_desc}. "
                f"IMPORTANT: Show ONLY this character at this specific age. "
                f"Do NOT show any other age version of this character."
            )
        logger.info(
            f"Scene {scene.scene_number}: character context for {len(person_segments)} "
            f"character(s){' (multi-character scene)' if multi_character else ''}"
            f"{'' if stage_desc else ' — using tag appearance (no sheet match)'}"
        )
    elif character_sheet:
        # No meta-tags (backward compatibility) — use full character_sheet
        # Check if character_sheet has life stage labels
        has_labels = bool(re.search(r'\[AS_\w+\]', character_sheet))
        if has_labels:
            # Has labels but no scene meta-tag — this shouldn't happen with updated scripts
            # Fall back to full sheet but log a warning
            logger.warning(
                f"Scene {scene.scene_number}: character_sheet has life stage labels "
                f"but image_prompt has no [CHARACTERS_IN_SCENE] meta-tag. "
                f"Using full character_sheet (may cause multi-age rendering)."
            )
            scene_character_context = f"Character appearance: {character_sheet.strip()}"
        else:
            # Simple character_sheet without life stages — safe to use entirely
            scene_character_context = f"Character appearance: {character_sheet.strip()}"

    # 4. Resolve visual style templates using registry or fallback
    from app.services.style_registry import VISUAL_STYLES

    style_info = None
    if visual_style and visual_style.lower() in VISUAL_STYLES:
        style_info = VISUAL_STYLES[visual_style.lower()]

    if style_info:
        style_prefix = style_info["prefix"] + " "
        style_suffix = style_info["suffix"]
        is_animation = style_info["is_animation"]
    else:
        # Detect if prompt is animation/artistic style (fallback)
        is_animation = any(
            kw in cleaned_prompt.lower()
            for kw in [
                "animation", "illust", "cartoon", "drawing", "painting",
                "3d render", "anime", "pixar", "disney", "dreamworks",
                "art", "sketch", "comic", "claymation", "vector"
            ]
        )
        if is_animation:
            # Aim for a polished feature-film look (rich detail, real materials,
            # cinematic light) rather than a flat/"cute simplified" cartoon — the
            # latter reads as low quality. Keep expressive stylized characters but
            # with detailed surfaces and dramatic lighting.
            style_prefix = (
                "A premium cinematic 3D animated feature-film render, in the polished style of a modern Pixar/Disney theatrical film. "
                "Highly detailed, richly textured surfaces (metal, cloth, skin, hair strands), physically-based materials, "
                "soft volumetric lighting, subsurface scattering, cinematic depth of field, intricate background detail. "
                "Characters are expressive and stylized but rendered with fine detail — NOT flat, NOT oversimplified, NOT a cheap cartoon. "
            )
            style_suffix = (
                "Masterpiece quality, ultra-detailed, cinematic dramatic lighting, golden-hour glow, volumetric light rays, "
                "sharp focus, 8k, professional 3D render, 9:16 vertical format, vibrant yet natural colors, rich shading and highlights. "
                "IMPORTANT style restriction: This MUST be a high-end cinematic 3D animated render, richly detailed like a theatrical animated film. "
                "Do NOT make it flat, simple, or a low-detail cartoon; do NOT use photorealism of a real person; do NOT render as a real photograph. "
                "Keep a consistent, beautiful, detailed 3D animated-film style across all characters and scenes."
            )
        else:
            style_prefix = (
                "A cinematic realistic photograph. "
                "The character and background must be drawn as a real-life human being and environment with realistic skin textures and natural features. "
            )
            style_suffix = (
                "Ultra high quality, cinematic lighting, photorealistic, 9:16 vertical format, "
                "dramatic composition, vibrant colors, professional photography. "
                "IMPORTANT style restriction: This MUST be a real-life photograph. "
                "Do NOT draw a cartoon, do NOT use 3D rendering, do NOT make it an illustration or drawing."
            )

    # 5. Build the final prompt through explicit Prompt Translation sources.
    # Scene Contract has the highest authority; the post-merge resolver removes
    # any later source text that contradicts the current asset state.
    contract_state = scene_contract_from_state(scene_state, continuity_prompt)
    prompt_sources: list[PromptSource] = []

    if continuity_prompt:
        prompt_sources.append(PromptSource(
            "Scene Contract",
            10,
            f"Strict story continuity constraints / AUTHORITATIVE SCENE CONTRACT AND CONTINUITY CONSTRAINTS: {continuity_prompt.strip()}",
        ))

    event_types = {
        event.get("type")
        for event in (scene_state or {}).get("events", [])
        if isinstance(event, dict)
    }

    # Crowd / army / fleet camera correction. A scene whose text calls for many
    # soldiers or many ships (e.g. 이순신's 13 panokseons) but ALSO carries a
    # "close-up" camera instruction renders as a single figure or a single ship,
    # because a tight frame physically cannot hold a crowd. When we detect a crowd
    # scene, we force a wide establishing shot and explicitly demand MULTIPLE
    # figures/vessels filling the frame, at high priority so it overrides the
    # draft's close-up wording. (Image models can't count exactly, so we ask for
    # "many / a large group / a fleet" rather than a precise number.)
    crowd_scene = (
        _mentions_crowd(sanitized_prompt, continuity_prompt, characters_in_scene)
        or (multi_character and len(person_segments) >= 2)
    )
    if crowd_scene:
        directive = (
            "Mandatory crowd/army/fleet composition contract: this is a WIDE "
            "establishing shot (or bird's-eye wide shot), NOT a close-up. Do NOT "
            "frame a single face or a single figure. The frame MUST clearly show "
            "MULTIPLE distinct people (a large group / many soldiers) and, if the "
            "scene involves boats or ships, MULTIPLE separate vessels forming a "
            "fleet spread across the water — many ships, not one. Fill the frame "
            "with the crowd/fleet as the main subject; the hero may be present but "
            "must NOT be the only thing visible. Keep every figure at a consistent "
            "small-to-medium scale so many of them fit in one wide frame."
        )
        if _prompt_has_closeup(sanitized_prompt):
            directive += (
                " Override any 'close-up', 'macro', or 'tight shot' wording elsewhere "
                "in this prompt: ignore it and use a wide shot instead."
            )
        prompt_sources.append(PromptSource("Crowd Composition Contract", 9, directive))
        logger.info(
            "Scene %s: crowd/fleet scene detected — forcing wide shot%s",
            scene.scene_number,
            " (overriding close-up)" if _prompt_has_closeup(sanitized_prompt) else "",
        )

    if _is_happy_prince_context(sanitized_prompt, continuity_prompt, character_sheet):
        prompt_sources.append(PromptSource(
            "Happy Prince Sword Continuity Contract",
            14,
            "Persistent sword asset contract: the Happy Prince statue's sword geometry must remain identical across scenes unless the story explicitly changes the sword. Keep the same blade shape, blade length, crossguard shape, hilt, pommel, ruby socket position, and overall sword geometry. Between ruby-present and ruby-removed scenes, only the ruby attachment state changes; the sword, hilt, pommel, crossguard, blade, and empty ruby socket position remain unchanged.",
        ))
    if "remove_gold_leaf" in event_types:
        prompt_sources.append(PromptSource(
            "Gold Leaf Transfer Contract",
            12,
            "Mandatory gold_leaf asset_transfer spatial contract: use a medium-wide shot showing the prince statue, the living swallow, detached gold leaf sheets, and visible distance in one frame. The swallow is already carrying detached bright yellow-gold leaf sheets in its beak or feet and is flying away from the statue, not toward the face. Detached gold leaf sheets are already separated from the statue and floating between the statue and swallow. The swallow's beak must remain clearly separated from the prince statue's face with visible empty air gap between them. No physical contact between the swallow and the prince statue. Do not show pecking, biting, or scraping material directly from the face. Do not show the beak touching the prince face or near the prince's nose, cheek, lips, or eye socket. Show the stripped patch on the prince statue where dull gray lead is exposed; make the transfer read as carrying away already-detached gold leaf, not face contact.",
        ))
    if "deliver_gold_leaf" in event_types or (scene.scene_number == 7 and "remove_gold_leaf" in event_types):
        prompt_sources.append(PromptSource(
            "Gold Leaf Delivery Contract",
            13,
            "Mandatory gold_leaf delivery visual contract: show the living swallow visibly delivering a large bright yellow-gold leaf piece to poor people; the gold leaf must be prominent in the swallow's beak/feet or recipient's hands; poor recipients must be visible in the same frame. If the prince statue is also needed for continuity, keep the stripped dull-lead prince statue visible in the background while the swallow-to-poor-people delivery remains the foreground action.",
        ))
    gemstone_removal_event = bool(
        {"remove_ruby", "remove_left_sapphire", "remove_right_sapphire", "remove_sapphire_sequence"} & event_types
    )
    if gemstone_removal_event:
        prompt_sources.append(PromptSource(
            "Gemstone Transfer Spatial Contract",
            11,
            "Mandatory gemstone asset_transfer action contract: this is an action/transfer scene, not only an after-state. "
            "The image must show explicit visual evidence of the transfer action itself. "
            "For ruby transfer, show the swallow carrying the bright red ruby or the ruby clearly detached between the statue and swallow. "
            "For sapphire transfer, show the swallow visibly carrying the bright blue sapphire, or the blue sapphire visibly detached during removal, or the blue sapphire clearly visible between the statue and the swallow. "
            "Do not only show an empty eye socket or empty jewel mount. "
            "The transferred gemstone must be a clearly separated, brightly colored object visible against the sky/background, not hidden, cropped, or merely implied by the missing socket. "
            "The swallow must NOT touch, peck, or press its beak against the prince statue's face or eyes. "
            "Instead, show the swallow already in flight AWAY from the statue with at least a hand-width gap of open air between the swallow and the statue's face. "
            "The empty eye socket or jewel mount on the statue must remain visible as the origin point. "
            "Camera framing: medium shot showing both the statue's face with empty socket AND the departing swallow with the visible gemstone, NOT a macro close-up of beak-to-face contact.",
        ))

    prompt_sources.append(PromptSource("Style Prompt", 20, style_prefix))
    prompt_sources.append(PromptSource("Draft Prompt", 40, sanitized_prompt))

    if visual_state:
        vs_clean = visual_state.strip()
        vs_lower = vs_clean.lower()
        vs_directive = f"Strict visual environment constraint: {vs_clean}."

        # Inject reinforced background constraints for tree/stump stages
        if any(kw in vs_lower for kw in ["stump", "no branches", "no trunk", "no leaves", "no apples", "no fruits"]):
            vs_directive += (
                " Show ONLY the single main subject. "
                "Do NOT draw any other trees, do NOT draw any green leaves, "
                "do NOT show any branches, do NOT draw any fruits or apples. "
                "The entire surrounding background and landscape must be barren and completely free of any other trees."
            )
        else:
            vs_directive += " Strictly follow these negative restrictions; do NOT draw any absent elements."

        prompt_sources.append(PromptSource("Negative Prompt", 70, vs_directive))

    if scene_character_context:
        prompt_sources.append(PromptSource("Character Context", 50, scene_character_context))

    if _is_happy_prince_context(sanitized_prompt, continuity_prompt, character_sheet):
        prompt_sources.append(PromptSource(
            "Canonical Context",
            60,
            build_happy_prince_canonical_context(contract_state, " ".join([sanitized_prompt, character_sheet or ""])),
        ))

    # Language of any in-image lettering must be Korean, never English. Diffusion
    # models otherwise default to English signage/book pages/banners — wrong for a
    # Korean short (esp. historical/Joseon settings). We do NOT forbid text
    # outright (user wants Korean where writing would naturally appear); we forbid
    # ENGLISH and steer any writing to Korean hangul (or hanja for historical
    # scenes). Note: image models render CJK poorly, so incidental writing should
    # stay small/background rather than a large legible focal sign.
    prompt_sources.append(PromptSource(
        "Language Constraint",
        75,
        "Any writing in the image (books, signs, banners, documents) must be Korean "
        "hangul (한글) — or hanja (漢字) for a Joseon-era setting — never English or "
        "Latin letters. Keep any writing small and incidental, not a large focal sign.",
    ))

    # Keep character age/body-type faithful to the script REGARDLESS of visual
    # style. Storybook / "children's book" / cute-cartoon styles otherwise pull
    # every character toward child-like proportions (big head, round face, small
    # body), so a "late-20s scholar" gets drawn as a little kid. The style must
    # govern rendering technique (linework, palette, texture) ONLY — never the
    # character's apparent age. Priority 65 keeps it above the style suffix (80)
    # so the age rule is stated after the style, i.e. it is not overridden by the
    # "cute/children's" wording.
    prompt_sources.append(PromptSource(
        "Character Age Fidelity",
        65,
        "Age fidelity: keep the chosen art style and its native character "
        "proportions, but render each character at the EXACT age stated — adults as "
        "full-grown adults (adult face, height, build), children as children. Never "
        "draw an adult character as a small child.",
    ))

    prompt_sources.append(PromptSource("Style Prompt", 80, style_suffix))
    prompt = merge_prompt_sources(prompt_sources)
    prompt = resolve_prompt_conflicts(prompt, contract_state)
    _write_final_image_prompt_trace(output_path, prompt)

    logger.info(f"Generating image for scene {scene.scene_number}: {prompt[:120]}...")

    max_retries = 4
    base_delay = 2.0  # seconds

    for attempt in range(1, max_retries + 1):
        try:
            response = await client.images.generate(
                model=settings.image_model,
                prompt=prompt,
                n=1,
                # Portrait "1024x1536" for shortform (default); longform passes a
                # landscape size like "1536x1024".
                size=image_size,
                quality=settings.image_quality,
            )
            image_data = response.data[0]

            if hasattr(image_data, "b64_json") and image_data.b64_json:
                img_bytes = base64.b64decode(image_data.b64_json)
                output_path.write_bytes(img_bytes)
            elif hasattr(image_data, "url") and image_data.url:
                import httpx
                async with httpx.AsyncClient() as http:
                    resp = await http.get(image_data.url)
                    resp.raise_for_status()
                    output_path.write_bytes(resp.content)
            break
        except Exception as e:
            err_msg = str(e).lower()

            # Billing/quota exhaustion is an ACCOUNT-level, non-transient condition:
            # every scene will fail identically and no amount of retrying will help.
            # Fail fast with a clear, actionable message instead of burning through
            # exponential-backoff retries per scene and then surfacing a misleading
            # "no reusable fallback" error that hides the real cause.
            is_billing_error = (
                "billing_hard_limit_reached" in err_msg
                or "billing hard limit" in err_msg
                or "billing_limit" in err_msg
                or "insufficient_quota" in err_msg
                or "exceeded your current quota" in err_msg
            )
            if is_billing_error:
                logger.error(
                    "Image generation for scene %s hit an OpenAI billing/quota limit — "
                    "aborting without retry (account-level, non-recoverable): %s",
                    scene.scene_number, e,
                )
                raise RuntimeError(
                    "OpenAI 이미지 생성 청구 한도(billing hard limit)에 도달했습니다. "
                    "OpenAI 계정의 결제/사용량 한도를 확인·상향한 뒤 다시 시도하세요. "
                    f"(scene {scene.scene_number}, 원본 오류: {e})"
                ) from e

            # gpt-image output moderation (moderation_stage=output, categories=['other'])
            # is a PROBABILISTIC false positive: measured ~0% over 60 calls of the
            # very prompts that had been blocked in a job. So we RETRY it (a fresh
            # generation of the same prompt almost always passes) instead of failing
            # immediately. Only if it keeps getting blocked across all attempts do we
            # treat it as a genuine violation and surface it.
            is_moderation_block = (
                "moderation_blocked" in err_msg
                or "safety system" in err_msg
                or "content policy" in err_msg
                or "content_policy" in err_msg
            )
            if attempt == max_retries:
                logger.error(
                    f"Image generation/download failed for scene {scene.scene_number} "
                    f"after {attempt} attempts (last error): {e}"
                )
                raise e

            # Moderation false positives don't need a long backoff (they aren't a
            # server-load signal); retry quickly. Other errors keep exponential backoff.
            delay = 0.5 if is_moderation_block else base_delay * (2 ** (attempt - 1))
            reason = "moderation false-positive" if is_moderation_block else "error"
            logger.warning(
                f"Image generation for scene {scene.scene_number} hit a {reason} on "
                f"attempt {attempt}/{max_retries} (retrying in {delay:.1f}s): {e}"
            )
            await asyncio.sleep(delay)

    logger.info(f"Saved scene {scene.scene_number} image → {output_path}")
    _postprocess_image(output_path, visual_style)
    return output_path


async def _generate_mock_scene_image(scene: ScriptScene, path: Path) -> None:
    """Zero-cost placeholder image for USE_MOCK_APIS test runs.

    A solid vertical frame with the scene number burned in, so a generated video is
    still watchable/orderable without calling the paid image API. Deterministic per
    scene (hue derived from scene number) so scenes look distinct.
    """
    from app.utils.ffmpeg_helpers import get_ffmpeg_path
    import subprocess

    ffmpeg = get_ffmpeg_path()
    # Distinct-ish background per scene (cycle through a few dark tones).
    palette = ["0x1E1E2E", "0x2E1E28", "0x1E2E28", "0x28281E", "0x1E2838", "0x2A1E32"]
    color = palette[(scene.scene_number - 1) % len(palette)]
    label = f"MOCK  SCENE {scene.scene_number:02d}"
    cmd = [
        ffmpeg, "-y",
        "-f", "lavfi",
        "-i", f"color=color={color}:size={settings.video_width}x{settings.video_height}",
        "-vf", (
            f"drawtext=text='{label}':fontcolor=white:fontsize=90:"
            "x=(w-text_w)/2:y=(h-text_h)/2"
        ),
        "-frames:v", "1",
        str(path),
    ]

    def _sync_run():
        return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    res = await asyncio.to_thread(_sync_run)
    if res.returncode != 0:
        # drawtext needs a font; if it fails (e.g. no default font), fall back to a
        # plain solid frame so the pipeline still gets a valid image.
        logger.warning(
            "[MOCK] drawtext placeholder failed for scene %s (%s); using solid color",
            scene.scene_number, res.stderr.decode("utf-8", errors="replace")[-200:],
        )
        await _generate_fallback_image(path)


async def _generate_fallback_image(path: Path) -> None:
    """Generate a high-quality solid dark gray/purple vertical image using FFmpeg as a fallback."""
    from app.utils.ffmpeg_helpers import get_ffmpeg_path
    import subprocess

    ffmpeg = get_ffmpeg_path()
    cmd = [
        ffmpeg, "-y",
        "-f", "lavfi",
        "-i", f"color=color=0x1E1E2E:size={settings.video_width}x{settings.video_height}",
        "-frames:v", "1",
        str(path)
    ]
    def _sync_run():
        return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    res = await asyncio.to_thread(_sync_run)
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", errors="replace")
        logger.error(f"FFmpeg fallback image generation failed: {err}")
        raise RuntimeError(f"FFmpeg color image generation failed: {err}")
    logger.info(f"Generated FFmpeg color fallback image at {path}")


async def generate_scene_images(
    scenes: list[ScriptScene],
    job_dir: Path,
    character_sheet: Optional[str] = None,
    on_progress: callable = None,
    visual_style: Optional[str] = None,
    scene_continuity_prompts: Optional[dict[int, str]] = None,
    scene_states_by_number: Optional[dict[int, dict]] = None,
) -> list[Path]:
    """
    Generate images for all scenes in parallel (with concurrency limit).

    Args:
        scenes: List of ScriptScene objects
        job_dir: Job output directory
        character_sheet: Optional description of the main character(s) for consistency
        on_progress: Optional callback(scene_number, total) for progress updates
        visual_style: Optional visual style key (e.g., 'pixar', 'ghibli')
        scene_continuity_prompts: Optional mapping from scene number to accumulated state constraints
        scene_states_by_number: Optional mapping from scene number to machine-readable current scene state

    Returns:
        List of paths to generated images, ordered by scene number
    """
    images_dir = job_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    semaphore = asyncio.Semaphore(3)  # Max 3 concurrent API calls

    async def _gen_with_semaphore(scene: ScriptScene) -> Path:
        async with semaphore:
            path = images_dir / f"scene_{scene.scene_number:02d}.png"
            try:
                result = await generate_single_image(
                    scene,
                    path,
                    character_sheet=character_sheet,
                    visual_style=visual_style,
                    continuity_prompt=(scene_continuity_prompts or {}).get(scene.scene_number),
                    scene_state=(scene_states_by_number or {}).get(scene.scene_number),
                )
            except Exception as e:
                logger.error(f"Failed to generate image for scene {scene.scene_number} via OpenAI: {e}")

                # Account-level billing/quota exhaustion cannot be recovered by falling
                # back to a previous scene (every scene fails identically, so there is no
                # good previous image to reuse). Re-raise the clear cause immediately
                # rather than emitting a misleading "no reusable fallback" message.
                if "billing" in str(e).lower() or "quota" in str(e).lower():
                    raise

                # Scene 1 is the hook frame — a blank/solid-colour placeholder there
                # ruins the video. Do NOT silently degrade it: fail loudly so the job
                # is flagged (and F4's retry/isolation can act), with the cause logged.
                if scene.scene_number == 1:
                    logger.error(
                        "Scene 1 (hook) image could not be generated — failing the job "
                        "instead of emitting a placeholder. cause=%s: %s",
                        type(e).__name__, e,
                    )
                    raise RuntimeError(
                        f"Scene 1 (hook) image generation failed: {type(e).__name__}: {e}"
                    ) from e

                # Later scenes: reuse the previous scene's image rather than a solid
                # colour, so the video still reads as continuous.
                fallback_success = False
                prev_path = images_dir / f"scene_{scene.scene_number - 1:02d}.png"
                if prev_path.exists() and prev_path.stat().st_size > 0:
                    try:
                        import shutil
                        shutil.copy(prev_path, path)
                        logger.info(f"Copied image from previous scene ({prev_path.name}) to {path.name} as fallback")
                        fallback_success = True
                    except Exception as copy_err:
                        logger.error(f"Failed to copy previous scene image: {copy_err}")

                if not fallback_success:
                    logger.error(
                        "No usable image for scene %s and no previous scene to reuse — "
                        "failing the job. cause=%s: %s",
                        scene.scene_number, type(e).__name__, e,
                    )
                    raise RuntimeError(
                        f"Image generation failed for scene {scene.scene_number} "
                        f"with no reusable fallback: {type(e).__name__}: {e}"
                    ) from e

                result = path

            if on_progress:
                await on_progress(scene.scene_number, len(scenes))
            return result

    tasks = [_gen_with_semaphore(scene) for scene in scenes]
    image_paths = await asyncio.gather(*tasks)

    logger.info(f"Generated {len(image_paths)} scene images")
    return sorted(image_paths, key=lambda p: p.name)


async def generate_longform_scene_images(
    scenes: list[ScriptScene],
    job_dir: Path,
    character_sheet: Optional[str] = None,
    on_progress: callable = None,
    visual_style: Optional[str] = None,
    scene_continuity_prompts: Optional[dict[int, str]] = None,
    scene_states_by_number: Optional[dict[int, dict]] = None,
    max_images: int = 16,
    image_size: str = "1536x1024",
) -> list[Path]:
    """Longform image generation with IMAGE REUSE.

    A longform video can have hundreds of scenes; generating one image per scene
    would be prohibitively slow/expensive. Instead we generate at most `max_images`
    distinct landscape images and map many consecutive scenes onto each one. The
    scenes are split into `max_images` contiguous groups; the FIRST scene of each
    group is used as the visual anchor that actually gets an image generated, and
    every scene in the group reuses that image path.

    Returns a per-scene list of image paths (length == len(scenes)); consecutive
    entries deliberately repeat the same path so `compose_video`'s
    is_first_appearance logic (video_composer.py) treats them as one visual.
    """
    images_dir = job_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    n = len(scenes)
    group_count = max(1, min(max_images, n))
    # Contiguous, as-even-as-possible groups over the scene list.
    boundaries = [round(i * n / group_count) for i in range(group_count + 1)]
    groups = [scenes[boundaries[i]:boundaries[i + 1]] for i in range(group_count)]
    groups = [g for g in groups if g]  # drop any empty groups (n < max_images edge)

    logger.info(
        "Longform image reuse: %d scenes → %d distinct images (%s)",
        n, len(groups), image_size,
    )

    semaphore = asyncio.Semaphore(3)

    async def _gen_anchor(group_index: int, anchor: ScriptScene) -> Path:
        async with semaphore:
            path = images_dir / f"image_{group_index:02d}.png"
            try:
                await generate_single_image(
                    anchor,
                    path,
                    character_sheet=character_sheet,
                    visual_style=visual_style,
                    continuity_prompt=(scene_continuity_prompts or {}).get(anchor.scene_number),
                    scene_state=(scene_states_by_number or {}).get(anchor.scene_number),
                    image_size=image_size,
                )
            except Exception as e:
                logger.error("Longform anchor image %s failed: %s", group_index, e)
                if "billing" in str(e).lower() or "quota" in str(e).lower():
                    raise
                # Reuse the previous anchor image if one exists, else fail.
                prev = images_dir / f"image_{group_index - 1:02d}.png"
                if prev.exists() and prev.stat().st_size > 0:
                    import shutil
                    shutil.copy(prev, path)
                    logger.info("Reused previous anchor image for group %s", group_index)
                else:
                    raise RuntimeError(
                        f"Longform anchor image {group_index} failed with no reusable fallback: {e}"
                    ) from e
            if on_progress:
                await on_progress(group_index + 1, len(groups))
            return path

    anchor_tasks = [_gen_anchor(i, group[0]) for i, group in enumerate(groups)]
    anchor_paths = await asyncio.gather(*anchor_tasks)

    # Expand: every scene in a group points at that group's single image.
    per_scene_paths: list[Path] = []
    for group, anchor_path in zip(groups, anchor_paths):
        per_scene_paths.extend([anchor_path] * len(group))

    logger.info(
        "Longform generated %d distinct images for %d scenes",
        len(anchor_paths), len(per_scene_paths),
    )
    return per_scene_paths
