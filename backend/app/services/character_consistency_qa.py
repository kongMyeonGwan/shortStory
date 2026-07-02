"""Character consistency QA for generated story images."""
from __future__ import annotations

import base64
import json
import logging
import re
from pathlib import Path
from typing import Any

from openai import AsyncOpenAI

from app.config import settings
from app.models import Script, ScriptScene
from app.services.story_continuity import HAPPY_PRINCE_RULESET, detect_story_ruleset

client = AsyncOpenAI(api_key=settings.openai_api_key)
logger = logging.getLogger(__name__)


def _issue(rule_id: str, reason: str, evidence: str = "", scene_number: int | None = None) -> dict[str, Any]:
    issue: dict[str, Any] = {"rule_id": rule_id, "reason": reason, "evidence": evidence}
    if scene_number is not None:
        issue["scene_number"] = scene_number
    return issue


def _json_from_vision_text(text: str) -> dict[str, Any]:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text or "", re.DOTALL)
        if match:
            return json.loads(match.group(0))
        raise


def evaluate_happy_prince_character_observation(observed: dict[str, Any], scene_number: int | None = None, required_characters: set[str] | None = None) -> list[dict[str, Any]]:
    """Deterministically fail observations that break visible character identity."""
    issues: list[dict[str, Any]] = []
    required_characters = required_characters or {"prince", "swallow"}
    require_prince = "prince" in required_characters or "prince_statue" in required_characters
    require_swallow = "swallow" in required_characters
    confidence = observed.get("confidence")
    reason_text = str(observed.get("reason", "")).lower()
    no_visible_details = any(marker in reason_text for marker in ("completely dark", "no visible characters", "no visible character", "no visible details"))
    if no_visible_details:
        return []
    if isinstance(confidence, (int, float)) and float(confidence) < 0.55:
        issues.append(_issue("character_consistency_low_confidence", "Character consistency observation confidence is too low", str(confidence), scene_number))

    required_true: dict[str, str] = {}
    if require_prince:
        required_true.update({
            "prince_identity_consistent": "Happy Prince face/statue identity changed too much between scenes",
            "prince_statue_form_consistent": "Happy Prince was not kept as the same statue form",
        })
    if require_swallow:
        required_true.update({
            "swallow_identity_consistent": "Swallow identity changed too much between scenes",
            "swallow_blue_feathers": "Swallow does not keep blue feathers",
            "swallow_white_chest": "Swallow does not keep a white chest",
            "swallow_not_statue": "Swallow was rendered as a statue/metal/stone object",
        })
    for key, reason in required_true.items():
        if observed.get(key) is False:
            issues.append(_issue(key, reason, str(observed.get("reason", "")), scene_number))

    if require_prince and observed.get("prince_rendered_as_living_human") is True:
        issues.append(_issue("prince_rendered_as_living_human", "Happy Prince must remain a statue, not a living human", str(observed.get("reason", "")), scene_number))
    if require_swallow and observed.get("swallow_rendered_as_metallic") is True:
        issues.append(_issue("swallow_rendered_as_metallic", "Swallow must be a living bird, not metallic/golden/bronze/stone", str(observed.get("reason", "")), scene_number))
    if require_swallow and observed.get("swallow_body_type_consistent") is False:
        issues.append(_issue("swallow_body_type_consistent", "Swallow body type/size is inconsistent", str(observed.get("reason", "")), scene_number))
    if require_prince and observed.get("prince_face_or_statue_shape_drift") is True:
        issues.append(_issue("prince_reference_shape_drift", "Prince statue shape/face drifted from the reference image", str(observed.get("reason", "")), scene_number))
    if require_swallow and observed.get("swallow_color_drift") is True:
        issues.append(_issue("swallow_reference_color_drift", "Swallow color drifted from the reference image", str(observed.get("reason", "")), scene_number))
    if require_swallow and observed.get("swallow_body_shape_drift") is True:
        issues.append(_issue("swallow_reference_body_shape_drift", "Swallow body shape drifted from the reference image", str(observed.get("reason", "")), scene_number))
    prince_similarity = observed.get("reference_prince_similarity_score")
    if require_prince and isinstance(prince_similarity, (int, float)) and float(prince_similarity) < 0.55:
        issues.append(_issue("reference_prince_similarity_low", "Prince similarity to reference image is too low", str(prince_similarity), scene_number))
    swallow_similarity = observed.get("reference_swallow_similarity_score")
    if require_swallow and isinstance(swallow_similarity, (int, float)) and float(swallow_similarity) < 0.55:
        issues.append(_issue("reference_swallow_similarity_low", "Swallow similarity to reference image is too low", str(swallow_similarity), scene_number))
    return issues


