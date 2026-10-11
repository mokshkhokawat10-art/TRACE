"""Bounded relationship traversal over the knowledge graph's edge indexes.

``traverse`` is a breadth-first search from one node, in one direction, over chosen relationship
types. It differs from Phase 3's ``algorithms.reachable`` in two ways that query results need:
each hop keeps *all* the edges linking it to the previous node (``imports`` and ``depends_on``
often link the same two files), and outgoing traversals report external and unresolved targets
as leaves instead of dropping them. Like every graph traversal it is iterative, visits each node
once (cycles are safe) and stops at ``max_depth`` and ``max_nodes``.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Collection
from dataclasses import dataclass
from typing import Literal

from app.graph.knowledge_graph import KnowledgeGraph
from app.models.enums import EdgeType, TargetResolution
from app.models.graph import GraphEdge, LimitReached
from app.query.catalog import EDGE_PREFERENCE


@dataclass(frozen=True)
class Hop:
    node_id: str | None  # None for an external or unresolved target
    target_name: str | None  # external/unresolved targets: the name as written
    resolution: TargetResolution
    depth: int
    edges: tuple[GraphEdge, ...]  # every edge of the chosen types between ``previous`` and this hop
    previous: str  # the node one step closer to the start

    @property
    def relationships(self) -> list[EdgeType]:
        present = {edge.relationship_type for edge in self.edges}
        return [edge_type for edge_type in EDGE_PREFERENCE if edge_type in present]


@dataclass(frozen=True)
class Traversal:
    hops: list[Hop]  # breadth-first order
    explored: int
    limit_reached: LimitReached | None


def traverse(
    graph: KnowledgeGraph,
    start: str,
    *,
    direction: Literal["incoming", "outgoing"],
    types: Collection[EdgeType],
    max_depth: int,
    max_nodes: int,
    include_external: bool = True,
    include_unresolved: bool = True,
) -> Traversal:
    outgoing = direction == "outgoing"
    seen = {start}
    queue: deque[tuple[str, int]] = deque([(start, 0)])
    hops: list[Hop] = []
    limit: LimitReached | None = None
    while queue:
        node, depth = queue.popleft()
        groups: dict[tuple[str, ...], list[GraphEdge]] = {}
        for edge in (graph.outgoing(node, types) if outgoing else graph.incoming(node, types)):
            other = edge.target_id if outgoing else edge.source_id
            if other is None:  # only outgoing edges can end outside the graph
                if (edge.resolution is TargetResolution.EXTERNAL and not include_external) or (
                    edge.resolution is TargetResolution.UNRESOLVED and not include_unresolved
                ):
                    continue
                key: tuple[str, ...] = ("leaf", edge.resolution.value, str(edge.metadata.get("target_name", "")))
            elif other in seen and not (other == start and node == start):
                continue  # already reached; a self-loop on the start node (recursion) is still reported
            else:
                key = ("node", other)
            groups.setdefault(key, []).append(edge)
        if not groups:
            continue
        if depth == max_depth:
            limit = limit or "max_depth"  # there is more beyond the depth limit
            continue
        for key, edges in groups.items():
            if key[0] == "leaf":
                hops.append(Hop(None, key[2], TargetResolution(key[1]), depth + 1, tuple(edges), node))
                continue
            other = key[1]
            if other != start:
                if len(seen) >= max_nodes:
                    return Traversal(hops, len(seen), "max_nodes")
                seen.add(other)
                queue.append((other, depth + 1))
            hops.append(Hop(other, None, TargetResolution.INTERNAL, depth + 1, tuple(edges), node))
    return Traversal(hops, len(seen), limit)


def hop_chain(hop: Hop, by_node: dict[str, Hop], start: str) -> list[Hop]:
    """The hops from the first step after ``start`` to ``hop``."""
    chain = [hop]
    while chain[-1].previous != start:
        chain.append(by_node[chain[-1].previous])
    chain.reverse()
    return chain


def shortest_paths(
    graph: KnowledgeGraph,
    source: str,
    target: str,
    types: Collection[EdgeType],
    *,
    max_depth: int,
    max_nodes: int,
    limit: int,
) -> list[list[GraphEdge]]:
    """Up to ``limit`` distinct shortest paths (by nodes), as edge lists, in a stable order.

    A level-by-level breadth-first search records, for every node, each predecessor one level
    closer to ``source`` (the first edge from it). Paths are then enumerated backwards from
    ``target``; every enumerated branch is a complete shortest path, so the work is bounded by
    ``limit`` times the path length. The first path is the one plain breadth-first search finds.
    """
    if source == target:
        return [[]]
    level = {source: 0}
    predecessors: dict[str, dict[str, GraphEdge]] = {}
    frontier = [source]
    depth = 0
    while frontier and depth < max_depth and target not in level:
        next_frontier: list[str] = []
        for node in frontier:
            for edge in graph.outgoing(node, types):
                other = edge.target_id
                if other is None:
                    continue
                known = level.get(other)
                if known is None:
                    if len(level) >= max_nodes:
                        return []
                    level[other] = depth + 1
                    next_frontier.append(other)
                    predecessors[other] = {node: edge}
                elif known == depth + 1:
                    predecessors[other].setdefault(node, edge)
        frontier = next_frontier
        depth += 1
    if target not in level:
        return []
    paths: list[list[GraphEdge]] = []
    stack: list[tuple[str, list[GraphEdge]]] = [(target, [])]
    while stack and len(paths) < limit:
        node, suffix = stack.pop()
        if node == source:
            paths.append(suffix)
            continue
        for previous, edge in reversed(list(predecessors[node].items())):  # first predecessor is explored first
            stack.append((previous, [edge, *suffix]))
    return paths
