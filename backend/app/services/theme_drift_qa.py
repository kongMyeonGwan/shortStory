"""Theme drift QA for detecting scenes that contradict established story themes."""
from __future__ import annotations

from typing import Any

from app.models import Script


def _issue(scene_number: int, rule_id: str, reason: str, expected: Any, observed: Any) -> dict[str, Any]:
    return {
        "status": "FAIL",
        "scene_number": scene_number,
        "rule_id": rule_id,
        "reason": reason,
        "expected": expected,
        "observed": observed,
    }


def _has_any(text: str, markers: tuple[str, ...]) -> bool:
    lower = (text or "").lower()
    return any(marker.lower() in lower for marker in markers)


def evaluate_scene_theme_drift(scene_state: dict[str, Any], scene_text: str, scene_number: int) -> list[dict[str, Any]]:
    theme_state = scene_state.get("theme_state", {}) if isinstance(scene_state.get("theme_state"), dict) else {}
    issues: list[dict[str, Any]] = []
    if int(theme_state.get("sacrifice", 0) or 0) >= 3 and _has_any(scene_text, ("selfish", "greedy", "luxury", "self-centered", "탐욕", "사치", "이기적", "자기중심")):
        issues.append(_issue(scene_number, "theme_drift_sacrifice", "Established sacrifice theme was contradicted by selfish/greedy/luxury scene content", {"sacrifice_min": 3}, scene_text))
    if int(theme_state.get("compassion", 0) or 0) >= 2 and _has_any(scene_text, ("cruel", "indifferent", "uncaring", "잔인", "무관심")):
        issues.append(_issue(scene_number, "theme_drift_compassion", "Established compassion theme was contradicted by cruel/indifferent scene content", {"compassion_min": 2}, scene_text))
    if int(theme_state.get("charity", 0) or 0) >= 2 and _has_any(scene_text, ("hoard", "hoarding", "greed", "greedy", "독차지", "탐욕")):
        issues.append(_issue(scene_number, "theme_drift_charity", "Established charity theme was contradicted by greed/hoarding scene content", {"charity_min": 2}, scene_text))
    if int(theme_state.get("love", 0) or 0) >= 1 and _has_any(scene_text, ("emotionally disconnected", "no bond", "unrelated", "cold-hearted", "emotionally cold", "정서적으로 단절", "상관없는")):
        issues.append(_issue(scene_number, "theme_drift_love", "Established love theme was contradicted by emotional disconnection", {"love_min": 1}, scene_text))
    if int(theme_state.get("redemption", 0) or 0) >= 2 and _has_any(scene_text, ("meaningless", "nihilistic", "random ending", "허무", "무의미", "뜬금없는 결말")):
        issues.append(_issue(scene_number, "theme_drift_redemption", "Established redemption theme was contradicted by meaningless/nihilistic ending content", {"redemption_min": 2}, scene_text))
    return issues


def build_theme_drift_qa_report(script: Script, scene_state_ledger: list[dict[str, Any]]) -> dict[str, Any]:
    state_by_scene = {int(row["scene_number"]): row.get("state", {}) for row in scene_state_ledger}
    scene_results: list[dict[str, Any]] = []
    all_issues: list[dict[str, Any]] = []
    for scene in script.scenes:
        scene_text = " ".join([scene.narration or "", scene.image_prompt or ""])
        issues = evaluate_scene_theme_drift(state_by_scene.get(int(scene.scene_number), {}), scene_text, int(scene.scene_number))
        scene_results.append({
            "scene_number": scene.scene_number,
            "status": "FAIL" if issues else "PASS",
            "issues": issues,
        })
        all_issues.extend(issues)
    return {
        "status": "FAIL" if all_issues else "PASS",
        "issues": all_issues,
        "scene_results": scene_results,
        "theme_drift_rules": [
            "established sacrifice must not drift into selfishness/greed/luxury",
            "established compassion must not drift into cruelty/indifference",
            "established charity must not drift into greed/hoarding",
            "established love must not drift into emotional disconnection",
            "established redemption must not drift into meaningless nihilism",
        ],
    }
