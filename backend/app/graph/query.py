"""Read-only queries over one ``KnowledgeGraph``.

Every query uses the graph's indexes and every traversal is bounded by
``max_depth``/``max_nodes``/``max_results`` (validated against ``app.graph.limits``).
Results are Pydantic models. Whole-graph results (statistics, cycles, potential
orphans) are computed once and cached: the graph never changes.
"""

from __future__ import annotations

import posixpath
import re
from collections import Counter
from collections.abc import Collection, Iterable

from app.core.exceptions import InvalidQueryError
from app.graph import algorithms, limits
from app.graph.knowledge_graph import KnowledgeGraph
from app.models.enums import (
    DEPENDENCY_EDGE_TYPES,
    CycleKind,
    EdgeType,
    NodeType,
    SymbolModifier,
    TargetResolution,
)
from app.models.graph import (
    CycleGroup,
    CycleReport,
    GraphEdge,
    GraphNode,
    GraphStatistics,
    ImpactItem,
    ImpactResult,
    Neighbor,
    NeighborResult,
    NodeSearchResult,
    NodeSummary,
    OrphanItem,
    OrphanReport,
    PathResult,
)

_HIERARCHY = frozenset({EdgeType.CONTAINS, EdgeType.DEFINES})
_CALLS = frozenset({EdgeType.CALLS})
_TYPE_EDGES = frozenset({EdgeType.INHERITS, EdgeType.IMPLEMENTS})
_DEPENDENCIES = DEPENDENCY_EDGE_TYPES
_ALL_EDGES = frozenset(EdgeType)
_SYMBOL_USE_EDGES = frozenset({EdgeType.CALLS, EdgeType.REFERENCES, EdgeType.INHERITS, EdgeType.IMPLEMENTS, EdgeType.USES})
_FILE_USE_EDGES = frozenset({EdgeType.IMPORTS, EdgeType.DEPENDS_ON})

_CYCLE_SCOPES: dict[CycleKind, tuple[bool, frozenset[EdgeType]]] = {
    # kind -> (files rather than symbols, relationship types)
    CycleKind.IMPORTS: (True, frozenset({EdgeType.IMPORTS})),
    CycleKind.FILES: (True, frozenset({EdgeType.IMPORTS, EdgeType.DEPENDS_ON})),
    CycleKind.CALLS: (False, frozenset({EdgeType.CALLS})),
    CycleKind.SYMBOLS: (False, frozenset({
        EdgeType.CALLS, EdgeType.INHERITS, EdgeType.IMPLEMENTS, EdgeType.REFERENCES, EdgeType.USES,
    })),
}
_EDGE_PREFERENCE = [EdgeType.IMPORTS, EdgeType.CALLS, EdgeType.INHERITS, EdgeType.IMPLEMENTS,
                    EdgeType.REFERENCES, EdgeType.USES, EdgeType.DEPENDS_ON]

# Potential orphans. Only these languages connect files through imports that TRACE resolves;
# elsewhere files are linked by packages, namespaces or the build system.
_FILE_IMPORT_LANGUAGES = frozenset({"Python", "JavaScript", "TypeScript"})
_ORPHAN_SYMBOL_TYPES = frozenset({NodeType.FUNCTION, NodeType.METHOD, NodeType.CLASS})
_ENTRY_FILE_NAMES = frozenset({"__init__.py", "__main__.py", "setup.py", "manage.py", "conftest.py", "wsgi.py", "asgi.py"})
_ENTRY_FILE_STEMS = frozenset({"main", "index", "app", "cli", "server"})
_CONSTRUCTOR_NAMES = frozenset({"constructor", "init", "deinit", "initialize"})
_TEST_DIRECTORIES = frozenset({"tests", "test", "__tests__", "spec"})
_TEST_FILE = re.compile(r"^(test_.+|.+_test|.+\.(test|spec))\.[A-Za-z0-9]+$")
_LAST_NAME = re.compile(r"([A-Za-z_$][\w$]*)\W*$")


