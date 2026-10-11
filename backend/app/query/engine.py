"""The query engine: runs one structured ``Query`` against one repository's knowledge graph.

    Repository Analyzer -> Code Intelligence -> Knowledge Graph -> QUERY ENGINE -> (future AI layer)

The engine sits on top of the graph layer. Impact, paths, cycles and potential orphans come
from Phase 3's ``GraphQueryService``; searches and relationship queries use the
``KnowledgeGraph`` indexes plus this package's ``SearchIndex``. The engine never parses source
code and never executes anything; only SEARCH_CODE reads files (see ``code_search``). There is
no natural-language interpretation: a query names its type, target and filters explicitly.
"""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field
from typing import Any

from app.core.exceptions import InvalidFilterError, InvalidQueryError, MissingTargetError
from app.graph import limits as graph_limits
from app.graph.query import GraphQueryService
from app.models.enums import DEPENDENCY_EDGE_TYPES, Confidence, EdgeType, NodeType, TargetResolution
from app.models.graph import CycleGroup, GraphEdge, GraphNode, ImpactItem
from app.query import limits
from app.query.cache import GraphQueryState
from app.query.catalog import ALL_EDGES, EDGE_PREFERENCE, SPECS, Family, QuerySpec, TargetRule
from app.query.code_search import CodeSearcher, TextQuery
from app.query.filters import NodeFilter, build_filter
from app.query.formatters import (
    describe,
    endpoint,
    file_result,
    location,
    named_endpoint,
    node_ref,
    step,
    symbol_result,
)
from app.query.index import SearchIndex
from app.query.models import (
    CycleResult,
    ImpactedNode,
    LimitName,
    OrphanResult,
    FoundPath,
    PathStep,
    Query,
    QueryExecution,
    QueryResponse,
    RelationshipResult,
    ResolvedTarget,
    SourceLocation,
)
from app.query.ranking import position_key
from app.query.search import Resolution, resolve_target, search
from app.query.traversal import Hop, hop_chain, shortest_paths, traverse

DEFAULT_MAX_FILE_SIZE_BYTES = 1_048_576
_CODE_EDGES = frozenset({EdgeType.CALLS, EdgeType.REFERENCES, EdgeType.USES})


@dataclass
class _Answer:
    """What a handler returns; ``execute`` wraps it in a ``QueryResponse``."""

    results: list[Any]  # already cut to max_results
    total: int
    resolved_target: ResolvedTarget | None = None
    resolved_source: ResolvedTarget | None = None
    limit_reached: LimitName | None = None
    summary: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    execution: dict[str, Any] = field(default_factory=dict)


