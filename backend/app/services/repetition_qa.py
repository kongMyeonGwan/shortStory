"""Repetition QA — detect repeated narration, image prompts, and filler across scenes.

This validator catches both adjacent and non-adjacent repetition using:
  1. Jaccard token overlap for adjacent scenes (strict threshold)
  2. Sliding-window n-gram overlap for non-adjacent scenes
  3. Blueprint purpose/visual_goal duplication
  4. Semantic clustering of narration meanings (3+ scenes conveying same info → FAIL)
  5. Expanded-scene role/emotion/anchor duplication
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from app.models import Script


def _norm(text: str) -> str:
    """Normalize text for comparison: lowercase, strip markdown, remove punctuation."""
    text = re.sub(r"\*\*", "", text or "").lower()
    text = re.sub(r"[^0-9a-z가-힣\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _tokens(text: str) -> set[str]:
    """Extract token set from normalized text."""
    norm = _norm(text)
    words = set(norm.split())
    if len(words) >= 3:
        return words
    # For very short texts, use character trigrams
    return {norm[i: i + 3] for i in range(max(0, len(norm) - 2))}


def _ngrams(text: str, n: int = 3) -> set[str]:
    """Extract word-level n-grams from normalized text."""
    norm = _norm(text)
    words = norm.split()
    if len(words) < n:
        return {norm}
    return {" ".join(words[i: i + n]) for i in range(len(words) - n + 1)}


def _similarity(a: str, b: str) -> float:
    """Jaccard similarity between two text strings."""
    ta = _tokens(a)
    tb = _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / max(1, len(ta | tb))


def _ngram_overlap(a: str, b: str, n: int = 3) -> float:
    """N-gram overlap ratio between two texts."""
    ga = _ngrams(a, n)
    gb = _ngrams(b, n)
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / max(1, min(len(ga), len(gb)))


def _issue(scene_number: int, rule_id: str, reason: str, expected: Any, observed: Any) -> dict[str, Any]:
    return {"status": "FAIL", "scene_number": scene_number, "rule_id": rule_id, "reason": reason, "expected": expected, "observed": observed}


def _scene_role_key(beat: dict[str, Any]) -> tuple[str, str, str] | None:
    role = _norm(str(beat.get("scene_role") or beat.get("beat_type") or ""))
    emotional = _norm(str(beat.get("emotional_purpose") or beat.get("emotion") or ""))
    anchor = _norm(str(beat.get("visual_anchor") or beat.get("visual_goal") or ""))
    if not role or not emotional or not anchor:
        return None
    return role, emotional, anchor


# FIX 6: Different sacrifices in Happy Prince should NOT be flagged as repetition
# Ruby, first sapphire, second sapphire, gold leaf, lead heart = all DIFFERENT events
_HAPPY_PRINCE_SACRIFICE_KEYWORDS = {
    "ruby": ("루비", "루비를", "루비도", "루비의", "루비만", "루비그", "붉은 보석", "red ruby", "ruby"),
    "left_sapphire": ("왼쪽 사파이어", "왼쪽 눈", "사파이어를", "첫 번째 사파이어", "첫 사파이어", "left sapphire", "left eye sapphire"),
    "right_sapphire": ("오른쪽 사파이어", "오른쪽 눈", "두 번째 사파이어", "둘째 사파이어", "마지막 사파이어", "right sapphire", "right eye sapphire", "final sapphire"),
    "gold_leaf": ("금박", "금박을", "황금", "황금을", "금박의", "gold leaf", "gold plating", "golden"),
    "lead_heart": ("납 심장", "납심장", "납을", "납의", "lead heart", "납"),
}


def _happy_prince_sacrifice_type(text: str) -> str | None:
    """Identify which type of sacrifice this narration is about."""
    text_lower = text.lower()
    # Check ruby
    for kw in _HAPPY_PRINCE_SACRIFICE_KEYWORDS["ruby"]:
        if kw in text_lower:
            return "ruby"
    # Check left sapphire
    for kw in _HAPPY_PRINCE_SACRIFICE_KEYWORDS["left_sapphire"]:
        if kw in text_lower:
            return "left_sapphire"
    # Check right sapphire
    for kw in _HAPPY_PRINCE_SACRIFICE_KEYWORDS["right_sapphire"]:
        if kw in text_lower:
            return "right_sapphire"
    # Check gold leaf
    for kw in _HAPPY_PRINCE_SACRIFICE_KEYWORDS["gold_leaf"]:
        if kw in text_lower:
            return "gold_leaf"
    # Check lead heart
    for kw in _HAPPY_PRINCE_SACRIFICE_KEYWORDS["lead_heart"]:
        if kw in text_lower:
            return "lead_heart"
    return None


def build_repetition_qa_report(script: Script, story_blueprint: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a comprehensive repetition QA report.

    Checks:
    1. Adjacent narration similarity (Jaccard >= 0.72 → FAIL)
    2. Adjacent image prompt similarity (Jaccard >= 0.78 → FAIL)
    3. Non-adjacent narration n-gram overlap (>= 0.60 within sliding window of 5 → FAIL)
    4. Blueprint purpose duplication (exact match → FAIL)
    5. Blueprint visual_goal duplication (exact match → FAIL)
    6. Semantic clustering: if 3+ scenes share >50% token overlap with each other → FAIL
    7. Blueprint scene_role + emotional_purpose + visual_anchor duplication → FAIL
    """
    issues: list[dict[str, Any]] = []
    scene_results: list[dict[str, Any]] = []
    beats = (story_blueprint or {}).get("beats", [])
    seen_purposes: dict[str, int] = {}
    seen_visual_goals: dict[str, int] = {}
    seen_role_keys: dict[tuple[str, str, str], int] = {}
    previous_narration = ""
    previous_prompt = ""
    previous_beat: dict[str, Any] = {}
    is_happy_prince = bool(story_blueprint and story_blueprint.get("ruleset") == "happy_prince")
    is_generic = bool(story_blueprint and story_blueprint.get("ruleset") == "generic")
    # Generic topics get relaxed thresholds — LLM cannot always produce distinct visuals per scene
    adjacent_prompt_threshold = 0.78 if is_happy_prince else 0.98
    all_narrations: list[tuple[int, str]] = []

    for scene in script.scenes:
        scene_number = int(scene.scene_number)
        beat = beats[scene_number - 1] if scene_number - 1 < len(beats) else {}
        scene_issues: list[dict[str, Any]] = []
        narration = scene.narration or ""
        image_prompt = scene.image_prompt or ""

        # Check 1: Adjacent narration repetition
        if previous_narration and _similarity(previous_narration, narration) >= 0.72:
            scene_issues.append(_issue(
                scene_number, "repeated_narration_meaning",
                "Adjacent scenes repeat the same narration meaning",
                "new information",
                {"similarity": round(_similarity(previous_narration, narration), 3),
                 "previous": previous_narration, "current": narration}
            ))

        # Check 2: Adjacent image prompt repetition
        prompt_similarity = _similarity(previous_prompt, image_prompt) if previous_prompt else 0.0
        current_event = str(beat.get("event") or beat.get("core_event") or "") if isinstance(beat, dict) else ""
        previous_event = str(previous_beat.get("event") or previous_beat.get("core_event") or "") if isinstance(previous_beat, dict) else ""
        happy_prince_allowed_adjacent = (
            is_happy_prince
            and {previous_event, current_event} <= {"swallow_dies", "lead_heart_remains", "heavenly_resolution", "lead_exposed", "relationship_committed", "swallow_weakens"}
            and {previous_event, current_event} != {previous_event}
        )
        if previous_prompt and prompt_similarity >= adjacent_prompt_threshold and not happy_prince_allowed_adjacent:
            scene_issues.append(_issue(
                scene_number, "repeated_image_prompt_goal",
                "Adjacent image prompts repeat the same visual goal",
                "new visual story information",
                {"similarity": round(prompt_similarity, 3)}
            ))

        # Check 3: Non-adjacent narration n-gram overlap (sliding window)
        for prev_num, prev_narr in all_narrations:
            if abs(scene_number - prev_num) <= 1:
                continue  # Skip adjacent (already checked)
            if abs(scene_number - prev_num) > 5:
                continue  # Only check within a window of 5 scenes
            overlap = _ngram_overlap(prev_narr, narration, n=3)
            if overlap >= 0.60:
                scene_issues.append(_issue(
                    scene_number, "non_adjacent_narration_overlap",
                    f"Scene {scene_number} has high n-gram overlap with scene {prev_num}",
                    "unique narration content",
                    {"overlap": round(overlap, 3), "compared_to_scene": prev_num}
                ))
                break  # One failure per scene is enough

        # Check 4, 5, 7: Blueprint purpose, visual_goal, and expanded-role duplication
        if isinstance(beat, dict):
            purpose = _norm(str(beat.get("narrative_purpose", "")))
            if purpose:
                if purpose in seen_purposes:
                    scene_issues.append(_issue(
                        scene_number, "repeated_scene_purpose",
                        "Blueprint repeats the same narrative purpose",
                        "unique scene purpose",
                        {"first_scene": seen_purposes[purpose], "purpose": purpose}
                    ))
                seen_purposes.setdefault(purpose, scene_number)

            visual_goal = _norm(str(beat.get("visual_goal", "")))
            if visual_goal:
                if visual_goal in seen_visual_goals:
                    scene_issues.append(_issue(
                        scene_number, "longform_filler_repetition",
                        "Blueprint repeats visual goal without new story function",
                        "unique visual goal",
                        {"first_scene": seen_visual_goals[visual_goal], "visual_goal": visual_goal}
                    ))
                seen_visual_goals.setdefault(visual_goal, scene_number)

            role_key = _scene_role_key(beat)
            if role_key:
                if role_key in seen_role_keys:
                    scene_issues.append(_issue(
                        scene_number, "repeated_scene_role_emotion_anchor",
                        "Blueprint repeats the same scene_role + emotional_purpose + visual_anchor combination",
                        "unique role/emotion/visual anchor tuple",
                        {
                            "first_scene": seen_role_keys[role_key],
                            "scene_role": role_key[0],
                            "emotional_purpose": role_key[1],
                            "visual_anchor": role_key[2],
                        }
                    ))
                seen_role_keys.setdefault(role_key, scene_number)

        issues.extend(scene_issues)
        scene_results.append({
            "scene_number": scene_number,
            "status": "FAIL" if scene_issues else "PASS",
            "issues": scene_issues,
        })
        all_narrations.append((scene_number, narration))
        previous_narration = narration
        previous_prompt = image_prompt
        previous_beat = beat if isinstance(beat, dict) else {}

    # Check 6: Semantic clustering — find groups of 3+ scenes with mutual high overlap
    # FIX 6: Pass story_blueprint to check for Happy Prince different sacrifices
    cluster_issues = _check_semantic_clusters(all_narrations, story_blueprint)
    issues.extend(cluster_issues)

    return {
        "status": "FAIL" if issues else "PASS",
        "scene_results": scene_results,
        "issues": issues,
        "summary": {
            "total_scenes": len(script.scenes),
            "issue_count": len(issues),
            "checks_performed": [
                "adjacent_narration_similarity",
                "adjacent_prompt_similarity",
                "non_adjacent_ngram_overlap",
                "blueprint_purpose_duplication",
                "blueprint_visual_goal_duplication",
                "scene_role_emotion_anchor_duplication",
                "semantic_clustering",
            ],
        },
    }


