"""Secondary indexes for the query engine, built once per graph.

The Phase 3 ``KnowledgeGraph`` already indexes nodes by id, exact name, exact qualified name,
file and type, and edges by source, target and type. Ranked search and filtering also need:

* ``exact keys``: case-folded names, qualified names, qualified-name suffixes (``B.c`` for
  ``A.B.c``), paths, path suffixes and file stems -> nodes. Every exact match type is a lookup here;
* ``scan keys``: the distinct case-folded names, qualified names and paths. A substring search
  tests each distinct key once (not each node, and never the edges);
* files sorted by path, with running node counts, so a directory is a contiguous range;
* nodes by language.

The graph never changes, so the index is never updated: a rebuilt graph gets a new index.
"""

from __future__ import annotations

import posixpath
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Iterable
from itertools import accumulate
from typing import Literal

from app.graph.knowledge_graph import KnowledgeGraph
from app.models.enums import NodeType
from app.models.graph import GraphNode
from app.query.ranking import normalize_path_text

Universe = Literal["symbols", "files", "all"]


class SearchIndex:
    def __init__(self, graph: KnowledgeGraph) -> None:
        exact: dict[Universe, dict[str, list[GraphNode]]] = {"symbols": defaultdict(list), "files": defaultdict(list),
                                                              "all": defaultdict(list)}
        scan: dict[Universe, dict[str, list[GraphNode]]] = {"symbols": defaultdict(list), "files": defaultdict(list)}
        by_language: dict[str, list[GraphNode]] = defaultdict(list)
        files_by_path: dict[str, GraphNode] = {}

        for node in graph.nodes():
            if node.node_type.is_symbol:
                universe: Universe | None = "symbols"
                keys = _symbol_keys(node)
                scan_keys = {node.name.casefold(), node.qualified_name.casefold()}
            else:
                universe = "files" if node.node_type is NodeType.FILE else None
                keys = _path_keys(node)
                scan_keys = {node.name.casefold(), node.qualified_name.casefold()}
                if node.node_type is NodeType.FILE:
                    files_by_path[node.qualified_name] = node
            for key in keys:
                exact["all"][key].append(node)
                if universe is not None:
                    exact[universe][key].append(node)
            if universe is not None:
                for key in scan_keys:
                    scan[universe][key].append(node)
            if node.language and (node.node_type.is_symbol or node.node_type is NodeType.FILE):
                by_language[node.language].append(node)

        self._graph = graph
        self._exact = {universe: dict(index) for universe, index in exact.items()}
        self._scan = {universe: dict(index) for universe, index in scan.items()}
        self._by_language = dict(by_language)
        self._language_names = {name.casefold(): name for name in self._by_language}
        self._files_by_path = files_by_path
        self._file_paths = file_paths = sorted(files_by_path)
        # _counts[i] = nodes (file node + symbols) in the first i files, for O(log n) directory sizes.
        self._counts = [0, *accumulate(len(graph.nodes_in_file(path)) for path in file_paths)]

    # -- text lookups ----------------------------------------------------------------------

    def exact_candidates(self, universe: Universe, text: str) -> list[GraphNode]:
        """Nodes whose name, qualified name, path, suffix or stem equals ``text``, ignoring case."""
        index = self._exact[universe]
        found = list(index.get(text.casefold(), ()))
        normalized = normalize_path_text(text)
        if normalized != text:
            found += index.get(normalized.casefold(), ())
        return _unique(found)

    def substring_candidates(self, universe: Literal["symbols", "files"], text: str) -> list[GraphNode]:
        """Nodes whose name, qualified name or path contains ``text``, ignoring case."""
        needles = {text.casefold(), normalize_path_text(text).casefold()} if universe == "files" else {text.casefold()}
        found: list[GraphNode] = []
        for key, nodes in self._scan[universe].items():
            if any(needle in key for needle in needles):
                found.extend(nodes)
        return _unique(found)

    def scan_size(self, universe: Literal["symbols", "files"]) -> int:
        return len(self._scan[universe])

    # -- languages -------------------------------------------------------------------------

    def language_names(self) -> list[str]:
        """Languages of this repository's files and symbols, sorted."""
        return sorted(self._by_language)

    def canonical_language(self, name: str) -> str | None:
        return self._language_names.get(name.casefold())

    def nodes_in_language(self, language: str) -> tuple[GraphNode, ...]:
        return tuple(self._by_language.get(language, ()))

    # -- files and directories ---------------------------------------------------------------

    def files_matching(self, path: str) -> list[GraphNode]:
        """File nodes at this exact path, or else whose path ends with ``/path``."""
        exact = [node for node in self._graph.nodes_with_qualified_name(path) if node.node_type is NodeType.FILE]
        if exact:
            return exact
        return [node for node in self._exact["files"].get(path.casefold(), ())
                if node.qualified_name.endswith("/" + path)]

    def _range(self, directory: str) -> tuple[int, int]:
        if directory in ("", "."):
            return 0, len(self._file_paths)
        prefix = directory.rstrip("/") + "/"
        # Every path with the prefix sorts between "dir/" and "dir0" ("0" follows "/").
        return bisect_left(self._file_paths, prefix), bisect_left(self._file_paths, prefix[:-1] + "0")

    def count_under(self, directory: str) -> int:
        low, high = self._range(directory)
        return self._counts[high] - self._counts[low]

    def files_under(self, directory: str) -> list[str]:
        low, high = self._range(directory)
        return self._file_paths[low:high]

    def file_nodes_under(self, directory: str) -> list[GraphNode]:
        return [self._files_by_path[path] for path in self.files_under(directory)]

    def nodes_under(self, directory: str) -> Iterable[GraphNode]:
        """File nodes and symbols in files under ``directory`` (recursively)."""
        for path in self.files_under(directory):
            yield from self._graph.nodes_in_file(path)


def _symbol_keys(node: GraphNode) -> set[str]:
    qualified = node.qualified_name.casefold()
    keys = {node.name.casefold(), qualified}
    parts = qualified.split(".")
    keys.update(".".join(parts[index:]) for index in range(1, len(parts) - 1))
    return keys


def _path_keys(node: GraphNode) -> set[str]:
    path = node.qualified_name.casefold()
    keys = {node.name.casefold(), path}
    parts = path.split("/")
    keys.update("/".join(parts[index:]) for index in range(1, len(parts) - 1))
    if node.node_type is NodeType.FILE:
        stem = posixpath.splitext(node.name)[0].casefold()
        if stem:
            keys.add(stem)
    return keys


def _unique(nodes: Iterable[GraphNode]) -> list[GraphNode]:
    seen: set[str] = set()
    unique: list[GraphNode] = []
    for node in nodes:
        if node.id not in seen:
            seen.add(node.id)
            unique.append(node)
    return unique
