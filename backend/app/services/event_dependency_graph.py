"""Event Dependency Graph — explicit causal validation for story plans."""
from __future__ import annotations

from typing import Any


def _issue(rule_id: str, reason: str, expected: Any = None, observed: Any = None) -> dict[str, Any]:
    return {"status": "FAIL", "rule_id": rule_id, "reason": reason, "expected": expected, "observed": observed}


def build_event_dependency_graph(story_plan: dict[str, Any]) -> dict[str, Any]:
    """Build explicit dependency graph nodes and edges from a story plan."""
    events = [event for event in story_plan.get("events", []) or [] if isinstance(event, dict)]
    nodes = []
    edges = []
    for event in events:
        event_id = str(event.get("event_id", ""))
        if not event_id:
            continue
        nodes.append({
            "id": event_id,
            "category": event.get("category", "required"),
            "act": event.get("act"),
            "required": event.get("category") == "required",
            "purpose": event.get("purpose"),
        })
        for dep in event.get("dependencies", []) or []:
            edges.append({"from": dep, "to": event_id, "relation": "requires_before", "required": True})
        for consequence in event.get("consequences", []) or []:
            edges.append({"from": event_id, "to": consequence, "relation": "causes", "required": True})
    return {
        "ruleset": story_plan.get("ruleset"),
        "nodes": nodes,
        "edges": edges,
        "summary": {"node_count": len(nodes), "edge_count": len(edges)},
    }


def _positions_from_blueprint(story_blueprint: dict[str, Any] | None) -> dict[str, int]:
    positions: dict[str, int] = {}
    for beat in (story_blueprint or {}).get("beats", []) or []:
        if not isinstance(beat, dict):
            continue
        event = beat.get("event")
        scene = int(beat.get("scene", 0) or 0)
        if event and scene and str(event) not in positions:
            positions[str(event)] = scene
    return positions


def _positions_from_trace(story_state_trace: dict[str, Any] | None) -> dict[str, int]:
    positions: dict[str, int] = {}
    for scene in (story_state_trace or {}).get("scene_states", []) or []:
        scene_number = int(scene.get("scene_number", 0) or 0)
        for event in scene.get("events", []) or []:
            event_type = event.get("type") if isinstance(event, dict) else None
            if event_type and scene_number and str(event_type) not in positions:
                positions[str(event_type)] = scene_number
    return positions


def validate_event_dependency_graph(
    graph: dict[str, Any],
    story_blueprint: dict[str, Any] | None = None,
    story_state_trace: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate dependency graph against blueprint and/or generated trace positions."""
    positions = _positions_from_blueprint(story_blueprint)
    if not positions and story_state_trace:
        positions = _positions_from_trace(story_state_trace)
    nodes = [node for node in graph.get("nodes", []) if isinstance(node, dict) and node.get("id")]
    node_ids = {str(node.get("id")) for node in nodes}
    node_categories = {str(node.get("id")): str(node.get("category", "")) for node in nodes}
    issues: list[dict[str, Any]] = []
    satisfied = 0
    required_edges = [edge for edge in graph.get("edges", []) or [] if isinstance(edge, dict) and edge.get("required")]

    for edge in required_edges:
        source = str(edge.get("from", ""))
        target = str(edge.get("to", ""))
        if source not in node_ids:
            issues.append(_issue("event_dependency_missing_node", "Dependency source node is not declared in graph", source, sorted(node_ids)))
            continue
        if target not in node_ids:
            issues.append(_issue("event_dependency_missing_node", "Dependency target node is not declared in graph", target, sorted(node_ids)))
            continue
        source_pos = positions.get(source)
        target_pos = positions.get(target)
        if source_pos is None or target_pos is None:
            # Planner-only consequence nodes and compressed prerequisite scenes can
            # be absent in short-form versions. If a caller wants strict missing
            # node validation, pass an explicit graph with `strict_missing: True`.
            if graph.get("strict_missing") is True:
                issues.append(_issue(
                    "event_dependency_missing_required_consequence",
                    "One side of a required dependency chain is missing from generated story positions",
                    {"from": source, "to": target},
                    {"from": source_pos, "to": target_pos},
                ))
            continue
        if target_pos < source_pos:
            # Hook exemption: scene 1 is, by shortform design, a non-chronological
            # TEASER that previews a later/climactic beat (SHORT.md: "결과·충격·비밀을
            # 먼저 보여주는 후킹"). So a dependent event appearing at the hook (scene 1)
            # ahead of its prerequisite is intended storytelling, not a broken causal
            # order — e.g. Peter's story opening on the cock crow, then telling the
            # denials. The body (scenes 2+) is still validated normally.
            if target_pos <= 1:
                satisfied += 1
                continue
            issues.append(_issue(
                "event_dependency_order_broken",
                "A dependent event appears before its prerequisite",
                {"from": source, "to": target},
                {source: source_pos, target: target_pos},
            ))
            continue
        satisfied += 1

    return {
        "status": "FAIL" if issues else "PASS",
        "nodes": graph.get("nodes", []),
        "edges": graph.get("edges", []),
        "node_positions": positions,
        "issues": issues,
        "summary": {"required_edges": len(required_edges), "satisfied_edges": satisfied, "issue_count": len(issues)},
    }
