"""Build a ``KnowledgeGraph`` from an ``AnalysisResult``.

The builder never reads or parses source code: the Phase 1/2 analyzers already
did that. It only converts their results:

* nodes: one repository, every directory, every analyzed file, every symbol;
* ``contains``: repository/directory -> directory/file, and symbol -> nested symbol
  (Phase 2 ``parent_of``);
* ``defines``: file -> symbol declared at its top level (Phase 2 ``contains``);
* ``imports``: from every import record. Imports of external or unresolvable
  modules are kept as edges with a null target and the module name;
* ``calls``/``inherits``/``implements``/``references``/``uses``: Phase 2 edges,
  unchanged, including unresolved ones (null target, ``target_name`` as written);
* ``depends_on``: file -> file, when resolved calls, inheritance, implementation,
  references or uses go from one file's code to symbols defined in another file. The
  edge lists that evidence. Nothing else is derived, and nothing is guessed.
"""

from __future__ import annotations

import posixpath
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from app.graph import ids
from app.graph.knowledge_graph import KnowledgeGraph
from app.models.analysis import AnalysisResult, DirectoryInfo, FileInfo, Relationship
from app.models.enums import (
    SYMBOL_NODE_TYPES,
    Confidence,
    EdgeType,
    ImportResolution,
    NodeKind,
    NodeType,
    RelationshipType,
    TargetResolution,
)
from app.models.graph import GraphEdge, GraphNode
from app.models.symbols import Symbol

_ROOT_DIRECTORY = "."
_SYMBOL_EDGES = {
    RelationshipType.CALLS: EdgeType.CALLS,
    RelationshipType.INHERITS: EdgeType.INHERITS,
    RelationshipType.IMPLEMENTS: EdgeType.IMPLEMENTS,
    RelationshipType.REFERENCES: EdgeType.REFERENCES,
    RelationshipType.USES: EdgeType.USES,
}
_IMPORT_RESOLUTIONS = {
    ImportResolution.EXTERNAL: TargetResolution.EXTERNAL,
    ImportResolution.UNRESOLVED: TargetResolution.UNRESOLVED,
}


@dataclass
class _PendingEdge:
    relationship: EdgeType
    source_id: str
    target_id: str | None
    resolution: TargetResolution
    confidence: Confidence | None
    target_name: str | None = None
    lines: set[int] = field(default_factory=set)
    extra: dict[str, Any] = field(default_factory=dict)

    def to_edge(self) -> GraphEdge:
        metadata: dict[str, Any] = dict(self.extra)
        if self.target_name is not None:
            metadata["target_name"] = self.target_name
        if self.lines:
            metadata["lines"] = sorted(self.lines)
        return GraphEdge(
            id=ids.edge_id(self.relationship, self.source_id, self.target_id, self.resolution, self.target_name),
            source_id=self.source_id,
            target_id=self.target_id,
            relationship_type=self.relationship,
            resolved=self.target_id is not None,
            resolution=self.resolution,
            confidence=self.confidence,
            metadata=metadata,
        )


class _EdgeSet:
    """Collects edges and merges duplicates: one edge per (type, source, target)."""

    def __init__(self) -> None:
        self._edges: dict[str, _PendingEdge] = {}

    def add(
        self,
        relationship: EdgeType,
        source_id: str,
        target_id: str | None,
        *,
        resolution: TargetResolution = TargetResolution.INTERNAL,
        confidence: Confidence | None = None,
        target_name: str | None = None,
        lines: list[int] | tuple[int, ...] = (),
    ) -> _PendingEdge:
        key = ids.edge_id(relationship, source_id, target_id, resolution, target_name)
        pending = self._edges.get(key)
        if pending is None:
            pending = _PendingEdge(relationship, source_id, target_id, resolution, confidence, target_name)
            self._edges[key] = pending
        elif confidence is Confidence.CONFIRMED:
            pending.confidence = Confidence.CONFIRMED  # the strongest evidence wins
        pending.lines.update(lines)
        return pending

    def build(self) -> list[GraphEdge]:
        edges = [pending.to_edge() for pending in self._edges.values()]
        edges.sort(key=lambda edge: (edge.relationship_type.value, edge.source_id, edge.target_id or "", edge.id))
        return edges


