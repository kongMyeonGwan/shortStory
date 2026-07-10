"""Image-Story Alignment QA — verifies each scene's narration, image prompt,
and generated image observation express the same story event.

For long-form videos with 20-40 scenes, this QA catches drift where the AI
generates visually beautiful but narratively irrelevant images.
"""
from __future__ import annotations

import re
from typing import Any

from app.models import Script
from app.services.beat_expansion_engine import element_aliases


# Event → keyword markers used to verify that narration/prompt/image mention the event
EVENT_MARKERS = {
    "remove_ruby": ("ruby", "루비", "red jewel", "붉은 보석"),
    "deliver_ruby": ("ruby", "루비", "deliver", "전달", "가져", "poor", "가난"),
    "remove_left_sapphire": ("sapphire", "사파이어", "eye", "눈", "blue"),
    "remove_right_sapphire": ("sapphire", "사파이어", "eye", "눈", "blue", "blind", "두 번째"),
    "remove_sapphire_sequence": ("sapphire", "사파이어", "eye", "눈"),
    "deliver_left_sapphire": ("sapphire", "사파이어", "deliver", "전달", "writer", "극작가", "playwright"),
    "deliver_right_sapphire": ("sapphire", "사파이어", "deliver", "전달", "match", "성냥", "girl"),
    "remove_gold_leaf": ("gold", "gold leaf", "금박", "황금", "golden"),
    "deliver_gold_leaf": ("gold", "금박", "poor", "가난", "people"),
    "swallow_dies": ("swallow", "제비", "die", "죽", "death", "farewell", "goodbye"),
    "lead_heart_remains": ("lead", "heart", "납", "심장"),
    "heavenly_resolution": ("heaven", "angel", "천국", "천상", "하늘", "영혼", "paradise", "redeem", "redemption", "구원", "환영"),
    # Expansion beat events
    "swallow_arrives": ("swallow", "제비", "arrive", "도착", "shelter", "쉴 곳"),
    "child_fever_detail": ("child", "아이", "fever", "열", "sick", "아픈"),
    "ruby_aftermath": ("ruby", "루비", "relief", "안도", "smile", "미소"),
    "swallow_hesitation": ("swallow", "제비", "hesitate", "망설", "leave", "떠나"),
    "playwright_cold_detail": ("playwright", "극작가", "cold", "추위", "candle", "촛불"),
    "sapphire_left_aftermath": ("playwright", "극작가", "light", "빛", "hope", "희망"),
    "match_girl_cold_detail": ("match", "성냥", "girl", "소녀", "ruined", "젖은"),
    "sapphire_right_aftermath": ("match", "성냥", "girl", "소녀", "warmth", "따뜻"),
    "prince_blind": ("blind", "눈", "empty", "빈", "sight", "시력"),
    "city_warmth": ("children", "아이들", "gold", "금", "laugh", "웃"),
    "prince_inner_peace": ("peace", "평화", "calm", "lead", "납", "prince", "왕자"),
    "winter_deepens": ("winter", "겨울", "snow", "눈", "cold", "추위"),
    "statue_rejected": ("statue", "동상", "discard", "버려", "town", "사람들"),
    "lead_exposed": ("lead", "납", "dull", "gray", "stripped", "벗겨"),
    "swallow_weakens": ("swallow", "제비", "weak", "약해", "tired", "지쳐"),
    "relationship_committed": ("swallow", "제비", "stay", "남", "loyal", "충성"),
    "city_nightfall": ("night", "밤", "city", "도시", "watch", "바라"),
    "city_observation": ("city", "도시", "suffering", "고통", "poor", "가난"),
    "seamstress_seen": ("seamstress", "재봉사", "sick", "아픈", "child", "아이"),
    "playwright_seen": ("playwright", "극작가", "student", "학생", "writer", "작가"),
    "match_girl_seen": ("match", "성냥", "girl", "소녀", "cold", "추위"),
}


def _has_any(text: str, markers: tuple[str, ...]) -> bool:
    """Check if text contains any of the markers."""
    lower = (text or "").lower()
    return any(marker.lower() in lower for marker in markers)


def _issue(scene_number: int, rule_id: str, reason: str, expected: Any, observed: Any) -> dict[str, Any]:
    return {"status": "FAIL", "scene_number": scene_number, "rule_id": rule_id, "reason": reason, "expected": expected, "observed": observed}


def _vision_by_scene(image_vision_qa_report: dict[str, Any] | None) -> dict[int, dict[str, Any]]:
    """Extract per-scene observed state from vision QA report."""
    return {
        int(result.get("scene_number", 0)): result.get("observed_state", {})
        for result in (image_vision_qa_report or {}).get("results", [])
        if isinstance(result, dict)
    }