class QueryEngine:
    def __init__(
        self,
        graph_query: GraphQueryService,
        state: GraphQueryState | None = None,
        *,
        max_file_size_bytes: int = DEFAULT_MAX_FILE_SIZE_BYTES,
    ) -> None:
        self._graph_query = graph_query
        self.graph = graph_query.graph
        self._state = state or GraphQueryState()
        self._code_searcher = CodeSearcher(max_file_size_bytes)
        self._handlers: dict[Family, Callable[[Query, QuerySpec, NodeFilter, SearchIndex], _Answer]] = {
            Family.SEARCH: self._search,
            Family.RELATIONSHIP: self._relationships,
            Family.PATH: self._path,
            Family.IMPACT: self._impact,
            Family.CYCLES: self._cycles,
            Family.ORPHANS: self._orphans,
            Family.UNRESOLVED: self._unresolved,
            Family.CODE: self._code,
        }

    def execute(self, query: Query) -> QueryResponse:
        clock = time.perf_counter()
        spec = SPECS[query.type]
        if query.repository_id is not None and query.repository_id != self.graph.repository_id:
            raise InvalidQueryError(
                f"query.repository_id {query.repository_id!r} is not the graph being queried "
                f"({self.graph.repository_id!r}). A query runs against exactly one repository."
            )
        index = self._state.index(self.graph)
        node_filter = build_filter(query, spec, index)
        normalized = _normalize(query, spec, node_filter, self.graph.repository_id)

        key = None if spec.family is Family.CODE else normalized.model_dump_json()
        if key is not None and (cached := self._state.cache.get(key)) is not None:
            execution = cached.execution.model_copy(update={"cached": True, "duration_ms": _elapsed(clock)})
            return cached.model_copy(update={"execution": execution})

        answer = self._handlers[spec.family](normalized, spec, node_filter, index)
        response = QueryResponse(
            query=normalized,
            repository_id=self.graph.repository_id,
            resolved_target=answer.resolved_target,
            resolved_source=answer.resolved_source,
            results=answer.results,
            total=answer.total,
            returned=len(answer.results),
            truncated=answer.total > len(answer.results),
            limit_reached=answer.limit_reached,
            summary=answer.summary,
            notes=answer.notes,
            execution=QueryExecution(duration_ms=_elapsed(clock), **answer.execution),
        )
        if key is not None:
            self._state.cache.put(key, response)
        return response

    # -- searches --------------------------------------------------------------------------

    def _search(self, query: Query, spec: QuerySpec, node_filter: NodeFilter, index: SearchIndex) -> _Answer:
        exact = spec.exact or query.options.exact
        assert spec.universe is not None
        outcome = search(self.graph, index, universe=spec.universe, text=query.target, exact_only=exact,
                         node_filter=node_filter)
        to_result = symbol_result if spec.universe == "symbols" else file_result
        results = [to_result(hit.node, hit.match, query.target) for hit in outcome.hits[:query.max_results]]
        notes = []
        if not outcome.hits and query.target is not None and exact:
            partial = "SEARCH_SYMBOLS" if spec.universe == "symbols" else "SEARCH_FILES"
            notes.append(f"No exact match for {query.target!r}. {partial} also finds partial matches.")
        return _Answer(
            results, len(outcome.hits),
            summary={
                "by_match_type": _counts(hit.match.match_type for hit in outcome.hits if hit.match),
                "by_node_type": _counts(hit.node.node_type.value for hit in outcome.hits),
            },
            notes=notes,
            execution={"index": outcome.index, "candidates_examined": outcome.examined},
        )

    # -- relationships -----------------------------------------------------------------------

    def _relationships(self, query: Query, spec: QuerySpec, node_filter: NodeFilter, index: SearchIndex) -> _Answer:
        assert query.target is not None and spec.anchors is not None and spec.direction is not None
        resolution = resolve_target(self.graph, index, query.target, spec.anchors, query.type.value)
        anchor = resolution.node
        types = frozenset(query.relationship_type) or spec.default_relationships(anchor.node_type)
        assert query.max_depth is not None
        traversal = traverse(
            self.graph, anchor.id, direction=spec.direction, types=types, max_depth=query.max_depth,
            max_nodes=query.max_nodes, include_external=query.include_external,
            include_unresolved=query.include_unresolved,
        )
        by_node = {hop.node_id: hop for hop in traversal.hops if hop.node_id is not None and hop.node_id != anchor.id}
        selected = [hop for hop in traversal.hops if self._hop_matches(hop, node_filter)]
        selected.sort(key=self._hop_order)
        outgoing = spec.direction == "outgoing"
        results = [self._relationship_result(hop, anchor, outgoing, by_node) for hop in selected[:query.max_results]]

        notes = []
        unresolved = sum(hop.resolution is TargetResolution.UNRESOLVED for hop in selected)
        if unresolved:
            notes.append(f"{unresolved} target(s) could not be resolved statically. They are listed with node null "
                         "and the name as written in the source, never guessed.")
        if not selected and types & _CODE_EDGES and anchor.language not in (None, "Python"):
            notes.append(f"TRACE extracts calls, references and uses from Python only, so {anchor.language} "
                         "code has none of these relationships.")
        if traversal.limit_reached:
            notes.append(_limit_note(traversal.limit_reached, query))
        return _Answer(
            results, len(selected), resolved_target=_resolved(query.target, resolution),
            limit_reached=traversal.limit_reached,
            summary={
                "direction": spec.direction,
                "relationship_types": [edge_type.value for edge_type in _ordered(types)],
                "by_depth": _counts(str(hop.depth) for hop in selected),
                "by_relationship": _counts(hop.relationships[0].value for hop in selected),
                "by_resolution": _counts(hop.resolution.value for hop in selected),
            },
            notes=notes,
            execution={"explored_nodes": traversal.explored},
        )

    def _hop_matches(self, hop: Hop, node_filter: NodeFilter) -> bool:
        if hop.node_id is None:
            return node_filter.matches_target_name(hop.target_name or "")
        return node_filter.matches(self.graph.require_node(hop.node_id))

    def _hop_order(self, hop: Hop) -> tuple[Any, ...]:
        """Nearest first; nodes in source order, then external and unresolved targets by name."""
        if hop.node_id is None:
            return (hop.depth, 1, "", 0, 0, hop.target_name or "", hop.resolution.value)
        return (hop.depth, 0, *position_key(self.graph.require_node(hop.node_id)))

    def _relationship_result(self, hop: Hop, anchor: GraphNode, outgoing: bool, by_node: dict[str, Hop]) -> RelationshipResult:
        node = self.graph.node(hop.node_id) if hop.node_id else None
        previous = self.graph.require_node(hop.previous)
        found = endpoint(node) if node else named_endpoint(hop.target_name or "", hop.resolution)
        source, target = (endpoint(previous), found) if outgoing else (found, endpoint(previous))
        source_node = previous if outgoing else node
        relationships = hop.relationships
        lines = sorted({line for edge in hop.edges for line in edge.metadata.get("lines", ())})
        path = self._hop_path(hop, anchor, outgoing, by_node)

        reason = f"{source.name} -{relationships[0].value}-> {target.name}"
        # Cite a line of the main relationship: the other relationships of the pair have lines of their own.
        main_lines = sorted(line for edge in hop.edges if edge.relationship_type is relationships[0]
                            for line in edge.metadata.get("lines", ()))
        if source_node is not None and source_node.file_path and (main_lines or lines):
            reason += f" at {source_node.file_path}:{(main_lines or lines)[0]}"
        if hop.depth > 1:
            reason += f" (depth {hop.depth}: {describe(path)})"
        if hop.resolution is TargetResolution.UNRESOLVED:
            reason += "; the target could not be resolved statically"
        elif hop.resolution is TargetResolution.EXTERNAL:
            reason += "; the target is outside the repository"
        return RelationshipResult(
            node=node_ref(node) if node else None,
            name=node.qualified_name if node else hop.target_name or "",
            relationship=relationships[0],
            relationships=relationships,
            direction="outgoing" if outgoing else "incoming",
            source=source,
            target=target,
            resolved=hop.resolution is TargetResolution.INTERNAL,
            resolution=hop.resolution,
            confidence=_confidence(hop.edges),
            location=SourceLocation(file_path=source_node.file_path if source_node else None,
                                    lines=lines[:limits.MAX_LOCATION_LINES]),
            depth=hop.depth,
            path=path,
            edge_ids=[edge.id for edge in hop.edges],
            reason=reason,
        )

    def _hop_path(self, hop: Hop, anchor: GraphNode, outgoing: bool, by_node: dict[str, Hop]) -> list[PathStep]:
        """The chain from the query target to this hop, written in edge direction."""
        chain = [hop] if hop.node_id == anchor.id else hop_chain(hop, by_node, anchor.id)

        def node_of(item: Hop) -> GraphNode | None:
            return self.graph.require_node(item.node_id) if item.node_id else None

        if outgoing:
            steps = [step(anchor, chain[0].relationships[0])]
            steps += [step(node_of(current), following.relationships[0])
                      for current, following in zip(chain, chain[1:])]
            steps.append(step(node_of(chain[-1]), None, chain[-1].target_name))
            return steps
        steps = [step(node_of(item), item.relationships[0]) for item in reversed(chain)]
        steps.append(step(anchor, None))
        return steps

    # -- paths -------------------------------------------------------------------------------

    def _path(self, query: Query, spec: QuerySpec, node_filter: NodeFilter, index: SearchIndex) -> _Answer:
        assert query.source is not None and query.target is not None and spec.anchors is not None
        assert query.max_depth is not None and query.max_results is not None
        source = resolve_target(self.graph, index, query.source, spec.anchors, query.type.value, role="source")
        target = resolve_target(self.graph, index, query.target, spec.anchors, query.type.value, role="target")
        types = frozenset(query.relationship_type) or None
        found = self._graph_query.find_path(source.node.id, target.node.id, query.max_depth, query.max_nodes, types)
        resolved = {"resolved_source": _resolved(query.source, source), "resolved_target": _resolved(query.target, target)}
        summary: dict[str, Any] = {
            "found": found.found,
            "relationship_types": [edge_type.value for edge_type in found.relationship_types],
            "explored_nodes": found.explored_nodes,
        }
        if not found.found:
            note = f"No path from {source.node.qualified_name} to {target.node.qualified_name}"
            note += (f" was found within {found.limit_reached}; a longer path may exist." if found.limit_reached
                     else " exists over these relationships.")
            return _Answer([], 0, limit_reached=found.limit_reached, summary=summary, notes=[note],
                           execution={"explored_nodes": found.explored_nodes}, **resolved)

        paths = [found.edges]
        if query.max_results > 1:  # more shortest paths of the same length, if any
            primary = _node_sequence(found.edges)
            alternatives = shortest_paths(self.graph, source.node.id, target.node.id, types or ALL_EDGES,
                                          max_depth=query.max_depth, max_nodes=query.max_nodes,
                                          limit=query.max_results + 1)
            paths += [edges for edges in alternatives if _node_sequence(edges) != primary]
        results = [self._path_result(source.node, edges) for edges in paths[:query.max_results]]
        summary["shortest_length"] = len(found.edges)
        return _Answer(results, len(paths), summary=summary, execution={"explored_nodes": found.explored_nodes},
                       **resolved)

    def _path_result(self, source: GraphNode, edges: list[GraphEdge]) -> FoundPath:
        nodes = [source] + [self.graph.require_node(edge.target_id or "") for edge in edges]
        steps = [step(node, edges[position].relationship_type if position < len(edges) else None)
                 for position, node in enumerate(nodes)]
        description = describe(steps)
        return FoundPath(
            depth=len(edges), path=steps, relationships=[edge.relationship_type for edge in edges],
            edge_ids=[edge.id for edge in edges], description=description,
            reason=f"{len(edges)}-step path: {description}",
        )

    # -- impact ------------------------------------------------------------------------------

    def _impact(self, query: Query, spec: QuerySpec, node_filter: NodeFilter, index: SearchIndex) -> _Answer:
        assert query.target is not None and spec.anchors is not None and query.max_depth is not None
        resolution = resolve_target(self.graph, index, query.target, spec.anchors, query.type.value)
        root = resolution.node
        report = self._graph_query.get_impact(root.id, query.max_depth, query.max_nodes, graph_limits.MAX_RESULTS,
                                              query.options.include_members)
        items = [item for item in report.potential_impact if node_filter.matches(self.graph.require_node(item.node.id))]
        affected = [self.graph.require_node(item.node.id) for item in items]
        files = sorted({node.file_path for node in affected if node.file_path})
        notes = [report.note.replace("Potential impact:", "POTENTIAL IMPACT:", 1)]
        if report.truncated:
            notes.append(f"More than {graph_limits.MAX_RESULTS:,} nodes are affected; the summary covers the first "
                         f"{graph_limits.MAX_RESULTS:,}.")
        if report.limit_reached:
            notes.append(_limit_note(report.limit_reached, query))
        return _Answer(
            [self._impact_result(item, root) for item in items[:query.max_results]],
            report.total_affected if not node_filter.active else len(items),
            resolved_target=_resolved(query.target, resolution),
            limit_reached=report.limit_reached,
            summary={
                "label": "POTENTIAL IMPACT",
                "affected_files": files[:limits.MAX_AFFECTED_FILES],
                "affected_file_count": len(files),
                "affected_symbol_count": sum(node.node_type.is_symbol for node in affected),
                "by_depth": _counts(str(item.depth) for item in items),
                "by_relationship": _counts(item.relationship_type.value for item in items),
                "included_members": report.included_members,
                "relationship_types": [edge_type.value for edge_type in report.relationship_types],
            },
            notes=notes,
        )

    def _impact_result(self, item: ImpactItem, root: GraphNode) -> ImpactedNode:
        node = self.graph.require_node(item.node.id)
        ids = item.path  # from this node to the changed node, or to one of its members
        steps = [step(self.graph.require_node(node_id),
                      self._relationship_between(node_id, ids[position + 1]) if position + 1 < len(ids) else None)
                 for position, node_id in enumerate(ids)]
        through = self.graph.require_node(ids[-1]) if ids[-1] != root.id else None
        reason = f"{describe(steps)} (depth {item.depth})"
        if through is not None:
            reason += f"; {through.qualified_name} is part of {root.qualified_name}"
        return ImpactedNode(node=node_ref(node), depth=item.depth, relationship=item.relationship_type, path=steps,
                            through=node_ref(through) if through else None, reason=reason)

    def _relationship_between(self, source: str, target: str) -> EdgeType | None:
        present = {edge.relationship_type for edge in self.graph.outgoing(source, DEPENDENCY_EDGE_TYPES)
                   if edge.target_id == target}
        return next((edge_type for edge_type in EDGE_PREFERENCE if edge_type in present), None)

    # -- cycles and potential orphans ----------------------------------------------------------

    def _cycles(self, query: Query, spec: QuerySpec, node_filter: NodeFilter, index: SearchIndex) -> _Answer:
        kind = query.options.cycle_kind
        report = self._graph_query.find_cycles(kind, graph_limits.MAX_RESULTS)
        groups = [group for group in report.groups if not node_filter.active
                  or any(node_filter.matches(self.graph.require_node(member.id)) for member in group.nodes)]
        assert query.max_results is not None
        return _Answer(
            [self._cycle_result(group) for group in groups[:query.max_results]],
            report.total if not node_filter.active else len(groups),
            summary={"cycle_kind": kind.value,
                     "relationship_types": [edge_type.value for edge_type in report.relationship_types]},
        )

    def _cycle_result(self, group: CycleGroup) -> CycleResult:
        members = [self.graph.require_node(member.id) for member in group.nodes]
        hops = group.cycle_relationships
        steps = [step(self.graph.require_node(node_id), hops[position] if position < len(hops) else None)
                 for position, node_id in enumerate(group.cycle)]
        what = "files" if members[0].node_type is NodeType.FILE else "symbols"
        return CycleResult(
            cycle_kind=group.kind, size=group.size, nodes=[node_ref(node) for node in members[:limits.MAX_CYCLE_NODES]],
            nodes_truncated=len(members) > limits.MAX_CYCLE_NODES, cycle=steps, description=group.description,
            reason=f"{group.size} {what} depend on each other: {group.description}",
        )

    def _orphans(self, query: Query, spec: QuerySpec, node_filter: NodeFilter, index: SearchIndex) -> _Answer:
        report = self._graph_query.find_potential_orphans(graph_limits.MAX_RESULTS)
        items = [item for item in report.potentially_orphaned if node_filter.matches(self.graph.require_node(item.node.id))]
        assert query.max_results is not None
        return _Answer(
            [self._orphan_result(self.graph.require_node(item.node.id), item.reason)
             for item in items[:query.max_results]],
            report.total if not node_filter.active else len(items),
            summary={"excluded": report.excluded},
            notes=[report.note],
        )

    @staticmethod
    def _orphan_result(node: GraphNode, reason: str) -> OrphanResult:
        return OrphanResult(node=node_ref(node),
                            reason=f"{node.node_type.value} {node.qualified_name} ({location(node)}) is potentially "
                                   f"orphaned: {reason}")

    # -- unresolved relationships ----------------------------------------------------------------

    def _unresolved(self, query: Query, spec: QuerySpec, node_filter: NodeFilter, index: SearchIndex) -> _Answer:
        types = frozenset(query.relationship_type) or spec.defaults or frozenset()
        needle = query.target.casefold() if query.target else None
        found: list[tuple[GraphNode, GraphEdge, str]] = []
        examined = 0
        for edge_type in _ordered(types):
            for edge in self.graph.edges_of_type(edge_type):  # the edge-type index
                examined += 1
                if edge.resolution is not TargetResolution.UNRESOLVED:
                    continue
                name = str(edge.metadata.get("target_name", ""))
                if needle is not None and needle not in name.casefold():
                    continue
                source = self.graph.require_node(edge.source_id)
                if node_filter.matches(source):
                    found.append((source, edge, name))
        found.sort(key=lambda item: (*position_key(item[0]), item[1].relationship_type.value, item[2]))
        assert query.max_results is not None
        return _Answer(
            [self._unresolved_result(source, edge, name) for source, edge, name in found[:query.max_results]],
            len(found),
            summary={
                "relationship_types": [edge_type.value for edge_type in _ordered(types)],
                "by_relationship": _counts(edge.relationship_type.value for _, edge, _ in found),
                "by_target_name": dict(Counter(name for _, _, name in found).most_common(20)),
            },
            notes=["Unresolved: TRACE could not determine the target statically (an unknown type, an instance "
                   "attribute, dynamic dispatch...). The target is shown as written in the source, never guessed."],
            execution={"candidates_examined": examined},
        )

    def _unresolved_result(self, source: GraphNode, edge: GraphEdge, name: str) -> RelationshipResult:
        lines = list(edge.metadata.get("lines", ()))
        where = f" at {source.file_path}:{lines[0]}" if source.file_path and lines else ""
        return RelationshipResult(
            node=node_ref(source), name=name, relationship=edge.relationship_type,
            relationships=[edge.relationship_type], direction="outgoing", source=endpoint(source),
            target=named_endpoint(name, TargetResolution.UNRESOLVED), resolved=False,
            resolution=TargetResolution.UNRESOLVED, confidence=None,
            location=SourceLocation(file_path=source.file_path, lines=lines[:limits.MAX_LOCATION_LINES]),
            depth=None, edge_ids=[edge.id],
            reason=f"{source.qualified_name} -{edge.relationship_type.value}-> {name} (unresolved){where}",
        )

    # -- code search -------------------------------------------------------------------------------

    def _code(self, query: Query, spec: QuerySpec, node_filter: NodeFilter, index: SearchIndex) -> _Answer:
        assert query.target is not None and query.max_results is not None
        repository_path = self.graph.repository.metadata.get("path")
        if not repository_path:
            raise InvalidQueryError("This graph does not record its repository path, so its files cannot be searched.")
        files = self._code_files(query, node_filter, index)
        options = query.options
        text_query = TextQuery(query.target, options.exact, options.case_sensitive, options.whole_word,
                               options.context_lines)
        outcome = self._code_searcher.search(repository_path, files, text_query, query.max_results)
        notes = []
        if outcome.changed_files:
            notes.append(f"{outcome.changed_files} file(s) changed since the graph was built. Their text is read "
                         "from disk now, so line numbers may not match the graph's symbols.")
        if outcome.limit_reached:
            notes.append(f"The search stopped at {outcome.limit_reached} ({limits.CODE_SEARCH_MAX_FILES:,} files or "
                         f"{limits.CODE_SEARCH_MAX_BYTES // (1024 * 1024)} MiB). total counts the matches found so far; "
                         "narrow the search with filters.")
        return _Answer(
            outcome.matches, outcome.total, limit_reached=outcome.limit_reached,
            summary={
                "mode": "phrase" if len(text_query.terms) == 1 else "all_terms",
                "terms": text_query.terms,
                "files_considered": len(files),
                "files_with_matches": outcome.files_with_matches,
                "files_skipped": dict(sorted(outcome.skipped.items())),
                "files_changed_since_analysis": outcome.changed_files,
            },
            notes=notes,
            execution={"files_scanned": outcome.files_scanned, "bytes_scanned": outcome.bytes_scanned},
        )

    def _code_files(self, query: Query, node_filter: NodeFilter, index: SearchIndex) -> list[GraphNode]:
        """The analyzed files to read, chosen through the indexes, in path order."""
        if node_filter.file_path is not None:
            candidates: Iterable[GraphNode] = index.files_matching(node_filter.file_path)
        elif node_filter.directory is not None:
            candidates = index.file_nodes_under(node_filter.directory)
        else:
            candidates = self.graph.nodes_of_type(NodeType.FILE)
        files = [file for file in candidates if file.node_type is NodeType.FILE and node_filter.matches(file)
                 and (query.options.include_non_source or file.metadata.get("is_source"))]
        files.sort(key=lambda file: file.qualified_name)
        return files


