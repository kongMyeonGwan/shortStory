"""Emotion flow QA for literary character emotion progression."""
from __future__ import annotations

from typing import Any

from app.models import Script
from app.services.story_continuity import HAPPY_PRINCE_RULESET, detect_story_ruleset


def _history_emotions(character_state: dict[str, Any], character_id: str) -> set[str]:
    character = character_state.get(character_id, {}) if isinstance(character_state, dict) else {}
    history = character.get("emotion_history", []) if isinstance(character, dict) else []
    emotions = {entry.get("emotion") for entry in history if isinstance(entry, dict)}
    current = character.get("emotion") if isinstance(character, dict) else None
    if current:
        emotions.add(current)
    return {str(emotion) for emotion in emotions if emotion}


def build_emotion_qa_report(script: Script, trace: dict[str, Any]) -> dict[str, Any]:
    ruleset = trace.get("ruleset") or detect_story_ruleset(script.title, script)
    final_character_state = trace.get("final_state", {}).get("character_state", {})
    checks: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    if ruleset == HAPPY_PRINCE_RULESET:
        prince = _history_emotions(final_character_state, "prince")
        swallow = _history_emotions(final_character_state, "swallow")
        prince_ok = bool({"sorrowful", "redeemed"} & prince)
        swallow_ok = "loyal" in swallow and bool({"dead", "redeemed"} & swallow)
        checks.append({"rule_id": "emotion_flow_prince", "status": "PASS" if prince_ok else "FAIL", "observed": sorted(prince)})
        checks.append({"rule_id": "emotion_flow_swallow", "status": "PASS" if swallow_ok else "FAIL", "observed": sorted(swallow)})
        if not prince_ok:
            issues.append({"status": "FAIL", "rule_id": "emotion_qa_failed_prince_flow", "reason": "Prince emotion flow lacks sorrow/redemption progression", "observed": sorted(prince)})
        if not swallow_ok:
            issues.append({"status": "FAIL", "rule_id": "emotion_qa_failed_swallow_flow", "reason": "Swallow emotion flow lacks loyalty through death/redemption", "observed": sorted(swallow)})
    return {"status": "FAIL" if issues else "PASS", "ruleset": ruleset, "emotion_checks": checks, "emotion_issues": issues}
