"""Scene importance scoring for director candidate planning."""
from __future__ import annotations

from typing import Any


HIGH_IMPORTANCE_EVENTS = {
    "remove_ruby": (100, "transfer", "Ruby sacrifice is a core story beat"),
    "deliver_ruby": (95, "sacrifice", "Ruby delivery pays off the first sacrifice"),
    "remove_left_sapphire": (100, "sacrifice", "Sapphire sacrifice is a core story beat"),
    "remove_right_sapphire": (100, "sacrifice", "Sapphire sacrifice is a core story beat"),
    "remove_sapphire_sequence": (100, "sacrifice", "Sapphire sacrifice is a core story beat"),
    "deliver_left_sapphire": (95, "sacrifice", "Sapphire delivery pays off sacrifice"),
    "deliver_right_sapphire": (95, "sacrifice", "Sapphire delivery pays off sacrifice"),
    "remove_gold_leaf": (90, "sacrifice", "Gold leaf stripping changes the prince visually and symbolically"),
    "swallow_dies": (100, "death", "Swallow death is a climax beat"),
    "lead_heart_remains": (95, "reveal", "Lead heart reveals the core symbol"),
    "heavenly_resolution": (100, "resolution", "Heavenly resolution completes the meaning"),
}


def _stars(score: int) -> int:
    if score >= 90:
        return 5
    if score >= 75:
        return 4
    if score >= 55:
        return 3
    if score >= 35:
        return 2
    return 1


def _candidate_count(star_rating: int) -> int:
    return 5 if star_rating >= 5 else 4 if star_rating == 4 else 3 if star_rating == 3 else 1


def build_scene_importance_report(scene_state_ledger: list[dict[str, Any]]) -> dict[str, Any]:
    scene_results: list[dict[str, Any]] = []
    for index, row in enumerate(scene_state_ledger):
        scene_number = int(row.get("scene_number", index + 1) or index + 1)
        events = row.get("events", []) or []
        event_types = [event.get("type") for event in events if isinstance(event, dict)]
        score = 25
        beat_type = "setup" if index == 0 else "bridge"
        reasons: list[str] = []
        for event_type in event_types:
            if event_type in HIGH_IMPORTANCE_EVENTS:
                event_score, event_beat, reason = HIGH_IMPORTANCE_EVENTS[event_type]
                if event_score > score:
                    score = event_score
                    beat_type = event_beat
                reasons.append(reason)
            elif str(event_type).startswith("object_transfer"):
                score = max(score, 75)
                beat_type = "transfer"
                reasons.append("Important object transfer")
            elif str(event_type).startswith("object_remove"):
                score = max(score, 70)
                beat_type = "sacrifice"
                reasons.append("Important object removal")
        state = row.get("state", {})
        if state.get("callback_state") or state.get("consequence_state"):
            score = max(score, 60)
            reasons.append("Callback/consequence state is active")
        if index == len(scene_state_ledger) - 1:
            score = max(score, 80)
            beat_type = "resolution" if beat_type == "bridge" else beat_type
            reasons.append("Final scene carries resolution weight")
        star_rating = _stars(score)
        scene_results.append({
            "scene_number": scene_number,
            "scene_id": row.get("scene_id", f"scene_{scene_number:02d}"),
            "importance_score": score,
            "star_rating": star_rating,
            "stars": "★" * star_rating,
            "beat_type": beat_type,
            "candidate_count_hint": _candidate_count(star_rating),
            "reason": "; ".join(dict.fromkeys(reasons)) or "Context or setup scene",
            "event_types": event_types,
        })
    return {
        "status": "PASS",
        "scene_results": scene_results,
        "issues": [],
        "summary": {"total_scenes": len(scene_results), "five_star_scenes": [r["scene_number"] for r in scene_results if r["star_rating"] == 5]},
    }