class GraphQueryService:
    def __init__(self, graph: KnowledgeGraph) -> None:
        self.graph = graph
        self._cycles: dict[CycleKind, list[CycleGroup]] = {}
        self._orphans: tuple[list[OrphanItem], dict[str, int]] | None = None
        self._statistics: GraphStatistics | None = None

    # -- lookups -------------------------------------------------------------------------

    def find_node(self, node_id: str) -> GraphNode | None:
        return self.graph.node(node_id)

    def find_symbol(self, name: str, max_results: int = limits.DEFAULT_MAX_RESULTS) -> NodeSearchResult:
        """Symbols with this exact (unqualified) name."""
        return _search_result([node for node in self.graph.nodes_named(name) if node.node_type.is_symbol], max_results)

    def find_qualified_symbol(self, qualified_name: str, max_results: int = limits.DEFAULT_MAX_RESULTS) -> NodeSearchResult:
        """Symbols with this exact qualified name (it can occur in several files)."""
        found = [node for node in self.graph.nodes_with_qualified_name(qualified_name) if node.node_type.is_symbol]
        return _search_result(found, max_results)

    def get_file_symbols(self, file_path: str, max_results: int = 1000) -> NodeSearchResult:
        """The symbols defined in a file, in source order."""
        found = [node for node in self.graph.nodes_in_file(file_path) if node.node_type.is_symbol]
        found.sort(key=lambda node: (node.start_line or 0, node.start_column or 0))
        return _search_result(found, max_results)

    def search(
        self,
        *,
        name: str | None = None,
        qualified_name: str | None = None,
        file_path: str | None = None,
        node_type: NodeType | None = None,
        max_results: int = limits.DEFAULT_MAX_RESULTS,
    ) -> NodeSearchResult:
        """Nodes matching every given filter. The most selective index is used first."""
        if qualified_name is not None:
            candidates: Iterable[GraphNode] = self.graph.nodes_with_qualified_name(qualified_name)
        elif name is not None:
            candidates = self.graph.nodes_named(name)
        elif file_path is not None:
            candidates = self.graph.nodes_in_file(file_path)
        elif node_type is not None:
            candidates = self.graph.nodes_of_type(node_type)
        else:
            raise InvalidQueryError("Give at least one of name, qualified_name, file_path or node_type.")
        found = [
            node for node in candidates
            if (name is None or node.name == name)
            and (file_path is None or node.file_path == file_path)
            and (node_type is None or node.node_type is node_type)
        ]
        return _search_result(found, max_results)

    # -- neighbors -----------------------------------------------------------------------

    def get_children(self, node_id: str, max_results: int = limits.DEFAULT_MAX_RESULTS) -> NeighborResult:
        """What a node contains or defines: directories, files, symbols, members."""
        return self._neighbors(node_id, "outgoing", _HIERARCHY, max_results)

    def get_parents(self, node_id: str, max_results: int = limits.DEFAULT_MAX_RESULTS) -> NeighborResult:
        """What contains or defines a node."""
        return self._neighbors(node_id, "incoming", _HIERARCHY, max_results)

    def get_outgoing(
        self, node_id: str, relationship_types: Collection[EdgeType] | None = None,
        max_results: int = limits.DEFAULT_MAX_RESULTS,
    ) -> NeighborResult:
        return self._neighbors(node_id, "outgoing", frozenset(relationship_types or _ALL_EDGES), max_results)

    def get_incoming(
        self, node_id: str, relationship_types: Collection[EdgeType] | None = None,
        max_results: int = limits.DEFAULT_MAX_RESULTS,
    ) -> NeighborResult:
        return self._neighbors(node_id, "incoming", frozenset(relationship_types or _ALL_EDGES), max_results)

    def find_callers(self, node_id: str, max_results: int = limits.DEFAULT_MAX_RESULTS) -> NeighborResult:
        """Symbols (or files, for module-level code) that call this node."""
        return self._neighbors(node_id, "incoming", _CALLS, max_results)

    def find_callees(self, node_id: str, max_results: int = limits.DEFAULT_MAX_RESULTS) -> NeighborResult:
        """What this node calls, including external and unresolved targets (node is null)."""
        return self._neighbors(node_id, "outgoing", _CALLS, max_results)

    def find_subclasses(self, node_id: str, max_results: int = limits.DEFAULT_MAX_RESULTS) -> NeighborResult:
        """Types that directly inherit from or implement this type."""
        return self._neighbors(node_id, "incoming", _TYPE_EDGES, max_results)

    def find_base_classes(self, node_id: str, max_results: int = limits.DEFAULT_MAX_RESULTS) -> NeighborResult:
        """Types this type directly inherits from or implements, including external and unresolved ones."""
        return self._neighbors(node_id, "outgoing", _TYPE_EDGES, max_results)

    def find_dependencies(self, node_id: str, max_results: int = limits.DEFAULT_MAX_RESULTS) -> NeighborResult:
        """What this node needs: imports and file dependencies for a file; calls, bases and references for a symbol."""
        return self._neighbors(node_id, "outgoing", _DEPENDENCIES, max_results)

    def find_dependents(self, node_id: str, max_results: int = limits.DEFAULT_MAX_RESULTS) -> NeighborResult:
        """What directly needs this node."""
        return self._neighbors(node_id, "incoming", _DEPENDENCIES, max_results)

    def _neighbors(self, node_id: str, direction: str, types: frozenset[EdgeType], max_results: int) -> NeighborResult:
        limits.check_limit("max_results", max_results, limits.MAX_RESULTS)
        node = self.graph.require_node(node_id)
        if direction == "outgoing":
            pairs = [(edge, self.graph.node(edge.target_id) if edge.target_id else None)
                     for edge in self.graph.outgoing(node_id, types)]
        else:
            pairs = [(edge, self.graph.node(edge.source_id)) for edge in self.graph.incoming(node_id, types)]
        pairs.sort(key=_neighbor_order)  # source order; external and unresolved targets last, by name
        edges = [edge for edge, _ in pairs]
        neighbors = [Neighbor(edge=edge, node=other) for edge, other in pairs[:max_results]]
        return NeighborResult(
            node=node,
            direction=direction,  # type: ignore[arg-type]
            relationship_types=_ordered(types),
            total=len(edges),
            truncated=len(edges) > max_results,
            results=neighbors,
        )

    # -- paths ---------------------------------------------------------------------------

    def find_path(
        self,
        source_id: str,
        target_id: str,
        max_depth: int = limits.DEFAULT_PATH_DEPTH,
        max_nodes: int = limits.DEFAULT_MAX_NODES,
        relationship_types: Collection[EdgeType] | None = None,
    ) -> PathResult:
        """The shortest directed path (fewest edges) from source to target, following resolved edges."""
        limits.check_limit("max_depth", max_depth, limits.MAX_DEPTH)
        limits.check_limit("max_nodes", max_nodes, limits.MAX_NODES)
        source = self.graph.require_node(source_id)
        target = self.graph.require_node(target_id)
        types = frozenset(relationship_types or _ALL_EDGES)

        def step(node_id: str) -> Iterable[tuple[GraphEdge, str]]:
            return ((edge, edge.target_id) for edge in self.graph.outgoing(node_id, types) if edge.target_id)

        search = algorithms.shortest_path(source.id, target.id, step, max_depth=max_depth, max_nodes=max_nodes)
        common = {"source_id": source.id, "target_id": target.id, "relationship_types": _ordered(types),
                  "explored_nodes": search.explored, "limit_reached": search.limit_reached}
        if search.path is None:
            return PathResult(found=False, **common)
        nodes = [source] + [self.graph.require_node(node_id) for _, node_id in search.path]
        edges = [edge for edge, _ in search.path]
        description = _describe(nodes, [edge.relationship_type for edge in edges])
        return PathResult(found=True, length=len(edges), nodes=nodes, edges=edges, description=description, **common)

    def find_dependency_path(
        self,
        source_id: str,
        target_id: str,
        max_depth: int = limits.DEFAULT_PATH_DEPTH,
        max_nodes: int = limits.DEFAULT_MAX_NODES,
    ) -> PathResult:
        """``find_path`` restricted to dependency relationships (imports, depends_on, calls, inheritance, references)."""
        return self.find_path(source_id, target_id, max_depth, max_nodes, _DEPENDENCIES)

    # -- impact --------------------------------------------------------------------------

    def get_impact(
        self,
        node_id: str,
        max_depth: int = limits.DEFAULT_IMPACT_DEPTH,
        max_nodes: int = limits.DEFAULT_MAX_NODES,
        max_results: int = limits.DEFAULT_MAX_RESULTS,
        include_members: bool = True,
    ) -> ImpactResult:
        """Potential impact: nodes that depend on this node, following dependency edges backwards.

        With ``include_members``, a change to a file or class also covers what it contains,
        so the callers of a class's methods count as affected by the class.
        """
        limits.check_limit("max_depth", max_depth, limits.MAX_DEPTH)
        limits.check_limit("max_nodes", max_nodes, limits.MAX_NODES)
        limits.check_limit("max_results", max_results, limits.MAX_RESULTS)
        root = self.graph.require_node(node_id)

        seeds = [root.id]
        member_limit: str | None = None
        if include_members:
            def members(node: str) -> Iterable[tuple[GraphEdge, str]]:
                return ((edge, edge.target_id) for edge in self.graph.outgoing(node, _HIERARCHY) if edge.target_id)

            contained = algorithms.reachable([root.id], members, max_depth=limits.MAX_DEPTH, max_nodes=max_nodes)
            seeds += [reached.node_id for reached in contained.reached]
            member_limit = contained.limit_reached

        def dependents(node: str) -> Iterable[tuple[GraphEdge, str]]:
            return ((edge, edge.source_id) for edge in self.graph.incoming(node, _DEPENDENCIES))

        traversal = algorithms.reachable(seeds, dependents, max_depth=max_depth, max_nodes=max_nodes)
        by_node = {reached.node_id: reached for reached in traversal.reached}
        seed_set = set(seeds)
        items: list[ImpactItem] = []
        for reached in traversal.reached[:max_results]:
            path = [reached.node_id]
            current = reached
            while current.toward not in seed_set:
                path.append(current.toward)
                current = by_node[current.toward]
            path.append(current.toward)
            items.append(ImpactItem(
                node=_summary(self.graph.require_node(reached.node_id)),
                depth=reached.depth,
                relationship_type=reached.edge.relationship_type,
                path=path,
            ))
        by_depth = Counter(reached.depth for reached in traversal.reached)
        return ImpactResult(
            node=_summary(root),
            relationship_types=_ordered(_DEPENDENCIES),
            included_members=len(seeds) - 1,
            total_affected=len(traversal.reached),
            truncated=len(traversal.reached) > max_results,
            limit_reached=traversal.limit_reached or ("max_nodes" if member_limit == "max_nodes" else None),
            by_depth=dict(sorted(by_depth.items())),
            potential_impact=items,
        )

    # -- cycles --------------------------------------------------------------------------

    def find_cycles(self, kind: CycleKind = CycleKind.FILES, max_results: int = limits.DEFAULT_MAX_RESULTS) -> CycleReport:
        """Groups of nodes that depend on each other in a loop (strongly connected components)."""
        limits.check_limit("max_results", max_results, limits.MAX_RESULTS)
        groups = self._cycle_groups(kind)
        return CycleReport(kind=kind, relationship_types=_ordered(_CYCLE_SCOPES[kind][1]), total=len(groups),
                           truncated=len(groups) > max_results, groups=groups[:max_results])

    def _cycle_groups(self, kind: CycleKind) -> list[CycleGroup]:
        if kind in self._cycles:
            return self._cycles[kind]
        files_only, types = _CYCLE_SCOPES[kind]
        if files_only:
            members = [node.id for node in self.graph.nodes_of_type(NodeType.FILE)]
        else:
            members = [node.id for node in self.graph.nodes() if node.node_type.is_symbol]
        member_set = set(members)
        successors: dict[str, list[str]] = {}
        for node_id in members:
            targets = [edge.target_id for edge in self.graph.outgoing(node_id, types)
                       if edge.target_id is not None and edge.target_id in member_set]
            if targets:
                successors[node_id] = list(dict.fromkeys(targets))

        groups: list[CycleGroup] = []
        for component in algorithms.strongly_connected_components(members, successors):
            if len(component) == 1 and component[0] not in successors.get(component[0], ()):
                continue  # a single node without a self-loop is not a cycle
            nodes = sorted((self.graph.require_node(node_id) for node_id in component), key=_position)
            cycle = algorithms.shortest_cycle(nodes[0].id, set(component), successors)
            hops = [self._hop_type(cycle[i], cycle[i + 1], types) for i in range(len(cycle) - 1)]
            groups.append(CycleGroup(
                kind=kind,
                size=len(component),
                nodes=[_summary(node) for node in nodes],
                cycle=cycle,
                cycle_relationships=hops,
                description=_describe([self.graph.require_node(node_id) for node_id in cycle], hops),
            ))
        groups.sort(key=lambda group: (-group.size, group.nodes[0].file_path or "", group.nodes[0].qualified_name))
        self._cycles[kind] = groups
        return groups

    def _hop_type(self, source: str, target: str, types: frozenset[EdgeType]) -> EdgeType:
        found = {edge.relationship_type for edge in self.graph.outgoing(source, types) if edge.target_id == target}
        return next(edge_type for edge_type in _EDGE_PREFERENCE if edge_type in found)

    # -- potential orphans -----------------------------------------------------------------

    def find_potential_orphans(self, max_results: int = limits.DEFAULT_MAX_RESULTS) -> OrphanReport:
        """Functions, methods, classes and files with no incoming static relationship.

        Conservative: symbols and files that are commonly used implicitly (decorated,
        special methods, constructors, tests, entry points, exported, possible
        overrides, nested functions, names that appear in unresolved calls...) are
        excluded and only counted. A reported node may still be used dynamically.
        """
        limits.check_limit("max_results", max_results, limits.MAX_RESULTS)
        if self._orphans is None:
            self._orphans = self._compute_orphans()
        items, excluded = self._orphans
        return OrphanReport(total=len(items), truncated=len(items) > max_results, excluded=excluded,
                            potentially_orphaned=items[:max_results])

    def _compute_orphans(self) -> tuple[list[OrphanItem], dict[str, int]]:
        unresolved_names: set[str] = set()
        unresolved_modules: set[str] = set()
        for edge in self.graph.edges():
            if edge.resolution is not TargetResolution.UNRESOLVED:
                continue
            target_name = str(edge.metadata.get("target_name", ""))
            if edge.relationship_type is EdgeType.IMPORTS:
                unresolved_modules.add(re.split(r"[./\\:]+", target_name.rstrip("/"))[-1])
            elif (match := _LAST_NAME.search(target_name)) is not None:
                unresolved_names.add(match.group(1))

        items: list[OrphanItem] = []
        excluded: Counter[str] = Counter()
        for node in self.graph.nodes():
            if node.node_type is NodeType.FILE:
                if node.metadata.get("category") != "programming" or self._is_used(node, _FILE_USE_EDGES):
                    continue
                reason = self._file_exclusion(node, unresolved_modules)
                if reason is None:
                    items.append(OrphanItem(node=_summary(node), reason="No file imports it and no other file's code uses its symbols."))
                else:
                    excluded[reason] += 1
            elif node.node_type in _ORPHAN_SYMBOL_TYPES:
                if self._is_used(node, _SYMBOL_USE_EDGES):
                    continue
                reason = self._symbol_exclusion(node, unresolved_names)
                if reason is None:
                    items.append(OrphanItem(node=_summary(node), reason="No incoming calls, references or inheritance were found."))
                else:
                    excluded[reason] += 1
        return items, dict(sorted(excluded.items()))

    def _is_used(self, node: GraphNode, types: frozenset[EdgeType]) -> bool:
        if any(edge.source_id != node.id for edge in self.graph.incoming(node.id, types)):
            return True
        if node.node_type is NodeType.CLASS:  # a class whose members are used is in use
            for edge in self.graph.outgoing(node.id, _HIERARCHY):
                if edge.target_id and any(use.source_id != edge.target_id
                                          for use in self.graph.incoming(edge.target_id, types)):
                    return True
        return False

    def _symbol_exclusion(self, node: GraphNode, unresolved_names: set[str]) -> str | None:
        metadata = node.metadata
        modifiers = set(metadata.get("modifiers", ()))
        parent = self.graph.node(metadata.get("parent_id") or "")
        name = node.name
        if metadata.get("decorators"):
            return "decorated"
        if name.startswith("__") and name.endswith("__"):
            return "special_method"
        if node.node_type is NodeType.METHOD and (name in _CONSTRUCTOR_NAMES or (parent is not None and name == parent.name)):
            return "constructor"
        if name == "main":
            return "entry_point"
        if _is_test_file(node.file_path or "") or name.startswith("test") or (node.node_type is NodeType.CLASS and name.startswith("Test")):
            return "test"
        if modifiers & {SymbolModifier.EXPORTED.value, SymbolModifier.DEFAULT_EXPORT.value}:
            return "exported"
        if modifiers & {SymbolModifier.ACCESSOR.value, SymbolModifier.ABSTRACT.value}:
            return "accessor_or_abstract"
        if node.node_type is NodeType.METHOD and parent is not None and (
            parent.node_type is NodeType.INTERFACE or self.graph.outgoing(parent.id, _TYPE_EDGES)
        ):
            return "may_override_inherited_member"
        if node.node_type is NodeType.FUNCTION and parent is not None and parent.node_type in (NodeType.FUNCTION, NodeType.METHOD):
            return "nested_function"
        if name in unresolved_names:
            return "name_in_unresolved_call"
        return None

    @staticmethod
    def _file_exclusion(node: GraphNode, unresolved_modules: set[str]) -> str | None:
        path = node.file_path or ""
        stem = posixpath.splitext(node.name)[0]
        if node.language not in _FILE_IMPORT_LANGUAGES:
            return "language_without_file_imports"
        if node.name in _ENTRY_FILE_NAMES or stem in _ENTRY_FILE_STEMS:
            return "entry_point_or_package"
        if _is_test_file(path):
            return "test"
        if stem in unresolved_modules:
            return "name_in_unresolved_import"
        return None

    # -- statistics ------------------------------------------------------------------------

    def get_statistics(self) -> GraphStatistics:
        if self._statistics is not None:
            return self._statistics
        graph = self.graph
        resolution = Counter(edge.resolution for edge in graph.edges())

        code_nodes = [node.id for node in graph.nodes()
                      if node.node_type.is_symbol or (node.node_type is NodeType.FILE and node.metadata.get("is_source"))]
        code_set = set(code_nodes)
        components = algorithms.UnionFind(code_nodes)
        for edge in graph.edges():
            if edge.target_id is not None and edge.source_id in code_set and edge.target_id in code_set:
                components.union(edge.source_id, edge.target_id)
        sizes = components.component_sizes()

        cycles = {kind.value: len(self._cycle_groups(kind)) for kind in CycleKind}
        structure_nodes = graph.count_of_type(NodeType.REPOSITORY) + graph.count_of_type(NodeType.DIRECTORY) \
            + graph.count_of_type(NodeType.FILE)
        self._statistics = GraphStatistics(
            repository_id=graph.repository_id,
            total_nodes=graph.node_count,
            total_edges=graph.edge_count,
            nodes_by_type={node_type.value: graph.count_of_type(node_type) for node_type in NodeType
                           if graph.count_of_type(node_type)},
            edges_by_type={edge_type.value: graph.count_of_edges(edge_type) for edge_type in EdgeType
                           if graph.count_of_edges(edge_type)},
            directories=graph.count_of_type(NodeType.DIRECTORY),
            files=graph.count_of_type(NodeType.FILE),
            symbols=graph.node_count - structure_nodes,
            resolved_edges=resolution[TargetResolution.INTERNAL],
            unresolved_edges=resolution[TargetResolution.UNRESOLVED],
            external_edges=resolution[TargetResolution.EXTERNAL],
            connected_components=len(sizes),
            largest_component=max(sizes, default=0),
            cycle_count=cycles[CycleKind.FILES.value] + cycles[CycleKind.SYMBOLS.value],
            cycles_by_kind=cycles,
            potentially_orphaned=self.find_potential_orphans(max_results=1).total,
        )
        return self._statistics