async def qa_character_consistency_with_vision(
    scene: ScriptScene,
    image_path: Path,
    character_sheet: str | None = None,
    final_prompt: str | None = None,
    reference_image_path: Path | None = None,
    required_characters: set[str] | None = None,
) -> dict[str, Any]:
    image_b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
    reference_b64 = base64.b64encode(reference_image_path.read_bytes()).decode("ascii") if reference_image_path and reference_image_path.exists() and reference_image_path != image_path else None
    qa_prompt = (
        "You are a strict Character Consistency QA inspector for a generated image from The Happy Prince. "
        "Inspect the actual image pixels and the provided canonical character sheet. "
        "This is not a story-writing task: do not invent or rewrite story content, and compare only the actual image pixels, character sheet, and reference image when present. "
        "The prince must remain the same gilded statue identity/form across scenes; state damage is allowed, identity drift is not. "
        "The swallow must remain a living small bird with blue feathers and a white chest; it must never be golden, metallic, bronze, stone, statue-like, or oversized. "
        "If a reference image is provided, compare the current image against it for prince statue shape/face and swallow color/body consistency. "
        "Return ONLY a JSON object with these exact keys:\n"
        "{\n"
        "  \"prince_identity_consistent\": true,\n"
        "  \"prince_statue_form_consistent\": true,\n"
        "  \"prince_rendered_as_living_human\": false,\n"
        "  \"swallow_identity_consistent\": true,\n"
        "  \"swallow_blue_feathers\": true,\n"
        "  \"swallow_white_chest\": true,\n"
        "  \"swallow_not_statue\": true,\n"
        "  \"swallow_rendered_as_metallic\": false,\n"
        "  \"swallow_body_type_consistent\": true,\n"
        "  \"compared_to_reference\": true,\n"
        "  \"reference_prince_similarity_score\": 0.86,\n"
        "  \"reference_swallow_similarity_score\": 0.82,\n"
        "  \"prince_face_or_statue_shape_drift\": false,\n"
        "  \"swallow_color_drift\": false,\n"
        "  \"swallow_body_shape_drift\": false,\n"
        "  \"confidence\": 0.9,\n"
        "  \"reason\": \"brief visual evidence\"\n"
        "}\n"
        f"Scene number: {scene.scene_number}\n"
        f"Narration: {scene.narration or ''}\n"
        f"Character sheet: {(character_sheet or '')[:1800]}\n"
        f"Final prompt excerpt: {(final_prompt or '')[:1800]}"
    )

    required = {
        "prince_identity_consistent", "prince_statue_form_consistent", "prince_rendered_as_living_human",
        "swallow_identity_consistent", "swallow_blue_feathers", "swallow_white_chest", "swallow_not_statue",
        "swallow_rendered_as_metallic", "swallow_body_type_consistent", "confidence", "reason",
        "compared_to_reference", "reference_prince_similarity_score", "reference_swallow_similarity_score",
        "prince_face_or_statue_shape_drift", "swallow_color_drift", "swallow_body_shape_drift",
    }
    last_error: Exception | None = None
    data: dict[str, Any] | None = None
    for _attempt in range(1, 4):
        try:
            content = [
                {"type": "text", "text": qa_prompt},
            ]
            if reference_b64:
                content.append({"type": "text", "text": "REFERENCE IMAGE: use this as the baseline character design for prince statue and swallow."})
                content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{reference_b64}"}})
            content.append({"type": "text", "text": "CURRENT IMAGE: inspect this generated scene and compare it to the reference when present."})
            content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_b64}"}})
            model = settings.thinking_model
            logger.info("LLM route=thinking model=%s function=qa_character_consistency_with_vision scene=%s attempt=%s", model, scene.scene_number, _attempt)
            response = await client.chat.completions.create(
                model=model,
                messages=[{
                    "role": "user",
                    "content": content,
                }],
                temperature=0.0,
                response_format={"type": "json_object"},
            )
            candidate = _json_from_vision_text(response.choices[0].message.content or "{}")
            missing = sorted(required - set(candidate.keys()))
            if missing:
                last_error = ValueError(f"Character consistency response missing keys: {', '.join(missing)}")
                continue
            data = candidate
            break
        except Exception as exc:
            last_error = exc

    if data is None:
        return {
            "status": "FAIL",
            "scene_number": scene.scene_number,
            "observed_state": {},
            "issues": [_issue("character_consistency_qa_error", f"Character consistency QA failed closed after retries: {last_error}", scene_number=scene.scene_number)],
            "reference_image_path": str(reference_image_path) if reference_image_path else None,
            "compared_to_reference": bool(reference_b64),
        }

    issues = evaluate_happy_prince_character_observation(data, scene.scene_number, required_characters)
    return {
        "status": "FAIL" if issues else "PASS",
        "scene_number": scene.scene_number,
        "observed_state": data,
        "issues": issues,
        "llm_route": "thinking",
        "model_used": settings.thinking_model,
        "reference_image_path": str(reference_image_path) if reference_image_path else None,
        "compared_to_reference": bool(reference_b64),
    }


