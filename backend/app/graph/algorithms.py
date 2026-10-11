"""Bounded, iterative graph algorithms over adjacency callbacks.

Nothing here recurses, and every traversal keeps a visited set, so cycles and
deep graphs cannot cause infinite loops or stack overflows.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass

from app.models.graph import GraphEdge, LimitReached

# (edge, neighbor id) pairs reachable from a node in the traversal's direction.
Step = Callable[[str], Iterable[tuple[GraphEdge, str]]]


@dataclass(frozen=True)
class SearchResult:
    path: list[tuple[GraphEdge, str]] | None  # (edge, node reached) hops from the start; None = no path
    explored: int
    limit_reached: LimitReached | None


def shortest_path(start: str, goal: str, step: Step, *, max_depth: int, max_nodes: int) -> SearchResult:
    """Breadth-first search: the path with the fewest edges, within the limits."""
    if start == goal:
        return SearchResult([], 1, None)
    previous: dict[str, tuple[str, GraphEdge] | None] = {start: None}
    queue: deque[tuple[str, int]] = deque([(start, 0)])
    limit: LimitReached | None = None
    while queue:
        node, depth = queue.popleft()
        for edge, neighbor in step(node):
            if neighbor in previous:
                continue
            if depth == max_depth:
                limit = limit or "max_depth"  # an unexplored edge lies beyond the depth limit
                break
            if len(previous) >= max_nodes:
                return SearchResult(None, len(previous), "max_nodes")
            previous[neighbor] = (node, edge)
            if neighbor == goal:
                return SearchResult(_unwind(previous, goal), len(previous), None)
            queue.append((neighbor, depth + 1))
    return SearchResult(None, len(previous), limit)


def _unwind(previous: Mapping[str, tuple[str, GraphEdge] | None], goal: str) -> list[tuple[GraphEdge, str]]:
    hops: list[tuple[GraphEdge, str]] = []
    node = goal
    while (entry := previous[node]) is not None:
        parent, edge = entry
        hops.append((edge, node))
        node = parent
    hops.reverse()
    return hops


@dataclass(frozen=True)
class Reached:
    node_id: str
    depth: int
    edge: GraphEdge  # the edge that reached this node
    toward: str  # the neighbor it was reached from (one step closer to the start)


@dataclass(frozen=True)
class ReachResult:
    reached: list[Reached]  # breadth-first order
    limit_reached: LimitReached | None


def reachable(starts: Sequence[str], step: Step, *, max_depth: int, max_nodes: int) -> ReachResult:
    """Every node reachable from ``starts`` within the limits, with the edge that reached it."""
    seen: set[str] = set(starts)
    queue: deque[tuple[str, int]] = deque((start, 0) for start in starts)
    reached: list[Reached] = []
    limit: LimitReached | None = None
    while queue:
        node, depth = queue.popleft()
        for edge, neighbor in step(node):
            if neighbor in seen:
                continue
            if depth == max_depth:
                limit = limit or "max_depth"
                break
            if len(seen) >= max_nodes:
                return ReachResult(reached, "max_nodes")
            seen.add(neighbor)
            reached.append(Reached(neighbor, depth + 1, edge, node))
            queue.append((neighbor, depth + 1))
    return ReachResult(reached, limit)


def strongly_connected_components(nodes: Iterable[str], successors: Mapping[str, Sequence[str]]) -> list[list[str]]:
    """Tarjan's algorithm, iterative. Components come out in reverse topological order."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    components: list[list[str]] = []
    counter = 0
    for root in nodes:
        if root in index:
            continue
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        work: list[tuple[str, int]] = [(root, 0)]
        while work:
            node, position = work[-1]
            neighbors = successors.get(node, ())
            if position < len(neighbors):
                work[-1] = (node, position + 1)
                neighbor = neighbors[position]
                if neighbor not in index:
                    index[neighbor] = low[neighbor] = counter
                    counter += 1
                    stack.append(neighbor)
                    on_stack.add(neighbor)
                    work.append((neighbor, 0))
                elif neighbor in on_stack:
                    low[node] = min(low[node], index[neighbor])
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == index[node]:
                component: list[str] = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    component.append(member)
                    if member == node:
                        break
                components.append(component)
    return components


def shortest_cycle(start: str, members: set[str], successors: Mapping[str, Sequence[str]]) -> list[str]:
    """A shortest cycle through ``start`` using only ``members``: node ids, first equals last."""
    previous: dict[str, str | None] = {start: None}
    queue: deque[str] = deque([start])
    while queue:
        node = queue.popleft()
        for neighbor in successors.get(node, ()):
            if neighbor not in members:
                continue
            if neighbor == start:
                cycle = [start]
                current: str | None = node
                while current is not None:
                    cycle.append(current)
                    current = previous[current]
                cycle.reverse()
                return cycle
            if neighbor not in previous:
                previous[neighbor] = node
                queue.append(neighbor)
    return [start, start]  # unreachable for a real component; kept total for safety


class UnionFind:
    def __init__(self, items: Iterable[str]) -> None:
        self._parent = {item: item for item in items}
        self._size = dict.fromkeys(self._parent, 1)

    def find(self, item: str) -> str:
        root = item
        while self._parent[root] != root:
            root = self._parent[root]
        while self._parent[item] != root:  # path compression
            self._parent[item], item = root, self._parent[item]
        return root

    def union(self, first: str, second: str) -> None:
        a, b = self.find(first), self.find(second)
        if a == b:
            return
        if self._size[a] < self._size[b]:
            a, b = b, a
        self._parent[b] = a
        self._size[a] += self._size[b]

    def component_sizes(self) -> list[int]:
        return [self._size[item] for item, parent in self._parent.items() if item == parent]