# -- helpers -------------------------------------------------------------------------------


def _search_result(nodes: list[GraphNode], max_results: int) -> NodeSearchResult:
    limits.check_limit("max_results", max_results, limits.MAX_RESULTS)
    return NodeSearchResult(total=len(nodes), truncated=len(nodes) > max_results, nodes=nodes[:max_results])


def _summary(node: GraphNode) -> NodeSummary:
    return NodeSummary(id=node.id, node_type=node.node_type, name=node.name, qualified_name=node.qualified_name,
                       file_path=node.file_path, start_line=node.start_line)


def _position(node: GraphNode) -> tuple[str, int, str]:
    return (node.file_path or node.qualified_name, node.start_line or 0, node.qualified_name)


def _neighbor_order(pair: tuple[GraphEdge, GraphNode | None]) -> tuple[int, str, int, int, str, str]:
    edge, node = pair
    if node is None:
        return (1, "", 0, 0, str(edge.metadata.get("target_name", "")), edge.relationship_type.value)
    return (0, node.file_path or node.qualified_name, node.start_line or 0, node.start_column or 0,
            node.qualified_name, edge.relationship_type.value)


def _ordered(types: Collection[EdgeType]) -> list[EdgeType]:
    return [edge_type for edge_type in EdgeType if edge_type in types]


def _describe(nodes: list[GraphNode], relationships: list[EdgeType]) -> str:
    parts = [nodes[0].qualified_name]
    for relationship, node in zip(relationships, nodes[1:]):
        parts.append(f"-{relationship.value}-> {node.qualified_name}")
    return " ".join(parts)


def _is_test_file(path: str) -> bool:
    segments = path.split("/")
    return _TEST_FILE.match(segments[-1]) is not None or any(segment in _TEST_DIRECTORIES for segment in segments[:-1])
