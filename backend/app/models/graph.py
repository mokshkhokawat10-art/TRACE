"""Knowledge-graph contracts (Phase 3): nodes, edges, the serialized graph and query results.

The graph is built from an ``AnalysisResult``; it never reads source code. IDs are
deterministic: symbol nodes keep their Phase 2 ids, files and directories are
identified by their repository-relative path, and the repository by its absolute path.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import Confidence, CycleKind, EdgeType, NodeType, TargetResolution

GRAPH_FORMAT_VERSION = "1.0"

LimitReached = Literal["max_depth", "max_nodes"]


class GraphNode(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str = Field(..., description="Deterministic node id. Symbol nodes keep their Phase 2 symbol id.")
    node_type: NodeType
    name: str
    qualified_name: str = Field(
        ..., description="Symbols: dotted path within the file. Files and directories: their path."
    )
    repository_id: str = Field(..., description="The repository this node belongs to.")
    file_path: str | None = Field(default=None, description="Defining file (files and symbols only).")
    language: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    start_column: int | None = None
    end_column: int | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class GraphEdge(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str = Field(..., description="Deterministic id derived from type, source and target.")
    source_id: str
    target_id: str | None = Field(..., description="Null when the target is external or unresolved.")
    relationship_type: EdgeType
    resolved: bool = Field(..., description="True when target_id is a node of this graph.")
    resolution: TargetResolution = Field(..., description="internal, external or unresolved.")
    confidence: Confidence | None = Field(default=None, description="For resolved edges.")
    metadata: dict[str, Any] = Field(
        default_factory=dict, description="target_name for unresolved edges, source lines, evidence..."
    )


class GraphDocument(BaseModel):
    """A whole graph as JSON-compatible data (``serialize``/``deserialize``)."""

    format_version: str = GRAPH_FORMAT_VERSION
    repository_id: str
    nodes: list[GraphNode]
    edges: list[GraphEdge]


class NodeSummary(BaseModel):
    """A compact node reference for large results; fetch the full node by id."""

    id: str
    node_type: NodeType
    name: str
    qualified_name: str
    file_path: str | None = None
    start_line: int | None = None


class Neighbor(BaseModel):
    edge: GraphEdge
    node: GraphNode | None = Field(
        ..., description="The node at the other end of the edge; null when it is external or unresolved."
    )


class NeighborResult(BaseModel):
    node: GraphNode
    direction: Literal["outgoing", "incoming"]
    relationship_types: list[EdgeType]
    total: int = Field(..., description="Matching edges before max_results was applied.")
    truncated: bool
    results: list[Neighbor]


class NodeSearchResult(BaseModel):
    total: int
    truncated: bool
    nodes: list[GraphNode]


class PathResult(BaseModel):
    source_id: str
    target_id: str
    found: bool
    length: int | None = Field(default=None, description="Number of edges in the path.")
    nodes: list[GraphNode] = Field(default_factory=list, description="From source to target.")
    edges: list[GraphEdge] = Field(default_factory=list, description="edges[i] connects nodes[i] to nodes[i+1].")
    description: str | None = Field(default=None, description="e.g. 'main.py -calls-> create_app'.")
    relationship_types: list[EdgeType]
    explored_nodes: int
    limit_reached: LimitReached | None = Field(
        default=None, description="Set when the search stopped at a limit: a longer path may exist."
    )


class ImpactItem(BaseModel):
    node: NodeSummary
    depth: int = Field(..., description="Relationships between this node and the analyzed node.")
    relationship_type: EdgeType = Field(..., description="How this node depends on the next node in its path.")
    path: list[str] = Field(..., description="Node ids from this node to the analyzed node (or one of its members).")


class ImpactResult(BaseModel):
    node: NodeSummary
    note: str = (
        "Potential impact: nodes that statically depend on this node, directly or transitively. "
        "It is not a guarantee of runtime impact, and dynamic uses are not seen."
    )
    relationship_types: list[EdgeType]
    included_members: int = Field(..., description="Nodes contained in the analyzed node that were included.")
    total_affected: int = Field(..., description="Affected nodes found within the limits.")
    truncated: bool = Field(..., description="True when max_results cut the list.")
    limit_reached: LimitReached | None = None
    by_depth: dict[int, int]
    potential_impact: list[ImpactItem]


class CycleGroup(BaseModel):
    kind: CycleKind
    size: int
    nodes: list[NodeSummary]
    cycle: list[str] = Field(..., description="One concrete cycle: node ids, first equals last.")
    cycle_relationships: list[EdgeType]
    description: str


class CycleReport(BaseModel):
    kind: CycleKind
    relationship_types: list[EdgeType]
    total: int
    truncated: bool
    groups: list[CycleGroup]


class OrphanItem(BaseModel):
    node: NodeSummary
    reason: str


class OrphanReport(BaseModel):
    note: str = (
        "Potentially orphaned: no incoming static relationship was found. Code can still be used "
        "dynamically, as a callback, by a framework or from outside the repository. This is not "
        "proof of dead code."
    )
    total: int
    truncated: bool
    excluded: dict[str, int] = Field(
        ..., description="Candidates not reported because they are commonly used implicitly, by reason."
    )
    potentially_orphaned: list[OrphanItem]


class GraphStatistics(BaseModel):
    repository_id: str
    total_nodes: int
    total_edges: int
    nodes_by_type: dict[str, int]
    edges_by_type: dict[str, int]
    directories: int
    files: int
    symbols: int
    resolved_edges: int
    unresolved_edges: int
    external_edges: int
    connected_components: int = Field(
        ..., description="Weakly connected groups of source files and their symbols, linked by code relationships."
    )
    largest_component: int = Field(..., description="Nodes in the largest connected component.")
    cycle_count: int = Field(..., description="File-dependency cycles plus symbol-dependency cycles.")
    cycles_by_kind: dict[str, int]
    potentially_orphaned: int


class GraphBuildMetadata(BaseModel):
    analysis_id: str
    trace_version: str
    format_version: str = GRAPH_FORMAT_VERSION
    analysis_ms: float
    build_ms: float
    truncated: bool = Field(..., description="The analysis hit the file limit; the graph is partial.")
    warnings: list[str] = Field(default_factory=list)


class GraphResponse(BaseModel):
    repository_id: str = Field(..., description="Pass this to the GET /api/graph/... endpoints.")
    graph: GraphDocument | None = Field(default=None, description="Omitted when include_graph is false.")
    statistics: GraphStatistics
    metadata: GraphBuildMetadata
