"""The in-memory knowledge graph of one repository, with lookup indexes.

A ``KnowledgeGraph`` is immutable once built. Construction validates it: ids are
unique, every node belongs to the graph's repository, every edge's source exists,
and a resolved edge's target exists. Lookups use these indexes and never scan
the whole graph:

* nodes: ``nodes_by_id``, ``nodes_by_file``, ``nodes_by_name``,
  ``nodes_by_qualified_name``, ``nodes_by_type``;
* edges: ``edges_by_id``, ``edges_by_source``, ``edges_by_target``, ``edges_by_type``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator

from app.core.exceptions import InvalidGraphError, NodeNotFoundError
from app.models.enums import EdgeType, NodeType, TargetResolution
from app.models.graph import GraphEdge, GraphNode


class KnowledgeGraph:
    def __init__(self, repository_id: str, nodes: Iterable[GraphNode], edges: Iterable[GraphEdge]) -> None:
        self.repository_id = repository_id
        self._nodes_by_id: dict[str, GraphNode] = {}
        self._nodes_by_file: dict[str, list[GraphNode]] = defaultdict(list)
        self._nodes_by_name: dict[str, list[GraphNode]] = defaultdict(list)
        self._nodes_by_qualified_name: dict[str, list[GraphNode]] = defaultdict(list)
        self._nodes_by_type: dict[NodeType, list[GraphNode]] = defaultdict(list)
        self._edges_by_id: dict[str, GraphEdge] = {}
        self._edges_by_source: dict[str, list[GraphEdge]] = defaultdict(list)
        self._edges_by_target: dict[str, list[GraphEdge]] = defaultdict(list)
        self._edges_by_type: dict[EdgeType, list[GraphEdge]] = defaultdict(list)

        for node in nodes:
            self._add_node(node)
        for edge in edges:
            self._add_edge(edge)

        repository = self._nodes_by_id.get(repository_id)
        if repository is None or repository.node_type is not NodeType.REPOSITORY:
            raise InvalidGraphError(f"The graph has no repository node with id {repository_id!r}.")
        if len(self._nodes_by_type[NodeType.REPOSITORY]) != 1:
            raise InvalidGraphError("A graph must contain exactly one repository node.")
        self.repository = repository

    # -- construction ----------------------------------------------------------------

    def _add_node(self, node: GraphNode) -> None:
        if node.id in self._nodes_by_id:
            raise InvalidGraphError(f"Duplicate node id {node.id!r}.")
        if node.repository_id != self.repository_id:
            raise InvalidGraphError(
                f"Node {node.id!r} belongs to repository {node.repository_id!r}, not {self.repository_id!r}."
            )
        self._nodes_by_id[node.id] = node
        if node.file_path is not None:
            self._nodes_by_file[node.file_path].append(node)
        self._nodes_by_name[node.name].append(node)
        self._nodes_by_qualified_name[node.qualified_name].append(node)
        self._nodes_by_type[node.node_type].append(node)

    def _add_edge(self, edge: GraphEdge) -> None:
        if edge.id in self._edges_by_id:
            raise InvalidGraphError(f"Duplicate edge id {edge.id!r}.")
        if edge.source_id not in self._nodes_by_id:
            raise InvalidGraphError(f"Edge {edge.id!r} starts at unknown node {edge.source_id!r}.")
        if edge.target_id is not None and edge.target_id not in self._nodes_by_id:
            raise InvalidGraphError(f"Edge {edge.id!r} ends at unknown node {edge.target_id!r}.")
        internal = edge.resolution is TargetResolution.INTERNAL
        if edge.resolved != (edge.target_id is not None) or internal != edge.resolved:
            raise InvalidGraphError(f"Edge {edge.id!r}: resolved, resolution and target_id disagree.")
        self._edges_by_id[edge.id] = edge
        self._edges_by_source[edge.source_id].append(edge)
        if edge.target_id is not None:
            self._edges_by_target[edge.target_id].append(edge)
        self._edges_by_type[edge.relationship_type].append(edge)

    # -- nodes -------------------------------------------------------------------------

    @property
    def node_count(self) -> int:
        return len(self._nodes_by_id)

    @property
    def edge_count(self) -> int:
        return len(self._edges_by_id)

    def nodes(self) -> Iterator[GraphNode]:
        """All nodes, in insertion order."""
        return iter(self._nodes_by_id.values())

    def edges(self) -> Iterator[GraphEdge]:
        """All edges, in insertion order."""
        return iter(self._edges_by_id.values())

    def node(self, node_id: str) -> GraphNode | None:
        return self._nodes_by_id.get(node_id)

    def require_node(self, node_id: str) -> GraphNode:
        node = self._nodes_by_id.get(node_id)
        if node is None:
            raise NodeNotFoundError(f"No node {node_id!r} in graph {self.repository_id!r}.")
        return node

    def nodes_in_file(self, file_path: str) -> tuple[GraphNode, ...]:
        """The file node and every symbol defined in the file."""
        return tuple(self._nodes_by_file.get(file_path, ()))

    def nodes_named(self, name: str) -> tuple[GraphNode, ...]:
        return tuple(self._nodes_by_name.get(name, ()))

    def nodes_with_qualified_name(self, qualified_name: str) -> tuple[GraphNode, ...]:
        return tuple(self._nodes_by_qualified_name.get(qualified_name, ()))

    def nodes_of_type(self, node_type: NodeType) -> tuple[GraphNode, ...]:
        return tuple(self._nodes_by_type.get(node_type, ()))

    def count_of_type(self, node_type: NodeType) -> int:
        return len(self._nodes_by_type.get(node_type, ()))

    # -- edges -------------------------------------------------------------------------

    def edge(self, edge_id: str) -> GraphEdge | None:
        return self._edges_by_id.get(edge_id)

    def outgoing(self, node_id: str, types: Collection[EdgeType] | None = None) -> list[GraphEdge]:
        edges = self._edges_by_source.get(node_id, ())
        return [edge for edge in edges if types is None or edge.relationship_type in types]

    def incoming(self, node_id: str, types: Collection[EdgeType] | None = None) -> list[GraphEdge]:
        edges = self._edges_by_target.get(node_id, ())
        return [edge for edge in edges if types is None or edge.relationship_type in types]

    def edges_of_type(self, relationship: EdgeType) -> tuple[GraphEdge, ...]:
        return tuple(self._edges_by_type.get(relationship, ()))

    def count_of_edges(self, relationship: EdgeType) -> int:
        return len(self._edges_by_type.get(relationship, ()))

    # -- comparison ----------------------------------------------------------------------

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, KnowledgeGraph):
            return NotImplemented
        return (
            self.repository_id == other.repository_id
            and list(self._nodes_by_id.values()) == list(other._nodes_by_id.values())
            and list(self._edges_by_id.values()) == list(other._edges_by_id.values())
        )

    __hash__ = None  # type: ignore[assignment]  # mutable-looking container semantics; not hashable

    def __repr__(self) -> str:
        return f"KnowledgeGraph({self.repository_id!r}, nodes={self.node_count}, edges={self.edge_count})"