async def build_character_consistency_qa_report(
    script: Script,
    image_paths: list[Path],
    topic: str = "",
) -> dict[str, Any]:
    """Run character consistency QA. Non-Happy-Prince stories are skipped for now."""
    ruleset = detect_story_ruleset(topic or script.title, script)
    if ruleset != HAPPY_PRINCE_RULESET:
        return {
            "status": "PASS",
            "ruleset": ruleset,
            "skipped": True,
            "reason": "Character consistency QA currently has Happy Prince-specific rules only",
            "results": [],
            "issues": [],
        }

    path_by_scene = {int(path.stem.split("_")[-1]): path for path in image_paths if path.stem.startswith("scene_")}
    reference_scene_number = min(path_by_scene) if path_by_scene else None
    reference_image_path = path_by_scene.get(reference_scene_number) if reference_scene_number is not None else None
    results: list[dict[str, Any]] = []
    for scene in script.scenes:
        image_path = path_by_scene.get(scene.scene_number)
        if not image_path:
            results.append({
                "status": "FAIL",
                "scene_number": scene.scene_number,
                "observed_state": {},
                "issues": [_issue("missing_scene_image", "Scene image missing for character consistency QA", scene_number=scene.scene_number)],
            })
            continue
        final_prompt_path = image_path.with_name(f"{image_path.stem}_final_prompt.txt")
        final_prompt = final_prompt_path.read_text(encoding="utf-8") if final_prompt_path.exists() else None
        character_text = f"{scene.image_prompt or ''} {final_prompt or ''}".lower()
        required_characters: set[str] = set()
        if any(token in character_text for token in ("prince", "prince_statue", "왕자", "동상")):
            required_characters.add("prince")
        if any(token in character_text for token in ("swallow", "제비")):
            required_characters.add("swallow")
        results.append(await qa_character_consistency_with_vision(
            scene,
            image_path,
            script.character_sheet,
            final_prompt,
            reference_image_path=reference_image_path,
            required_characters=required_characters,
        ))

    issues = [issue for result in results for issue in result.get("issues", [])]
    return {
        "status": "FAIL" if issues else "PASS",
        "ruleset": ruleset,
        "results": results,
        "issues": issues,
        "total_scenes": len(script.scenes),
        "reference_scene_number": reference_scene_number,
        "reference_image_path": str(reference_image_path) if reference_image_path else None,
        "reference_comparison_enabled": bool(reference_image_path),
    }