# -- normalization -------------------------------------------------------------------------------


def _normalize(query: Query, spec: QuerySpec, node_filter: NodeFilter, repository_id: str) -> Query:
    """Check the query against its type and fill in defaults. The result is also the cache key."""
    name = query.type.value
    if spec.family is Family.PATH and (query.source is None or query.target is None):
        raise MissingTargetError("FIND_PATH needs a source (where the path starts) and a target (where it ends).")
    if spec.target is TargetRule.REQUIRED and query.target is None:
        raise MissingTargetError(f"{name} needs a target.")
    if spec.target is TargetRule.NONE and query.target is not None:
        raise InvalidQueryError(f"{name} takes no target; use filters to narrow it.")
    if spec.family is not Family.PATH and query.source is not None:
        raise InvalidQueryError("source only applies to FIND_PATH.")
    if spec.family is Family.SEARCH and query.target is None and spec.node_types is None and not node_filter.active:
        raise MissingTargetError(f"{name} needs a target or at least one filter.")
    if spec.family is Family.CODE and query.target is not None and len(query.target) > limits.MAX_CODE_SEARCH_LENGTH:
        raise InvalidQueryError(f"SEARCH_CODE text is limited to {limits.MAX_CODE_SEARCH_LENGTH} characters.")

    relationships = frozenset(query.relationship_type)
    if relationships and not spec.relationships:
        raise InvalidFilterError(f"relationship_type does not apply to {name}.")
    if relationships - spec.relationships:
        allowed = ", ".join(edge_type.value for edge_type in _ordered(spec.relationships))
        rejected = ", ".join(edge_type.value for edge_type in _ordered(relationships - spec.relationships))
        raise InvalidFilterError(f"{name} follows {allowed}; it cannot follow {rejected}.")

    traverses = spec.default_depth is not None
    filters = query.filters.model_copy(update={
        "directory": node_filter.directory,
        "exclude_directories": list(node_filter.exclude_directories),
        "extension": sorted(node_filter.extensions),
    })
    return query.model_copy(update={
        "repository_id": repository_id,
        "node_type": [node_type for node_type in NodeType if node_type in node_filter.node_types],
        "relationship_type": _ordered(relationships),
        "language": sorted(node_filter.languages),
        "file_path": node_filter.file_path,
        "max_depth": (query.max_depth or spec.default_depth) if traverses else None,
        "max_results": query.max_results or spec.default_max_results,
        "filters": filters,
    })


