"""Knowledge-graph endpoints.

``POST /api/graph`` analyzes a repository, builds its graph and keeps it in memory.
Every ``GET /api/graph/...`` endpoint is a read-only query against a stored graph,
selected by ``repository_id``, so graphs of different repositories never mix.
Routes only translate HTTP to ``GraphQueryService`` calls; graph logic lives in ``app.graph``.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from app.api.dependencies import get_graph_service
from app.api.errors import ERROR_RESPONSES, GRAPH_QUERY_ERROR_RESPONSES
from app.graph import limits
from app.graph.query import GraphQueryService
from app.graph.serialization import to_document
from app.models.enums import CycleKind, EdgeType, NodeType
from app.models.graph import (
    CycleReport,
    GraphDocument,
    GraphNode,
    GraphResponse,
    GraphStatistics,
    ImpactResult,
    NeighborResult,
    NodeSearchResult,
    OrphanReport,
    PathResult,
)
from app.models.requests import GraphRequest
from app.services.graph_service import GraphService

router = APIRouter(prefix="/graph", tags=["graph"])

NodeId = Annotated[str, Path(min_length=1, max_length=128, description="A node id from the graph.")]
MaxResults = Annotated[int, Query(ge=1, le=limits.MAX_RESULTS, description="Largest number of results to return.")]
MaxNodes = Annotated[int, Query(ge=1, le=limits.MAX_NODES, description="Largest number of nodes a traversal may visit.")]


def graph_query(
    repository_id: Annotated[
        str, Query(min_length=1, max_length=64, description="The repository_id returned by POST /api/graph.")
    ],
    service: GraphService = Depends(get_graph_service),
) -> GraphQueryService:
    return service.query(repository_id)


Graph = Annotated[GraphQueryService, Depends(graph_query)]


@router.post("", response_model=GraphResponse, responses=ERROR_RESPONSES, summary="Build a repository's knowledge graph")
def build_graph(request: GraphRequest, service: GraphService = Depends(get_graph_service)) -> GraphResponse:
    """Analyze a local repository (read-only), build its knowledge graph and keep it for queries.

    The response's ``repository_id`` selects this graph in the ``GET /api/graph/...`` endpoints.
    Building the same repository again replaces its graph.
    """
    build = service.build(request.path, exclude=request.exclude)
    return GraphResponse(
        repository_id=build.graph.repository_id,
        graph=to_document(build.graph) if request.include_graph else None,
        statistics=build.query.get_statistics(),
        metadata=build.metadata,
    )


@router.get("/statistics", response_model=GraphStatistics, responses=GRAPH_QUERY_ERROR_RESPONSES,
            summary="Graph statistics")
def statistics(graph: Graph) -> GraphStatistics:
    return graph.get_statistics()


@router.get("/document", response_model=GraphDocument, responses=GRAPH_QUERY_ERROR_RESPONSES,
            summary="A stored graph's nodes and edges")
def document(
    graph: Graph,
    node_type: Annotated[list[NodeType] | None, Query(
        description="Only nodes of these types (repeat the parameter for several). An edge is kept when its source "
                    "is kept and its target is kept or outside the graph.")] = None,
) -> GraphDocument:
    """The graph POST /api/graph built and stored, as one document (the workspace's graph views read it).

    Nothing is analyzed again and nothing changes: this is the stored graph, the same document
    ``include_graph`` returns, optionally narrowed to some node types.
    """
    return to_document(graph.graph, node_types=node_type)


@router.get("/search", response_model=NodeSearchResult, responses=GRAPH_QUERY_ERROR_RESPONSES,
            summary="Find nodes by name, qualified name, file or type")
def search(
    graph: Graph,
    name: Annotated[str | None, Query(max_length=512)] = None,
    qualified_name: Annotated[str | None, Query(max_length=1024)] = None,
    file_path: Annotated[str | None, Query(max_length=4096)] = None,
    node_type: NodeType | None = None,
    max_results: MaxResults = limits.DEFAULT_MAX_RESULTS,
) -> NodeSearchResult:
    """Exact matches only. Give at least one filter; all given filters must match."""
    return graph.search(name=name, qualified_name=qualified_name, file_path=file_path, node_type=node_type,
                        max_results=max_results)


@router.get("/node/{node_id}", response_model=GraphNode, responses=GRAPH_QUERY_ERROR_RESPONSES, summary="One node")
def node(graph: Graph, node_id: NodeId) -> GraphNode:
    return graph.graph.require_node(node_id)


@router.get("/node/{node_id}/children", response_model=NeighborResult, responses=GRAPH_QUERY_ERROR_RESPONSES,
            summary="What a node contains or defines")
def children(graph: Graph, node_id: NodeId, max_results: MaxResults = limits.DEFAULT_MAX_RESULTS) -> NeighborResult:
    return graph.get_children(node_id, max_results)


@router.get("/node/{node_id}/parents", response_model=NeighborResult, responses=GRAPH_QUERY_ERROR_RESPONSES,
            summary="What contains or defines a node")
def parents(graph: Graph, node_id: NodeId, max_results: MaxResults = limits.DEFAULT_MAX_RESULTS) -> NeighborResult:
    return graph.get_parents(node_id, max_results)


@router.get("/node/{node_id}/callers", response_model=NeighborResult, responses=GRAPH_QUERY_ERROR_RESPONSES,
            summary="Who calls a node")
def callers(graph: Graph, node_id: NodeId, max_results: MaxResults = limits.DEFAULT_MAX_RESULTS) -> NeighborResult:
    return graph.find_callers(node_id, max_results)


@router.get("/node/{node_id}/callees", response_model=NeighborResult, responses=GRAPH_QUERY_ERROR_RESPONSES,
            summary="What a node calls")
def callees(graph: Graph, node_id: NodeId, max_results: MaxResults = limits.DEFAULT_MAX_RESULTS) -> NeighborResult:
    """Includes external and unresolved calls; their ``node`` is null and ``edge.metadata.target_name`` names them."""
    return graph.find_callees(node_id, max_results)


@router.get("/node/{node_id}/dependencies", response_model=NeighborResult, responses=GRAPH_QUERY_ERROR_RESPONSES,
            summary="What a node depends on")
def dependencies(graph: Graph, node_id: NodeId, max_results: MaxResults = limits.DEFAULT_MAX_RESULTS) -> NeighborResult:
    return graph.find_dependencies(node_id, max_results)


@router.get("/node/{node_id}/dependents", response_model=NeighborResult, responses=GRAPH_QUERY_ERROR_RESPONSES,
            summary="What depends on a node")
def dependents(graph: Graph, node_id: NodeId, max_results: MaxResults = limits.DEFAULT_MAX_RESULTS) -> NeighborResult:
    return graph.find_dependents(node_id, max_results)


@router.get("/node/{node_id}/subclasses", response_model=NeighborResult, responses=GRAPH_QUERY_ERROR_RESPONSES,
            summary="Types that inherit from or implement a type")
def subclasses(graph: Graph, node_id: NodeId, max_results: MaxResults = limits.DEFAULT_MAX_RESULTS) -> NeighborResult:
    return graph.find_subclasses(node_id, max_results)


@router.get("/node/{node_id}/base-classes", response_model=NeighborResult, responses=GRAPH_QUERY_ERROR_RESPONSES,
            summary="Types a type inherits from or implements")
def base_classes(graph: Graph, node_id: NodeId, max_results: MaxResults = limits.DEFAULT_MAX_RESULTS) -> NeighborResult:
    return graph.find_base_classes(node_id, max_results)


@router.get("/path", response_model=PathResult, responses=GRAPH_QUERY_ERROR_RESPONSES,
            summary="Shortest relationship path between two nodes")
def path(
    graph: Graph,
    source_id: Annotated[str, Query(min_length=1, max_length=128)],
    target_id: Annotated[str, Query(min_length=1, max_length=128)],
    max_depth: Annotated[int, Query(ge=1, le=limits.MAX_DEPTH)] = limits.DEFAULT_PATH_DEPTH,
    max_nodes: MaxNodes = limits.DEFAULT_MAX_NODES,
    relationship_types: Annotated[
        list[EdgeType] | None,
        Query(description="Only follow these relationships (repeat the parameter). Default: all."),
    ] = None,
) -> PathResult:
    """Breadth-first search along edge direction. ``found: false`` with ``limit_reached`` set means
    no path was found within the limits; a longer one may exist."""
    return graph.find_path(source_id, target_id, max_depth, max_nodes, relationship_types)


@router.get("/impact/{node_id}", response_model=ImpactResult, responses=GRAPH_QUERY_ERROR_RESPONSES,
            summary="Potential impact of changing a node")
def impact(
    graph: Graph,
    node_id: NodeId,
    max_depth: Annotated[int, Query(ge=1, le=limits.MAX_DEPTH)] = limits.DEFAULT_IMPACT_DEPTH,
    max_nodes: MaxNodes = limits.DEFAULT_MAX_NODES,
    max_results: MaxResults = limits.DEFAULT_MAX_RESULTS,
    include_members: bool = True,
) -> ImpactResult:
    """Nodes that statically depend on this node, directly or transitively. Potential, not guaranteed, impact."""
    return graph.get_impact(node_id, max_depth, max_nodes, max_results, include_members)


@router.get("/cycles", response_model=CycleReport, responses=GRAPH_QUERY_ERROR_RESPONSES, summary="Dependency cycles")
def cycles(graph: Graph, kind: CycleKind = CycleKind.FILES, max_results: MaxResults = limits.DEFAULT_MAX_RESULTS) -> CycleReport:
    return graph.find_cycles(kind, max_results)


@router.get("/orphans", response_model=OrphanReport, responses=GRAPH_QUERY_ERROR_RESPONSES,
            summary="Potentially orphaned functions, classes and files")
def orphans(graph: Graph, max_results: MaxResults = limits.DEFAULT_MAX_RESULTS) -> OrphanReport:
    """Conservative: no incoming static relationship was found. Not proof of dead code."""
    return graph.find_potential_orphans(max_results)
