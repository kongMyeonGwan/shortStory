"""Callback resolution QA for literary promise/foreshadowing payoff."""
from __future__ import annotations

from typing import Any

from app.models import Script
from app.services.story_continuity import HAPPY_PRINCE_RULESET, detect_story_ruleset


def build_callback_qa_report(script: Script, trace: dict[str, Any]) -> dict[str, Any]:
    ruleset = trace.get("ruleset") or detect_story_ruleset(script.title, script)
    final_state = trace.get("final_state", {})
    callback_state = final_state.get("callback_state", {}) if isinstance(final_state.get("callback_state"), dict) else {}
    checks: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    if ruleset == HAPPY_PRINCE_RULESET and "swallow_will_not_leave" in callback_state:
        callback = callback_state["swallow_will_not_leave"]
        resolved = callback.get("resolved") is True
        checks.append({"rule_id": "callback_resolution_swallow_commitment", "status": "PASS" if resolved else "FAIL", "callback_key": "swallow_will_not_leave"})
        if not resolved:
            issues.append({
                "status": "FAIL",
                "rule_id": "callback_resolution_failed_swallow_commitment",
                "reason": "Swallow promised/staged commitment but did not stay through death or final resolution",
                "expected": {"resolved": True, "expected_resolution": "swallow_stays_until_death"},
                "observed": callback,
            })
    return {"status": "FAIL" if issues else "PASS", "ruleset": ruleset, "callback_checks": checks, "callback_issues": issues}