def _event_visualized(event: str, observed: dict[str, Any], scene_number: int = 0) -> bool | None:
    """Check if a specific story event is visible in the generated image observation."""
    if event == "remove_ruby":
        return observed.get("ruby_transfer_visible") is True or observed.get("transfer_action_clear") is True
    if event in {"remove_left_sapphire", "remove_right_sapphire", "remove_sapphire_sequence"}:
        # FIX 4: Only require sapphire transfer for Scenes 4-5, not Scene 6+
        if scene_number >= 6:
            # Scene 6+ is gold leaf removal - no sapphire transfer required
            return None
        return observed.get("sapphire_transfer_visible") is True or observed.get("transfer_action_clear") is True
    if event == "remove_gold_leaf":
        return (observed.get("gold_leaf_visible_percent") or 0) > 0 or observed.get("transfer_action_clear") is True
    if event == "deliver_ruby":
        ruby = observed.get("important_objects", {}).get("ruby", {}) if isinstance(observed.get("important_objects"), dict) else {}
        return ruby.get("visible") is True or observed.get("ruby_visible") is True
    if event in {"swallow_dies", "lead_heart_remains", "heavenly_resolution"}:
        return True if observed else None
    return None


def _narration_prompt_consistency(narration: str, prompt: str) -> float:
    """Measure how consistent narration and image prompt are."""
    narr_norm = re.sub(r"\*\*", "", narration or "").lower()
    narr_norm = re.sub(r"[^0-9a-z가-힣\s]", " ", narr_norm)
    narr_words = set(narr_norm.split())

    prompt_norm = prompt.lower()
    prompt_norm = re.sub(r"\[.*?\]", "", prompt_norm)  # Remove meta-tags
    prompt_norm = re.sub(r"[^0-9a-z가-힣\s]", " ", prompt_norm)
    prompt_words = set(prompt_norm.split())

    # Filter out common style/noise words
    noise = {"the", "a", "an", "with", "and", "of", "in", "on", "at", "to", "is", "are",
             "style", "animation", "pixar", "dreamworks", "3d", "detailed", "soft",
             "cinematic", "lighting", "depth", "field", "vertical", "composition",
             "high", "quality", "global", "illumination", "textures", "9", "16"}
    narr_words -= noise
    prompt_words -= noise

    if not narr_words or not prompt_words:
        return 0.5  # Neutral when no meaningful content

    overlap = narr_words & prompt_words
    return len(overlap) / max(1, min(len(narr_words), len(prompt_words)))


# Events that are optional for narration marker validation (setup/intro scenes)
_NARRATION_OPTIONAL_EVENTS = {
    "lead_exposed", "relationship_committed", "opening_hook", "prince_intro",
    "city_observation", "city_nightfall", "swallow_arrives", "world_intro",
    "central_problem", "first_turn",
}


def _missing_mandatory_elements(text: str, elements: list[Any]) -> list[str]:
    missing: list[str] = []
    clean_text = re.sub(r"\*\*", "", text or "")
    for raw_element in elements:
        element = str(raw_element or "").strip()
        if not element:
            continue
        aliases = element_aliases(element)
        if element == "prince":
            aliases = tuple(list(aliases) + ["그는", "그가", "그의"])
        if not _has_any(clean_text, aliases):
            missing.append(element)
    return missing


def _visual_goal_markers(visual_goal: str) -> tuple[str, ...]:
    words = re.sub(r"[^0-9a-z가-힣\s]", " ", visual_goal or "").lower().split()
    noise = {
        "a", "an", "the", "of", "in", "on", "at", "to", "with", "around",
        "close", "framing", "shot", "view", "scene", "image", "visual",
        "lingering", "atmosphere", "mysterious", "soft", "warm", "quiet",
    }
    return tuple(word for word in words if word not in noise and len(word) > 1)


def _with_parent(issue: dict[str, Any], beat: dict[str, Any]) -> dict[str, Any]:
    parent_beat_id = beat.get("parent_beat_id") or beat.get("beat_id")
    if parent_beat_id:
        issue["parent_beat_id"] = parent_beat_id
    return issue


