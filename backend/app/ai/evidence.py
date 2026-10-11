"""Evidence: the facts TRACE established for one question, each traceable to the query that found it.

``EvidenceCollector`` turns Phase 4 query results (and Phase 3 statistics) into ``Evidence`` items
in an ``EvidenceStore``. Every item carries the repository, node and symbol ids, file and lines
where known, the relationship and its resolution, the query types that produced it and a
confidence. The same fact found by several queries is stored once with all its sources. The model
only ever sees evidence through these items, and citations are built from them.

Confidence says how certain the *fact* is, not how relevant it is (``relevance`` holds search
scores): 1.0 read directly from the analysis (a symbol, a file, a code line, a confirmed or
external relationship, statistics); 0.7 a relationship whose binding TRACE inferred; 0.6 a
potential consequence (impact, potentially orphaned code); 0.5 an unresolved relationship (the
call site is certain, its target is not).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from typing import Any

from app.ai.models import Evidence, EvidenceType
from app.ai.redaction import Redactor
from app.ai.source import is_sensitive_file
from app.graph.knowledge_graph import KnowledgeGraph
from app.models.enums import Confidence, NodeType, TargetResolution
from app.models.graph import GraphNode, GraphStatistics
from app.query.models import (
    CodeMatch,
    CycleResult,
    FileResult,
    FoundPath,
    ImpactedNode,
    OrphanResult,
    QueryResponse,
    RelationshipResult,
    SymbolResult,
)

FACT, INFERRED_BINDING, POTENTIAL, UNRESOLVED_TARGET = 1.0, 0.7, 0.6, 0.5
MAX_SIGNATURE_CHARS = 200


class EvidenceStore:
    """The evidence for one question, in the order it was found, deduplicated by fact."""

    def __init__(self, repository_id: str) -> None:
        self.repository_id = repository_id
        self._items: dict[str, Evidence] = {}
        self._keys: dict[tuple[Any, ...], str] = {}
        self._by_operation: dict[int, list[str]] = defaultdict(list)

    def add(self, key: tuple[Any, ...], operation: int, source_query: str, **fields: Any) -> str:
        existing = self._keys.get(key)
        if existing is not None:
            item = self._items[existing]
            if source_query not in item.source_queries:
                item.source_queries.append(source_query)
            if operation not in item.operations:
                item.operations.append(operation)
        else:
            existing = f"E{len(self._items) + 1}"
            self._items[existing] = Evidence(id=existing, repository_id=self.repository_id,
                                             source_queries=[source_query], operations=[operation], **fields)
            self._keys[key] = existing
        if existing not in self._by_operation[operation]:
            self._by_operation[operation].append(existing)
        return existing

    def get(self, evidence_id: str) -> Evidence | None:
        return self._items.get(evidence_id)

    def __len__(self) -> int:
        return len(self._items)

    def __iter__(self) -> Iterator[Evidence]:
        return iter(self._items.values())

    def __contains__(self, evidence_id: object) -> bool:
        return evidence_id in self._items

    def interleaved(self) -> list[Evidence]:
        """Every item once, taking each operation's results in turn (first of each, then second...),
        so one broad query cannot crowd out the others when the context is limited."""
        queues = [list(ids) for _, ids in sorted(self._by_operation.items())]
        seen: set[str] = set()
        ordered: list[Evidence] = []
        position = 0
        while any(position < len(queue) for queue in queues):
            for queue in queues:
                if position < len(queue) and queue[position] not in seen:
                    seen.add(queue[position])
                    ordered.append(self._items[queue[position]])
            position += 1
        return ordered


class EvidenceCollector:
    """Converts query results into evidence. Repository text is redacted on the way in."""

    def __init__(self, graph: KnowledgeGraph, store: EvidenceStore, redactor: Redactor) -> None:
        self._graph = graph
        self._store = store
        self._redactor = redactor
        self.sensitive_withheld = 0

    def from_response(self, response: QueryResponse, operation: int) -> list[str]:
        query = response.query.type.value
        found: list[str] = []
        for role, resolved in (("source", response.resolved_source), ("target", response.resolved_target)):
            if resolved is not None:
                evidence_id = self.node(resolved.node.node_id, operation, query)
                found.append(evidence_id)
                self._mark_query_role(evidence_id, f"{query}:{role}")
        for item in response.results:
            found.extend(self._result(item, operation, query))
        return list(dict.fromkeys(evidence_id for evidence_id in found if evidence_id))

    def _mark_query_role(self, evidence_id: str, role: str) -> None:
        """Record that a query resolved its target (or source) to this node. Kept across deduplication, so a
        conversation can tell what a question was about from what it found."""
        item = self._store.get(evidence_id)
        if item is not None:
            roles = item.details.setdefault("query_roles", [])
            if role not in roles:
                roles.append(role)

    def candidates(self, details: list[dict[str, Any]] | None, operation: int, query: str, why: str) -> list[str]:
        """Nodes listed by an ambiguous_target or target_not_found error, so a later round can pick one."""
        found = []
        for entry in details or []:
            node_id = entry.get("node_id") if isinstance(entry, dict) else None
            if isinstance(node_id, str):
                evidence_id = self.node(node_id, operation, query, note=why)
                if evidence_id:
                    found.append(evidence_id)
        return found

    def statistics(self, statistics: GraphStatistics, operation: int) -> str:
        counts = {
            "files": statistics.files, "directories": statistics.directories, "symbols": statistics.symbols,
            "nodes_by_type": statistics.nodes_by_type, "edges_by_type": statistics.edges_by_type,
            "unresolved_edges": statistics.unresolved_edges, "external_edges": statistics.external_edges,
            "cycle_count": statistics.cycle_count, "potentially_orphaned": statistics.potentially_orphaned,
        }
        summary = (f"The repository graph has {statistics.files} files, {statistics.symbols} symbols and "
                   f"{statistics.total_edges} relationships ({statistics.unresolved_edges} unresolved, "
                   f"{statistics.external_edges} external), {statistics.cycle_count} dependency cycles and "
                   f"{statistics.potentially_orphaned} potentially orphaned nodes.")
        return self._store.add(("statistics",), operation, "GET_STATISTICS", type=EvidenceType.STATISTICS,
                               summary=summary, confidence=FACT, details=counts)

    # -- nodes ------------------------------------------------------------------------------------

    def node(self, node_id: str, operation: int, query: str, *, relevance: float | None = None,
             match_type: str | None = None, note: str | None = None) -> str:
        node = self._graph.node(node_id)
        if node is None:
            return ""
        details: dict[str, Any] = {}
        if match_type:
            details["match_type"] = match_type
        if note:
            details["note"] = note
        return self._store.add(("node", node.id), operation, query, **self._node_fields(node), summary=self._describe(node),
                               confidence=FACT, relevance=relevance, details=details)

    def _node_fields(self, node: GraphNode) -> dict[str, Any]:
        if node.node_type.is_symbol:
            evidence_type = EvidenceType.SYMBOL
        elif node.node_type is NodeType.FILE:
            evidence_type = EvidenceType.FILE
        else:
            evidence_type = EvidenceType.DIRECTORY
        return {
            "type": evidence_type, "node_id": node.id, "symbol_id": node.id if node.node_type.is_symbol else None,
            "node_type": node.metadata.get("symbol_type") or node.node_type.value, "name": node.name,
            "qualified_name": node.qualified_name, "file_path": node.file_path, "language": node.language,
            "start_line": node.start_line if node.node_type.is_symbol else None,
            "end_line": node.end_line if node.node_type.is_symbol else None,
        }

    def _describe(self, node: GraphNode) -> str:
        kind = node.metadata.get("symbol_type") or node.node_type.value
        if node.node_type is NodeType.REPOSITORY:
            return "the repository root"
        if node.node_type is NodeType.DIRECTORY:
            return f"directory {node.qualified_name}"
        if node.node_type is NodeType.FILE:
            metadata = node.metadata
            facts = [str(fact) for fact in (node.language, f"{metadata.get('lines')} lines" if metadata.get("lines") else None,
                                             f"{metadata.get('symbol_count')} symbols" if metadata.get("symbol_count") else None)
                     if fact]
            return f"file {node.qualified_name}" + (f" ({', '.join(facts)})" if facts else "")
        where = node.file_path or "?"
        if node.start_line is not None:
            where += f":{node.start_line}" + (f"-{node.end_line}" if node.end_line and node.end_line != node.start_line else "")
        summary = f"{kind} {node.qualified_name} defined at {where}"
        signature = node.metadata.get("signature")
        if isinstance(signature, str) and signature:
            summary += f"; signature: {self._redactor.redact(signature[:MAX_SIGNATURE_CHARS])}"
        return summary

    # -- results ----------------------------------------------------------------------------------

    def _result(self, item: Any, operation: int, query: str) -> list[str]:
        if isinstance(item, (SymbolResult, FileResult)):
            return [self.node(item.node_id, operation, query, relevance=item.match_score, match_type=item.match_type)]
        if isinstance(item, RelationshipResult):
            return self._relationship(item, operation, query)
        if isinstance(item, FoundPath):
            return self._path(item, operation, query)
        if isinstance(item, ImpactedNode):
            return [self._impact(item, operation, query)]
        if isinstance(item, CycleResult):
            return [self._store.add(("cycle", tuple(node.node_id for node in item.nodes)), operation, query,
                                    type=EvidenceType.CYCLE, summary=item.reason, confidence=FACT,
                                    path=[step.name for step in item.cycle], details={"size": item.size})]
        if isinstance(item, OrphanResult):
            node = self._graph.node(item.node.node_id)
            fields = self._node_fields(node) if node else {}
            fields["type"] = EvidenceType.ORPHAN
            return [self._store.add(("orphan", item.node.node_id), operation, query, **fields, summary=item.reason,
                                    confidence=POTENTIAL)]
        if isinstance(item, CodeMatch):
            return self._code(item, operation, query)
        return []

    def _relationship(self, item: RelationshipResult, operation: int, query: str) -> list[str]:
        found = []
        if item.node is not None:  # the node reached, with its own location
            found.append(self.node(item.node.node_id, operation, query))
        unresolved = item.resolution is TargetResolution.UNRESOLVED
        if unresolved:
            confidence = UNRESOLVED_TARGET
        else:
            confidence = INFERRED_BINDING if item.confidence is Confidence.INFERRED else FACT
        lines = item.location.lines
        found.append(self._store.add(
            ("relationship", tuple(item.edge_ids)), operation, query,
            type=EvidenceType.UNRESOLVED if unresolved else EvidenceType.RELATIONSHIP,
            summary=item.reason, node_id=item.node.node_id if item.node else None,
            symbol_id=item.node.node_id if item.node and item.node.node_type.is_symbol else None,
            node_type=item.node.node_type.value if item.node else None, name=item.name,
            qualified_name=item.node.qualified_name if item.node else None,
            file_path=item.location.file_path, start_line=lines[0] if lines else None,
            end_line=lines[0] if lines else None, relationship=item.relationship, source_name=item.source.name,
            target_name=item.target.name, path=[step.name for step in item.path] if (item.depth or 0) > 1 else [],
            edge_ids=item.edge_ids, resolution=item.resolution, edge_confidence=item.confidence,
            confidence=confidence, details={"depth": item.depth, "direction": item.direction, "lines": lines[:10]},
        ))
        return found

    def _path(self, item: FoundPath, operation: int, query: str) -> list[str]:
        found = [self._store.add(("path", tuple(item.edge_ids)), operation, query, type=EvidenceType.PATH,
                                 summary=item.reason, path=[step.name for step in item.path], edge_ids=item.edge_ids,
                                 confidence=FACT, details={"length": item.depth})]
        found += [self.node(step.node_id, operation, query) for step in item.path if step.node_id]
        return found

    def _impact(self, item: ImpactedNode, operation: int, query: str) -> str:
        node = self._graph.node(item.node.node_id)
        fields = self._node_fields(node) if node else {}
        fields["type"] = EvidenceType.IMPACT
        return self._store.add(("impact", item.node.node_id), operation, query, **fields,
                               summary=f"POTENTIAL impact: {item.reason}", relationship=item.relationship,
                               path=[step.name for step in item.path], confidence=POTENTIAL,
                               details={"depth": item.depth})

    def _code(self, item: CodeMatch, operation: int, query: str) -> list[str]:
        if is_sensitive_file(item.file_path):
            self.sensitive_withheld += 1
            return []
        # The context lines and the match are consecutive lines: redact them as one block, so a private
        # key that begins in the context is recognized on the matching line too.
        block = [line.text for line in item.context_before] + [item.line_text] + [line.text for line in item.context_after]
        redacted = self._redactor.redact_lines(block)
        before = len(item.context_before)
        text = redacted[before]
        context = [f"{line.line}: {value}" for line, value in
                   zip([*item.context_before, *item.context_after], redacted[:before] + redacted[before + 1:])]
        return [self._store.add(
            ("code", item.file_path, item.line), operation, query, type=EvidenceType.CODE_MATCH,
            summary=f"{item.file_path}:{item.line} contains the searched text", node_id=item.file_id,
            file_path=item.file_path, language=item.language, start_line=item.line, end_line=item.line,
            text=text, context=context, confidence=FACT,
            details={"changed_since_analysis": item.changed_since_analysis} if item.changed_since_analysis else {},
        )]
