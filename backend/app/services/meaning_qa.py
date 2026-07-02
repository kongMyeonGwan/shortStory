"""Story meaning QA for literary state completeness."""
from __future__ import annotations

from typing import Any

from app.models import Script
from app.services.story_continuity import HAPPY_PRINCE_RULESET, detect_story_ruleset


THEME_MINIMUMS = {"sacrifice": 3, "compassion": 3, "charity": 3, "love": 1, "redemption": 2}
REQUIRED_SYMBOLS = {
    "ruby": "sacrifice_beginning",
    "left_sapphire": "deep_sacrifice",
    "right_sapphire": "deep_sacrifice",
    "gold_leaf": "self_giving",
    "swallow": "loyal_love",
    "lead_heart": "true_goodness",
    "heaven": "redemption",
}
REQUIRED_ARCS = {
    "prince_arc": ("generous", "sacrificial", "broken", "redeemed"),
    "swallow_arc": ("loyal", "devoted", "dead", "redeemed"),
}
REQUIRED_CONSEQUENCES = ("ruby_charity", "left_sapphire_charity", "right_sapphire_charity", "gold_leaf_charity")


def _meaning_issue(rule_id: str, reason: str, expected: Any, observed: Any) -> dict[str, Any]:
    return {"status": "FAIL", "rule_id": rule_id, "reason": reason, "expected": expected, "observed": observed}


def build_meaning_qa_report(script: Script, trace: dict[str, Any], theme_drift_report: dict[str, Any] | None = None) -> dict[str, Any]:
    ruleset = trace.get("ruleset") or detect_story_ruleset(script.title, script)
    final_state = trace.get("final_state", {})
    checks: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []

    if ruleset == HAPPY_PRINCE_RULESET:
        theme_state = final_state.get("theme_state", {})
        for theme, minimum in THEME_MINIMUMS.items():
            observed = int(theme_state.get(theme, 0) or 0)
            passed = observed >= minimum
            checks.append({"rule_id": f"meaning_theme_{theme}", "status": "PASS" if passed else "FAIL", "observed": observed, "minimum": minimum})
            if not passed:
                issues.append(_meaning_issue("meaning_qa_failed", f"Core meaning lacks enough {theme}", {theme: minimum}, {theme: observed}))

        consequence_state = final_state.get("consequence_state", {})
        for key in REQUIRED_CONSEQUENCES:
            resolved = consequence_state.get(key, {}).get("resolved") is True
            checks.append({"rule_id": f"meaning_consequence_{key}", "status": "PASS" if resolved else "FAIL"})
            if not resolved:
                issues.append(_meaning_issue("meaning_qa_failed", f"Core meaning requires resolved consequence {key}", {key: "resolved"}, consequence_state.get(key)))

        symbol_state = final_state.get("symbol_state", {})
        for key, meaning in REQUIRED_SYMBOLS.items():
            passed = symbol_state.get(key) == meaning
            checks.append({"rule_id": f"meaning_symbol_{key}", "status": "PASS" if passed else "FAIL"})
            if not passed:
                issues.append(_meaning_issue("meaning_qa_failed", f"Core symbol missing or mismatched: {key}", {key: meaning}, {key: symbol_state.get(key)}))

        arc_state = final_state.get("character_arc_state", {})
        for arc_key, stages in REQUIRED_ARCS.items():
            arc = arc_state.get(arc_key, [])
            missing = [stage for stage in stages if stage not in arc]
            passed = not missing
            checks.append({"rule_id": f"meaning_arc_{arc_key}", "status": "PASS" if passed else "FAIL", "missing": missing})
            if missing:
                issues.append(_meaning_issue("meaning_qa_failed", f"Core character arc incomplete: {arc_key}", {arc_key: list(stages)}, {arc_key: arc}))

        if theme_drift_report and theme_drift_report.get("status") == "FAIL":
            checks.append({"rule_id": "meaning_theme_drift", "status": "FAIL"})
            issues.append(_meaning_issue("meaning_qa_failed", "Theme drift undermines story meaning", {"theme_drift_status": "PASS"}, theme_drift_report.get("issues", [])))

    return {
        "status": "FAIL" if issues else "PASS",
        "ruleset": ruleset,
        "meaning_checks": checks,
        "meaning_issues": issues,
    }