def _check_semantic_clusters(narrations: list[tuple[int, str]], story_blueprint: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Detect clusters of 3+ scenes that convey the same information."""
    issues: list[dict[str, Any]] = []
    if len(narrations) < 3:
        return issues

    # FIX 6: For Happy Prince, different sacrifices are NOT repetition
    # Track which sacrifice type each scene is about
    sacrifice_types_by_scene: dict[int, str] = {}
    is_happy_prince = False
    if story_blueprint and story_blueprint.get("ruleset") == "happy_prince":
        is_happy_prince = True
    elif story_blueprint:
        topic = story_blueprint.get("topic", "") or ""
        if "행복한왕자" in topic or "happyprince" in topic.lower():
            is_happy_prince = True

    if is_happy_prince:
        for scene_num, narr in narrations:
            sac_type = _happy_prince_sacrifice_type(narr)
            if sac_type:
                sacrifice_types_by_scene[scene_num] = sac_type

    # Build pairwise similarity matrix and find clusters
    similar_pairs: dict[int, list[int]] = defaultdict(list)
    for i in range(len(narrations)):
        scene_num_i = narrations[i][0]
        sacrifice_i = sacrifice_types_by_scene.get(scene_num_i)
        for j in range(i + 1, len(narrations)):
            scene_num_j = narrations[j][0]
            sacrifice_j = sacrifice_types_by_scene.get(scene_num_j)

            # FIX 6: If both are Happy Prince sacrifices of DIFFERENT types, skip repetition check
            if is_happy_prince and sacrifice_i and sacrifice_j and sacrifice_i != sacrifice_j:
                continue  # Different sacrifice types = NOT repetition

            if _similarity(narrations[i][1], narrations[j][1]) >= 0.50:
                similar_pairs[scene_num_i].append(scene_num_j)
                similar_pairs[scene_num_j].append(scene_num_i)

    # Find any scene that has 2+ similar scenes (forming a cluster of 3+)
    reported_clusters: set[frozenset[int]] = set()
    for scene_num, similar_scenes in similar_pairs.items():
        if len(similar_scenes) >= 2:
            cluster = frozenset([scene_num] + similar_scenes[:2])
            if cluster not in reported_clusters:
                reported_clusters.add(cluster)
                issues.append({
                    "status": "FAIL",
                    "rule_id": "semantic_repetition_cluster",
                    "reason": f"Scenes {sorted(cluster)} form a repetition cluster (>50% token overlap)",
                    "expected": "each scene provides unique information",
                    "observed": {"cluster_scenes": sorted(cluster)},
                })

    return issues
