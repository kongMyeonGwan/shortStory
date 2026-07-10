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

    characters_match = re.search(
        r'\[CHARACTERS_IN_SCENE:\s*(.+?)\]',
        image_prompt,
        re.IGNORECASE
    )
    visual_state_match = re.search(
        r'\[VISUAL_STATE:\s*(.+?)\]',
        image_prompt,
        re.IGNORECASE
    )

    characters_in_scene = characters_match.group(1).strip() if characters_match else None
    visual_state = visual_state_match.group(1).strip() if visual_state_match else None

    # Remove meta-tags from the prompt (they are for internal use, not for DALL-E)
    cleaned = re.sub(r'\[CHARACTERS_IN_SCENE:\s*.+?\]', '', image_prompt, flags=re.IGNORECASE)
    cleaned = re.sub(r'\[VISUAL_STATE:\s*.+?\]', '', cleaned, flags=re.IGNORECASE)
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


def _extract_life_stage_description(character_sheet: str, life_stage_label: str | None) -> str | None:
    """
    Extract ONLY the description for a specific life stage from a character_sheet
    that uses [AS_CHILD], [AS_YOUNG_MAN], [AS_OLD_MAN] labels.

    If the character_sheet doesn't use life stage labels, returns None
    (caller should use full character_sheet as fallback).
    """
    import re

    if not character_sheet or not life_stage_label:
        return None

    # Check if the character_sheet uses life stage labels at all
    has_labels = bool(re.search(r'\[AS_\w+\]', character_sheet))
    if not has_labels:
        return None

    # Normalize the life_stage_label (e.g., "AS_YOUNG_MAN — 25-year-old..." → "AS_YOUNG_MAN")
    stage_key = life_stage_label.split('—')[0].split('–')[0].strip()
    # Remove brackets if present
    stage_key = stage_key.strip('[]').strip()

    # Find all [AS_XXX]: ... sections
    # Pattern: [AS_LABEL]: description (until next [AS_ or end of string)
    pattern = rf'\[{re.escape(stage_key)}\]:\s*(.+?)(?=\[AS_|\Z)'
    match = re.search(pattern, character_sheet, re.IGNORECASE | re.DOTALL)

    if match:
        return match.group(1).strip().rstrip('.')

    return None


async def generate_single_image(
    scene: ScriptScene,
    output_path: Path,
    character_sheet: Optional[str] = None,
    visual_style: Optional[str] = None,
    continuity_prompt: Optional[str] = None,
    scene_state: Optional[dict] = None,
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

    if characters_in_scene and character_sheet:
        # Try to extract ONLY the specific life stage from character_sheet
        stage_desc = _extract_life_stage_description(character_sheet, characters_in_scene)
        if stage_desc:
            scene_character_context = (
                f"Character in this scene: {stage_desc}. "
                f"IMPORTANT: Show ONLY this character at this specific age. "
                f"Do NOT show any other age version of this character."
            )
            logger.info(
                f"Scene {scene.scene_number}: Using life-stage-specific character context "
                f"instead of full character_sheet"
            )
        else:
            # Meta-tag exists but couldn't extract stage from sheet;
            # use the meta-tag's own description
            scene_character_context = (
                f"Character in this scene: {characters_in_scene}. "
                f"IMPORTANT: Show ONLY this character at this specific age. "
                f"Do NOT show any other age version of this character."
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
            style_prefix = (
                "A stylized 3D digital cartoon animation style render. "
                "All characters and backgrounds must be drawn in a consistent, cute 3D cartoon style with large expressive cartoon eyes, smooth simplified skin, and stylized features. "
            )
            style_suffix = (
                "Ultra high quality, cinematic lighting, 9:16 vertical format, "
                "dramatic composition, vibrant colors, 3D render, digital art, stylized illustration. "
                "IMPORTANT style restriction: This MUST be a stylized 3D digital animation render. "
                "Do NOT draw a realistic photo, do NOT use photorealism, do NOT render as a real person. "
                "Keep a consistent, beautiful 3D cartoon style across all characters of all ages."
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
                size="1024x1792",  # Native 9:16 portrait
                quality="low",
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
            # If it's a content policy/safety block, don't waste time retrying
            is_policy_violation = "policy" in err_msg or "safety" in err_msg or "violat" in err_msg
            if is_policy_violation or attempt == max_retries:
                logger.error(f"Image generation/download failed for scene {scene.scene_number} on attempt {attempt}: {e}")
                raise e

            delay = base_delay * (2 ** (attempt - 1))
            logger.warning(
                f"Image generation/download failed for scene {scene.scene_number} on attempt {attempt} (retrying in {delay:.1f}s): {e}"
            )
            await asyncio.sleep(delay)

    logger.info(f"Saved scene {scene.scene_number} image → {output_path}")
    return output_path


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

                # Try fallback: copy previous scene's image
                fallback_success = False
                if scene.scene_number > 1:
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
                    try:
                        await _generate_fallback_image(path)
                    except Exception as fallback_err:
                        logger.error(f"Failed to generate color fallback image: {fallback_err}")
                        raise RuntimeError(f"All image fallback strategies failed for scene {scene.scene_number}") from e

                result = path

            if on_progress:
                await on_progress(scene.scene_number, len(scenes))
            return result

    tasks = [_gen_with_semaphore(scene) for scene in scenes]
    image_paths = await asyncio.gather(*tasks)

    logger.info(f"Generated {len(image_paths)} scene images")
    return sorted(image_paths, key=lambda p: p.name)