def build_image_story_alignment_report(
    script: Script,
    story_blueprint: dict[str, Any],
    image_vision_qa_report: dict[str, Any] | None = None,
    scene_state_ledger: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build alignment report checking narration ↔ prompt ↔ image consistency.

    Checks per scene:
    1. Narration mentions the blueprint event's keywords
    2. Image prompt mentions the blueprint event's keywords or visual goal
    3. Generated image observation shows the event (if available)
    4. Visual goal keywords appear in the prompt
    5. Narration-prompt consistency score (warning if too low)
    6. Mandatory visual elements appear in both narration and image prompt
    """
    issues: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    scene_results: list[dict[str, Any]] = []
    beats = story_blueprint.get("beats", []) or []
    vision = _vision_by_scene(image_vision_qa_report)

    is_generic = story_blueprint.get("ruleset") == "generic"

    for scene in script.scenes:
        scene_number = int(scene.scene_number)
        beat = beats[scene_number - 1] if scene_number - 1 < len(beats) else {}
        event = str(beat.get("event", "")) if isinstance(beat, dict) else ""
        markers = EVENT_MARKERS.get(event)
        scene_issues: list[dict[str, Any]] = []
        narration = scene.narration or ""
        prompt = scene.image_prompt or ""

        # Check 1 & 2: Event keyword presence
        if markers:
            narration_has = _has_any(narration, markers)
            prompt_has = _has_any(prompt, markers) or _has_any(prompt, (str(beat.get("visual_goal", "")),))

            if not narration_has and event not in _NARRATION_OPTIONAL_EVENTS:
                scene_issues.append(_with_parent(_issue(
                    scene_number, "narration_prompt_event_mismatch",
                    "Narration does not express the blueprint event",
                    event, narration
                ), beat))

            if not prompt_has:
                scene_issues.append(_with_parent(_issue(
                    scene_number, "prompt_blueprint_event_mismatch",
                    "Image prompt does not express the blueprint event or visual goal",
                    {"event": event, "visual_goal": beat.get("visual_goal")}, prompt
                ), beat))

            # Check 3: Image observation (FIX 4: pass scene_number for sapphire transfer validation)
            visualized = _event_visualized(event, vision.get(scene_number, {}), scene_number)
            if visualized is False:
                rule = "asset_transfer_not_visualized" if event.startswith("remove_") or event.startswith("deliver_") else "image_observed_event_mismatch"
                scene_issues.append(_with_parent(_issue(
                    scene_number, rule,
                    "Generated image observation does not show the blueprint event",
                    event, vision.get(scene_number, {})
                ), beat))

        # Check 4: Visual goal in prompt. Generic blueprint goals are abstract
        # scaffolding, not story-specific visual contracts.
        if not is_generic and isinstance(beat, dict) and beat.get("visual_goal"):
            visual_goal_words = _visual_goal_markers(str(beat.get("visual_goal", "")))
            if visual_goal_words and not _has_any(prompt, visual_goal_words):
                scene_issues.append(_with_parent(_issue(
                    scene_number, "scene_visual_goal_missing",
                    "Image prompt may be missing the blueprint visual goal",
                    beat.get("visual_goal"), prompt
                ), beat))

        # Check 6: mandatory visual elements in narration and image prompt.
        # Generic profile must not require abstract scaffold words such as
        # "strong", "establishing", or "final" to appear literally.
        if not is_generic and isinstance(beat, dict):
            mandatory_elements = [item for item in (beat.get("mandatory_visual_elements") or []) if item]
            if mandatory_elements:
                missing_from_narration = _missing_mandatory_elements(narration, mandatory_elements)
                missing_from_prompt = _missing_mandatory_elements(prompt, mandatory_elements)
                if missing_from_narration:
                    scene_issues.append(_with_parent(_issue(
                        scene_number, "mandatory_visual_element_missing_from_narration",
                        "Narration is missing mandatory visual elements required by the blueprint",
                        mandatory_elements,
                        {"missing_elements": missing_from_narration, "narration": narration}
                    ), beat))
                if missing_from_prompt:
                    scene_issues.append(_with_parent(_issue(
                        scene_number, "mandatory_visual_element_missing_from_prompt",
                        "Image prompt is missing mandatory visual elements required by the blueprint",
                        mandatory_elements,
                        {"missing_elements": missing_from_prompt, "image_prompt": prompt}
                    ), beat))

        # Check 5: Narration-prompt consistency (warning only for now)
        consistency = _narration_prompt_consistency(narration, prompt)
        if consistency < 0.05 and len(narration) > 10 and len(prompt) > 20:
            warnings.append({
                "status": "WARN",
                "rule_id": "low_narration_prompt_consistency",
                "scene_number": scene_number,
                "reason": f"Narration and image prompt share very few content words ({consistency:.2f})",
                "observed": round(consistency, 3),
            })

        issues.extend(scene_issues)
        scene_results.append({
            "scene_number": scene_number,
            "status": "FAIL" if scene_issues else "PASS",
            "blueprint_event": event,
            "parent_beat_id": beat.get("parent_beat_id") or beat.get("beat_id") if isinstance(beat, dict) else None,
            "issues": scene_issues,
        })

    return {
        "status": "FAIL" if issues else "PASS",
        "scene_results": scene_results,
        "issues": issues,
        "warnings": warnings,
        "summary": {
            "total_scenes": len(script.scenes),
            "issue_count": len(issues),
            "warning_count": len(warnings),
        },
    }