class GraphBuilder:
    def build(self, analysis: AnalysisResult) -> KnowledgeGraph:
        repository_id = ids.repository_id(analysis.repository.path)
        file_ids = {file.path: ids.file_id(file.path) for file in analysis.files}
        symbols = {symbol.id: symbol for symbol in analysis.symbols}

        nodes = [_repository_node(analysis, repository_id)]
        nodes += [_directory_node(directory, repository_id) for directory in analysis.directories
                  if directory.path != _ROOT_DIRECTORY]
        symbol_counts = Counter(symbol.file_path for symbol in analysis.symbols)
        partial = set(analysis.statistics.symbols.partial_files)
        failed = set(analysis.statistics.symbols.failed_files)
        nodes += [
            _file_node(file, file_ids[file.path], repository_id, symbol_counts[file.path], partial, failed)
            for file in analysis.files
        ]
        nodes += [_symbol_node(symbol, repository_id) for symbol in analysis.symbols]

        edges = _EdgeSet()
        _add_filesystem_containment(edges, analysis, repository_id, file_ids)
        _add_imports(edges, analysis, file_ids)
        _add_symbol_relationships(edges, analysis.relationships, file_ids, symbols)
        return KnowledgeGraph(repository_id, nodes, edges.build())


# -- nodes ---------------------------------------------------------------------------------


def _repository_node(analysis: AnalysisResult, repository_id: str) -> GraphNode:
    summary = analysis.repository
    return GraphNode(
        id=repository_id,
        node_type=NodeType.REPOSITORY,
        name=summary.name,
        qualified_name=summary.name,
        repository_id=repository_id,
        metadata={
            "path": summary.path,
            "total_files": summary.total_files,
            "source_files": summary.source_files,
            "total_lines": summary.total_lines,
            "source_lines": summary.source_lines,
            "total_size_bytes": summary.total_size_bytes,
            "directory_count": summary.directory_count,
            "skipped_count": summary.skipped_count,
            "languages": {name: stats.files for name, stats in analysis.languages.items()},
            "analysis_schema_version": analysis.metadata.schema_version,
            "truncated": analysis.metadata.truncated,
        },
    )


def _directory_node(directory: DirectoryInfo, repository_id: str) -> GraphNode:
    return GraphNode(
        id=ids.directory_id(directory.path),
        node_type=NodeType.DIRECTORY,
        name=posixpath.basename(directory.path),
        qualified_name=directory.path,
        repository_id=repository_id,
        metadata={
            "path": directory.path,
            "depth": directory.depth,
            "file_count": directory.file_count,
            "source_file_count": directory.source_file_count,
            "line_count": directory.line_count,
            "size_bytes": directory.size_bytes,
            "total_file_count": directory.total_file_count,
        },
    )


def _file_node(
    file: FileInfo, node_id: str, repository_id: str, symbol_count: int, partial: set[str], failed: set[str]
) -> GraphNode:
    metadata: dict[str, Any] = {
        "extension": file.extension,
        "category": file.category.value,
        "is_source": file.is_source,
        "size_bytes": file.size_bytes,
        "lines": file.lines,
        "encoding": file.encoding,
        "symbol_count": symbol_count,
    }
    if file.path in partial:
        metadata["structure_status"] = "partial"
    elif file.path in failed:
        metadata["structure_status"] = "failed"
    return GraphNode(
        id=node_id,
        node_type=NodeType.FILE,
        name=file.name,
        qualified_name=file.path,
        repository_id=repository_id,
        file_path=file.path,
        language=file.language,
        metadata=metadata,
    )


def _symbol_node(symbol: Symbol, repository_id: str) -> GraphNode:
    metadata: dict[str, Any] = {"symbol_type": symbol.symbol_type.value, "parent_id": symbol.parent_id}
    if symbol.decorators:
        metadata["decorators"] = list(symbol.decorators)
    details = symbol.metadata.model_dump(mode="json")
    metadata.update({key: value for key, value in details.items() if value not in (None, [], {})})
    if symbol.metrics is not None:
        metadata["metrics"] = symbol.metrics.model_dump(mode="json")
    return GraphNode(
        id=symbol.id,  # Phase 2 ids are already deterministic
        node_type=SYMBOL_NODE_TYPES[symbol.symbol_type],
        name=symbol.name,
        qualified_name=symbol.qualified_name,
        repository_id=repository_id,
        file_path=symbol.file_path,
        language=symbol.language,
        start_line=symbol.start_line,
        end_line=symbol.end_line,
        start_column=symbol.start_column,
        end_column=symbol.end_column,
        metadata=metadata,
    )


