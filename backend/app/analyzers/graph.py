"""The code graph's structural edges.

Phase 1: file-to-file ``imports`` edges built from resolved imports.
Phase 2: symbol containment. ``contains`` connects a file to the symbols
declared at its top level and ``parent_of`` connects a symbol to the symbols
declared directly inside it, so file -> class -> method -> nested function
forms a tree. Calls, inheritance and references come from ``app.analyzers.linking``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable

from app.models.analysis import DependencyHotspot, FileDependencies, Relationship
from app.models.enums import NodeKind, RelationshipType
from app.models.symbols import Symbol


class DependencyGraph:
    def __init__(self, relationships: list[Relationship]) -> None:
        self.relationships = relationships
        self._dependencies: dict[str, set[str]] = defaultdict(set)
        self._dependents: dict[str, set[str]] = defaultdict(set)
        for edge in relationships:
            self._dependencies[edge.source].add(edge.target)
            self._dependents[edge.target].add(edge.source)

    @classmethod
    def from_dependencies(cls, dependencies: Iterable[FileDependencies]) -> DependencyGraph:
        """Build edges from internal imports. Duplicate edges are merged and self-imports dropped."""
        specifiers: dict[tuple[str, str], list[str]] = {}
        for file_deps in dependencies:
            for record in file_deps.imports:
                for target in record.resolved_paths:
                    if target == file_deps.file:
                        continue
                    edge_specifiers = specifiers.setdefault((file_deps.file, target), [])
                    if record.module not in edge_specifiers:
                        edge_specifiers.append(record.module)
        relationships = [
            Relationship(source=source, target=target, type=RelationshipType.IMPORTS, specifiers=specs)
            for (source, target), specs in sorted(specifiers.items())
        ]
        return cls(relationships)

    def dependencies_of(self, path: str) -> set[str]:
        """Files that ``path`` imports."""
        return set(self._dependencies.get(path, ()))

    def dependents_of(self, path: str) -> set[str]:
        """Files that import ``path``."""
        return set(self._dependents.get(path, ()))

    def hotspots(self, limit: int) -> list[DependencyHotspot]:
        """The most-imported files, by number of distinct importers."""
        ranked = sorted(self._dependents.items(), key=lambda item: (-len(item[1]), item[0]))
        return [
            DependencyHotspot(path=path, imported_by=len(importers), imports=len(self._dependencies.get(path, ())))
            for path, importers in ranked[:limit]
        ]


def containment_relationships(symbols: Iterable[Symbol]) -> list[Relationship]:
    """``contains`` (file -> top-level symbol) and ``parent_of`` (symbol -> child) edges, in symbol order."""
    contains: list[Relationship] = []
    parent_of: list[Relationship] = []
    for symbol in symbols:
        if symbol.parent_id is None:
            contains.append(
                Relationship(
                    source=symbol.file_path,
                    target=symbol.id,
                    type=RelationshipType.CONTAINS,
                    source_kind=NodeKind.FILE,
                    target_kind=NodeKind.SYMBOL,
                )
            )
        else:
            parent_of.append(
                Relationship(
                    source=symbol.parent_id,
                    target=symbol.id,
                    type=RelationshipType.PARENT_OF,
                    source_kind=NodeKind.SYMBOL,
                    target_kind=NodeKind.SYMBOL,
                )
            )
    return contains + parent_of