# -- helpers ---------------------------------------------------------------------------------------


def _resolved(text: str, resolution: Resolution) -> ResolvedTarget:
    return ResolvedTarget(input=text, node=node_ref(resolution.node), match_type=resolution.match_type,
                          reason=resolution.reason)


def _confidence(edges: Iterable[GraphEdge]) -> Confidence | None:
    found = {edge.confidence for edge in edges}
    if Confidence.CONFIRMED in found:
        return Confidence.CONFIRMED
    return Confidence.INFERRED if Confidence.INFERRED in found else None


def _node_sequence(edges: list[GraphEdge]) -> tuple[str | None, ...]:
    return tuple(edge.target_id for edge in edges)


def _ordered(types: Collection[EdgeType]) -> list[EdgeType]:
    return [edge_type for edge_type in EdgeType if edge_type in types]


def _counts(values: Iterable[str]) -> dict[str, int]:
    return dict(sorted(Counter(values).items()))


def _limit_note(limit: str, query: Query) -> str:
    if limit == "max_depth":
        return f"Stopped at max_depth={query.max_depth}: more results exist further away."
    return f"Stopped at max_nodes={query.max_nodes:,}: the traversal visited as many nodes as allowed."


def _elapsed(clock: float) -> float:
    return round((time.perf_counter() - clock) * 1000, 2)
