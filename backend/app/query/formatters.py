"""Turn graph nodes, edges and matches into query result models, with readable explanations."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from app.models.enums import EdgeType, NodeType, TargetResolution
from app.models.graph import GraphNode
from app.query.models import Endpoint, FileResult, NodeRef, PathStep, SymbolResult
from app.query.ranking import Match


def node_ref(node: GraphNode) -> NodeRef:
    return NodeRef(
        node_id=node.id, node_type=node.node_type, name=node.name, qualified_name=node.qualified_name,
        file_path=node.file_path, language=node.language, start_line=node.start_line, end_line=node.end_line,
    )


def endpoint(node: GraphNode) -> Endpoint:
    return Endpoint(node_id=node.id, name=node.qualified_name, node_type=node.node_type, file_path=node.file_path)


def named_endpoint(name: str, resolution: TargetResolution) -> Endpoint:
    """An external or unresolved target, known only by the name the source code uses."""
    return Endpoint(node_id=None, name=name, resolution=resolution)


def step(node: GraphNode | None, relationship: EdgeType | None, name: str | None = None) -> PathStep:
    if node is None:
        return PathStep(node_id=None, name=name or "?", relationship=relationship)
    return PathStep(node_id=node.id, name=node.qualified_name, node_type=node.node_type, file_path=node.file_path,
                    relationship=relationship)


def describe(steps: Sequence[PathStep]) -> str:
    """``a -calls-> b -imports-> c``"""
    parts = [steps[0].name]
    for previous, current in zip(steps, steps[1:]):
        parts.append(f"-{previous.relationship.value if previous.relationship else '?'}-> {current.name}")
    return " ".join(parts)


def location(node: GraphNode) -> str:
    """``path:line`` for symbols, the path for files and directories."""
    if node.node_type is NodeType.REPOSITORY:
        return "repository root"
    if node.start_line is not None and node.file_path:
        return f"{node.file_path}:{node.start_line}"
    return node.file_path or node.qualified_name


def candidate(node: GraphNode, match_type: str | None = None) -> dict[str, Any]:
    """A node listed in an error's details (ambiguous targets, suggestions)."""
    entry: dict[str, Any] = {
        "node_id": node.id, "node_type": node.node_type.value, "qualified_name": node.qualified_name,
        "file_path": node.file_path, "start_line": node.start_line,
    }
    if match_type is not None:
        entry["match_type"] = match_type
    return entry


def symbol_result(node: GraphNode, match: Match | None, text: str | None) -> SymbolResult:
    reason = match.reason(text) if match is not None and text is not None else "matches the filters"
    return SymbolResult(
        node_id=node.id, name=node.name, qualified_name=node.qualified_name, node_type=node.node_type,
        symbol_type=node.metadata.get("symbol_type"), language=node.language, file_path=node.file_path,
        start_line=node.start_line, end_line=node.end_line, signature=node.metadata.get("signature"),
        match_type=match.match_type if match else None, match_score=match.score if match else None,
        matched_field=match.matched_field if match else None,
        reason=f"{node.node_type.value} {node.qualified_name} ({location(node)}): {reason}",
    )


def file_result(node: GraphNode, match: Match | None, text: str | None) -> FileResult:
    metadata = node.metadata
    reason = match.reason(text) if match is not None and text is not None else "matches the filters"
    return FileResult(
        node_id=node.id, path=node.qualified_name, name=node.name, language=node.language,
        extension=metadata.get("extension"), category=metadata.get("category"), is_source=metadata.get("is_source"),
        size_bytes=metadata.get("size_bytes"), line_count=metadata.get("lines"), symbol_count=metadata.get("symbol_count"),
        match_type=match.match_type if match else None, match_score=match.score if match else None,
        matched_field=match.matched_field if match else None,
        reason=f"file {node.qualified_name}: {reason}",
    )
