"""Graph serialization to and from JSON-compatible data.

``serialize`` keeps everything that defines the graph: ids, node types,
relationships, source locations, metadata and resolution state. ``deserialize``
validates the document (schema and graph integrity) before rebuilding the indexes,
so ``deserialize(serialize(graph)) == graph``.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any

from pydantic import ValidationError

from app.core.exceptions import InvalidGraphError
from app.graph.knowledge_graph import KnowledgeGraph
from app.models.enums import NodeType
from app.models.graph import GRAPH_FORMAT_VERSION, GraphDocument


def to_document(graph: KnowledgeGraph, node_types: Collection[NodeType] | None = None) -> GraphDocument:
    """The graph as a document. With ``node_types``, only nodes of those types are kept, and an edge is
    kept when its source is kept and its target is kept or outside the graph (external, unresolved)."""
    if not node_types:
        return GraphDocument(repository_id=graph.repository_id, nodes=list(graph.nodes()), edges=list(graph.edges()))
    nodes = [node for node in graph.nodes() if node.node_type in node_types]
    kept = {node.id for node in nodes}
    edges = [edge for edge in graph.edges()
             if edge.source_id in kept and (edge.target_id is None or edge.target_id in kept)]
    return GraphDocument(repository_id=graph.repository_id, nodes=nodes, edges=edges)


def serialize(graph: KnowledgeGraph) -> dict[str, Any]:
    return to_document(graph).model_dump(mode="json")


def deserialize(data: Mapping[str, Any] | GraphDocument) -> KnowledgeGraph:
    try:
        document = data if isinstance(data, GraphDocument) else GraphDocument.model_validate(data)
    except ValidationError as exc:
        raise InvalidGraphError(f"Not a valid TRACE graph: {exc.error_count()} validation error(s).") from exc
    if document.format_version != GRAPH_FORMAT_VERSION:
        raise InvalidGraphError(
            f"Unsupported graph format {document.format_version!r}; expected {GRAPH_FORMAT_VERSION!r}."
        )
    return KnowledgeGraph(document.repository_id, document.nodes, document.edges)
