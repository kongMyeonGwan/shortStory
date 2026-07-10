"""Narrative pacing analysis for director rhythm control."""
from __future__ import annotations

from typing import Any


def _tempo(event_types: set[str], importance_score: int, index: int, total: int) -> str:
    if "heavenly_resolution" in event_types or index == total - 1:
        return "afterglow"
    if "swallow_dies" in event_types or importance_score >= 95:
        return "climax"
    if {"remove_ruby", "remove_left_sapphire", "remove_right_sapphire", "remove_sapphire_sequence", "remove_gold_leaf"} & event_types:
        return "slow"
    if event_types:
        return "build"
    return "static" if index > 0 else "static"


def build_narrative_pacing_report(scene_state_ledger: list[dict[str, Any]], scene_importance_report: dict[str, Any] | None = None, shot_plan_report: dict[str, Any] | None = None, story_blueprint: dict[str, Any] | None = None) -> dict[str, Any]:
    importance = {int(r.get("scene_number", 0)): r for r in (scene_importance_report or {}).get("scene_results", []) if isinstance(r, dict)}
    shots = {int(r.get("scene_number", 0)): r for r in (shot_plan_report or {}).get("scene_results", []) if isinstance(r, dict)}
    scene_results: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    previous_tempo: str | None = None
    repeat_count = 0
    total = len(scene_state_ledger)
    ruleset = (story_blueprint or {}).get("ruleset")
    is_happy_prince = ruleset == "happy_prince"
    # Generic topics: allow longer static/slow stretches (LLM pacing varies)
    static_repeat_threshold = 4 if is_happy_prince else 7
    for index, row in enumerate(scene_state_ledger):
        scene_number = int(row.get("scene_number", 0) or 0)
        event_types = {event.get("type") for event in row.get("events", []) if isinstance(event, dict)}
        imp = int(importance.get(scene_number, {}).get("importance_score", 25) or 25)
        tempo = _tempo(event_types, imp, index, total)
        repeat_count = repeat_count + 1 if tempo == previous_tempo else 1
        pacing_score = 95
        repetition_flags: list[str] = []
        if repeat_count >= static_repeat_threshold and tempo in {"static", "slow"}:
            pacing_score -= 25
            repetition_flags.append("repeated_static_or_slow_tempo")
        shot = shots.get(scene_number, {}).get("planned_shot_type")
        if index > 0 and shot and shot == shots.get(scene_state_ledger[index - 1].get("scene_number"), {}).get("planned_shot_type"):
            pacing_score -= 5
            repetition_flags.append("repeated_shot_type")
        scene_issues: list[dict[str, Any]] = []
        if pacing_score < 75:
            issue = {"status": "FAIL", "scene_number": scene_number, "rule_id": "narrative_pacing_repetition", "reason": "Narrative rhythm repeats too long without escalation", "observed": repetition_flags}
            issues.append(issue)
            scene_issues.append(issue)
        scene_results.append({"scene_number": scene_number, "scene_id": row.get("scene_id", f"scene_{scene_number:02d}"), "tempo_class": tempo, "pacing_score": pacing_score, "repetition_flags": repetition_flags, "suggested_adjustment": "vary shot/emotion or add escalation" if repetition_flags else "maintain rhythm", "status": "FAIL" if scene_issues else "PASS", "issues": scene_issues})
        previous_tempo = tempo
    return {"status": "FAIL" if issues else "PASS", "scene_results": scene_results, "issues": issues, "summary": {"tempo_curve": [r["tempo_class"] for r in scene_results]}}
