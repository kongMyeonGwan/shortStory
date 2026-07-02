"""Visual style drift QA for cross-scene consistency."""
from __future__ import annotations

from typing import Any


STYLE_RULES = [
    "style_drift_detected",
    "lighting_style_drift",
    "texture_style_drift",
    "color_grading_drift",
]

STYLE_GROUPS = {
    "painterly": ("painterly", "storybook", "illustration", "painted", "동화", "회화"),
    "watercolor": ("watercolor", "수채화"),
    "anime": ("anime", "애니", "manga"),
    "photoreal": ("photo", "photoreal", "realistic", "실사"),
    "three_d": ("3d", "pixar", "cgi", "render"),
}


def _issue(scene_number: int, rule_id: str, reason: str, expected: Any, observed: Any) -> dict[str, Any]:
    return {"status": "FAIL", "scene_number": scene_number, "rule_id": rule_id, "reason": reason, "expected": expected, "observed": observed}


def _normalize(value: Any) -> str | None:
    text = str(value or "").lower().strip()
    if not text:
        return None
    for group, markers in STYLE_GROUPS.items():
        if any(marker in text for marker in markers):
            return group
    return text.split(",")[0].strip() or None


def _vision_results(image_vision_qa_report: dict[str, Any]) -> list[dict[str, Any]]:
    return [result for result in image_vision_qa_report.get("results", []) if isinstance(result, dict)]


def evaluate_visual_style_drift(baseline: dict[str, Any], observed: dict[str, Any], scene_number: int) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    comparisons = [
        ("render_style", "render_style_observed", "style_drift_detected"),
        ("lighting_style", "lighting_style_observed", "lighting_style_drift"),
        ("texture_style", "texture_style_observed", "texture_style_drift"),
        ("color_palette", "color_grading_observed", "color_grading_drift"),
    ]
    for expected_key, observed_key, rule_id in comparisons:
        expected = _normalize(baseline.get(expected_key))
        got = _normalize(observed.get(observed_key))
        if expected and got and expected not in {"consistent", "consistent_storybook"} and got != expected:
            issues.append(_issue(scene_number, rule_id, f"Visual style drift detected for {expected_key}", {expected_key: expected}, {observed_key: got}))
    return issues


def build_visual_style_drift_report(image_vision_qa_report: dict[str, Any], visual_style_timeline: dict[str, Any] | None = None, visual_style: str | None = None) -> dict[str, Any]:
    baseline = (visual_style_timeline or {}).get("global_style_signature", {})
    if visual_style:
        baseline = {**baseline, "render_style": visual_style}
    results = _vision_results(image_vision_qa_report)
    if not baseline.get("render_style"):
        for result in results:
            observed = result.get("observed_state", {})
            if observed.get("render_style_observed"):
                baseline = {"render_style": observed.get("render_style_observed"), "color_palette": observed.get("color_grading_observed", "consistent"), "brush_style": observed.get("brush_style_observed", "consistent"), "lighting_style": observed.get("lighting_style_observed", "consistent"), "texture_style": observed.get("texture_style_observed", "consistent")}
                break
    baseline = baseline or {"render_style": "consistent"}
    scene_results: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    for result in results:
        scene_number = int(result.get("scene_number", 0))
        scene_issues = evaluate_visual_style_drift(baseline, result.get("observed_state", {}), scene_number)
        scene_results.append({"scene_number": scene_number, "status": "FAIL" if scene_issues else "PASS", "issues": scene_issues})
        issues.extend(scene_issues)
    return {"status": "FAIL" if issues else "PASS", "style_rules": STYLE_RULES, "baseline_style_signature": baseline, "scene_results": scene_results, "issues": issues}