# -- edges ---------------------------------------------------------------------------------


def _container_id(directory: str, repository_id: str) -> str:
    return repository_id if directory in ("", _ROOT_DIRECTORY) else ids.directory_id(directory)


def _add_filesystem_containment(
    edges: _EdgeSet, analysis: AnalysisResult, repository_id: str, file_ids: dict[str, str]
) -> None:
    for directory in analysis.directories:
        if directory.path != _ROOT_DIRECTORY:
            parent = _container_id(posixpath.dirname(directory.path), repository_id)
            edges.add(EdgeType.CONTAINS, parent, ids.directory_id(directory.path), confidence=Confidence.CONFIRMED)
    for file in analysis.files:
        parent = _container_id(posixpath.dirname(file.path), repository_id)
        edges.add(EdgeType.CONTAINS, parent, file_ids[file.path], confidence=Confidence.CONFIRMED)


def _add_imports(edges: _EdgeSet, analysis: AnalysisResult, file_ids: dict[str, str]) -> None:
    """Internal imports become file -> file edges (as in Phase 1); the others keep the module name."""
    for entry in analysis.dependencies:
        source = file_ids[entry.file]
        for record in entry.imports:
            if record.resolution is ImportResolution.INTERNAL:
                for target_path in record.resolved_paths:
                    if target_path == entry.file or target_path not in file_ids:
                        continue  # a self-import adds no dependency (Phase 1 drops it too)
                    edge = edges.add(EdgeType.IMPORTS, source, file_ids[target_path],
                                     confidence=Confidence.CONFIRMED, lines=[record.line])
                    specifiers = edge.extra.setdefault("specifiers", [])
                    if record.module not in specifiers:
                        specifiers.append(record.module)
            else:
                edges.add(EdgeType.IMPORTS, source, None, resolution=_IMPORT_RESOLUTIONS[record.resolution],
                          target_name=record.module, lines=[record.line])


def _add_symbol_relationships(
    edges: _EdgeSet, relationships: list[Relationship], file_ids: dict[str, str], symbols: dict[str, Symbol]
) -> None:
    evidence: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    confirmed: set[tuple[str, str]] = set()

    for relationship in relationships:
        kind = relationship.type
        if kind is RelationshipType.IMPORTS:
            continue  # built from the import records, with lines and external modules
        if kind is RelationshipType.CONTAINS:  # Phase 2: file -> top-level symbol
            edges.add(EdgeType.DEFINES, file_ids[relationship.source], relationship.target or "",
                      confidence=Confidence.CONFIRMED)
            continue
        if kind is RelationshipType.PARENT_OF:  # Phase 2: symbol -> nested symbol
            edges.add(EdgeType.CONTAINS, relationship.source, relationship.target or "",
                      confidence=Confidence.CONFIRMED)
            continue

        relationship_type = _SYMBOL_EDGES[kind]
        if relationship.source_kind is NodeKind.FILE:
            source_id, source_file = file_ids[relationship.source], relationship.source
        else:
            source_id, source_file = relationship.source, symbols[relationship.source].file_path
        if relationship.target is None:
            edges.add(relationship_type, source_id, None, resolution=relationship.resolution,
                      target_name=relationship.target_name, lines=relationship.lines)
            continue
        edges.add(relationship_type, source_id, relationship.target, confidence=relationship.confidence,
                  lines=relationship.lines)

        target_file = symbols[relationship.target].file_path
        if target_file != source_file:
            key = (source_file, target_file)
            evidence[key][relationship_type.value] += 1
            if relationship.confidence is Confidence.CONFIRMED:
                confirmed.add(key)

    for (source_file, target_file), counts in evidence.items():
        edge = edges.add(
            EdgeType.DEPENDS_ON, file_ids[source_file], file_ids[target_file],
            confidence=Confidence.CONFIRMED if (source_file, target_file) in confirmed else Confidence.INFERRED,
        )
        edge.extra["evidence"] = dict(sorted(counts.items()))
