"""Symbol and file search, and resolving a query's target text to exactly one node.

Search picks the most selective index for the query (its *plan*), checks each candidate
against the filters and classifies it against the search text with ``ranking.classify``.
Candidate generation only narrows the work: the filters and ``classify`` alone decide what
matches, so every plan returns the same results.

Target resolution never guesses. The target is a node id, or it is matched with the exact
match types only (no prefixes or substrings), best tier first. Several equally good matches
are an ``ambiguous_target`` error that lists them; no match is ``target_not_found`` with the
closest partial matches as suggestions.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from itertools import chain
from typing import Literal

from app.core.exceptions import AmbiguousTargetError, InvalidTargetError, NodeNotFoundError, TargetNotFoundError
from app.graph.knowledge_graph import KnowledgeGraph
from app.models.enums import NodeType
from app.models.graph import GraphNode
from app.query import limits
from app.query.catalog import SYMBOL_NODE_TYPES, describe_types
from app.query.filters import NodeFilter
from app.query.formatters import candidate
from app.query.index import SearchIndex
from app.query.ranking import Match, classify, normalize_path_text, position_key, rank_key

_NODE_ID = re.compile(r"^(?:repo|dir|file|symbol)_[0-9a-f]{16}$")
_ROOT_TARGETS = frozenset({".", "/", "./"})


@dataclass(frozen=True)
class SearchHit:
    node: GraphNode
    match: Match | None  # None when the node was listed by filters alone (no search text)


@dataclass(frozen=True)
class SearchOutcome:
    hits: list[SearchHit]
    index: str  # the plan: which index produced the candidates
    examined: int  # candidates checked


def search(
    graph: KnowledgeGraph,
    index: SearchIndex,
    *,
    universe: Literal["symbols", "files"],
    text: str | None,
    exact_only: bool,
    node_filter: NodeFilter,
) -> SearchOutcome:
    """Nodes of ``universe`` that meet ``node_filter`` and (if given) match ``text``, best first."""
    types = node_filter.node_types or (SYMBOL_NODE_TYPES if universe == "symbols" else frozenset({NodeType.FILE}))
    plans: list[tuple[str, int, Callable[[], Iterable[GraphNode]]]] = []
    if text is not None:
        if exact_only:
            found = index.exact_candidates(universe, text)
            plans.append(("exact_text", len(found), lambda: found))
        else:
            plans.append(("text_scan", index.scan_size(universe), lambda: index.substring_candidates(universe, text)))
    if node_filter.qualified_name is not None:
        by_qualified = graph.nodes_with_qualified_name(node_filter.qualified_name)
        plans.append(("qualified_name", len(by_qualified), lambda: by_qualified))
    if node_filter.name is not None:
        by_name = graph.nodes_named(node_filter.name)
        plans.append(("name", len(by_name), lambda: by_name))
    if node_filter.file_path is not None:
        paths = [file.qualified_name for file in index.files_matching(node_filter.file_path)]
        plans.append(("file", sum(len(graph.nodes_in_file(path)) for path in paths),
                      lambda: chain.from_iterable(graph.nodes_in_file(path) for path in paths)))
    if node_filter.directory is not None:
        directory = node_filter.directory
        plans.append(("directory", index.count_under(directory), lambda: index.nodes_under(directory)))
    ordered_types = [node_type for node_type in NodeType if node_type in types]
    plans.append(("node_type", sum(graph.count_of_type(node_type) for node_type in ordered_types),
                  lambda: chain.from_iterable(graph.nodes_of_type(node_type) for node_type in ordered_types)))
    if node_filter.languages:
        languages = sorted(node_filter.languages)
        plans.append(("language", sum(len(index.nodes_in_language(language)) for language in languages),
                      lambda: chain.from_iterable(index.nodes_in_language(language) for language in languages)))
    plan, _, produce = min(plans, key=lambda entry: entry[1])  # the first of the smallest

    hits: list[SearchHit] = []
    seen: set[str] = set()
    for node in produce():
        if node.id in seen:
            continue
        seen.add(node.id)
        if node.node_type not in types or not node_filter.matches(node):
            continue
        match = None
        if text is not None:
            match = classify(node, text, case_sensitive=node_filter.case_sensitive, exact_only=exact_only)
            if match is None:
                continue
        hits.append(SearchHit(node, match))
    if text is not None:
        hits.sort(key=lambda hit: rank_key(hit.node, hit.match))  # type: ignore[arg-type]
    else:
        hits.sort(key=lambda hit: position_key(hit.node))
    return SearchOutcome(hits, plan, len(seen))


# -- target resolution -------------------------------------------------------------------------


@dataclass(frozen=True)
class Resolution:
    node: GraphNode
    match_type: str
    reason: str


def resolve_target(
    graph: KnowledgeGraph, index: SearchIndex, text: str, allowed: frozenset[NodeType], query_name: str,
    role: str = "target",
) -> Resolution:
    """Resolve ``text`` to exactly one node whose type is in ``allowed``."""
    node = graph.node(text)
    if node is not None:
        _check_kind(node, allowed, query_name, role)
        return Resolution(node, "node_id", f"{role} is the node id {text!r}")
    if _NODE_ID.match(text):
        raise NodeNotFoundError(f"No node {text!r} in this repository's graph.")
    if text in _ROOT_TARGETS:
        _check_kind(graph.repository, allowed, query_name, role)
        return Resolution(graph.repository, "repository_root", f"{role} {text!r} is the repository root")
    if "::" in text:
        return _resolve_in_file(graph, index, text, allowed, query_name, role)
    return _pick(index.exact_candidates("all", text), text, allowed, query_name, role, index)


def _resolve_in_file(
    graph: KnowledgeGraph, index: SearchIndex, text: str, allowed: frozenset[NodeType], query_name: str, role: str,
) -> Resolution:
    """``path::QualifiedName``: a symbol inside one file."""
    file_text, symbol_text = (part.strip() for part in text.split("::", 1))
    files = index.files_matching(normalize_path_text(file_text))
    if not files:
        raise TargetNotFoundError(f"No file matches {file_text!r} in {role} {text!r}.")
    if len(files) > 1:
        raise AmbiguousTargetError(f"{file_text!r} matches {len(files)} files; give a longer path.",
                                   details=[candidate(file) for file in files[:limits.MAX_CANDIDATES]])
    file = files[0]
    if not symbol_text:
        _check_kind(file, allowed, query_name, role)
        return Resolution(file, "exact_path", f"{role} is the file {file.qualified_name}")
    symbols = [node for node in graph.nodes_in_file(file.qualified_name) if node.node_type.is_symbol]
    resolution = _pick(symbols, symbol_text, allowed, query_name, role, None)
    return Resolution(resolution.node, resolution.match_type, f"{resolution.reason} in {file.qualified_name}")


def _pick(
    candidates: Iterable[GraphNode], text: str, allowed: frozenset[NodeType], query_name: str, role: str,
    index: SearchIndex | None,
) -> Resolution:
    tiers: dict[float, list[tuple[GraphNode, Match]]] = defaultdict(list)
    for node in candidates:
        match = classify(node, text, exact_only=True)
        if match is not None:
            tiers[match.score].append((node, match))
    wrong_kind: list[GraphNode] = []
    for score in sorted(tiers, reverse=True):
        fitting = sorted(((node, match) for node, match in tiers[score] if node.node_type in allowed),
                         key=lambda pair: position_key(pair[0]))
        if len(fitting) == 1:
            node, match = fitting[0]
            return Resolution(node, match.match_type, f"{role} {match.reason(text)}")
        if fitting:
            raise AmbiguousTargetError(
                f"{role.capitalize()} {text!r} matches {len(fitting)} nodes equally well ({fitting[0][1].match_type}). "
                "Use a node_id, a qualified name, or 'path::QualifiedName'.",
                details=[candidate(node, match.match_type) for node, match in fitting[:limits.MAX_CANDIDATES]],
            )
        wrong_kind += [node for node, _ in tiers[score]]
    if wrong_kind:
        kinds = describe_types(frozenset(node.node_type for node in wrong_kind))
        raise InvalidTargetError(
            f"{role.capitalize()} {text!r} is a {kinds}; {query_name} needs a {describe_types(allowed)}.",
            details=[candidate(node) for node in wrong_kind[:limits.MAX_CANDIDATES]],
        )
    suggestions = _suggestions(index, text, allowed) if index is not None else []
    hint = " Closest partial matches are listed in details." if suggestions else ""
    raise TargetNotFoundError(f"No node matches {role} {text!r}.{hint}", details=suggestions or None)


def _check_kind(node: GraphNode, allowed: frozenset[NodeType], query_name: str, role: str) -> None:
    if node.node_type not in allowed:
        raise InvalidTargetError(
            f"{role.capitalize()} {node.qualified_name!r} is a {node.node_type.value}; "
            f"{query_name} needs a {describe_types(allowed)}."
        )


def _suggestions(index: SearchIndex, text: str, allowed: frozenset[NodeType]) -> list[dict[str, object]]:
    matches: list[tuple[GraphNode, Match]] = []
    for universe in ("symbols", "files"):
        for node in index.substring_candidates(universe, text):  # type: ignore[arg-type]
            match = classify(node, text)
            if match is not None and node.node_type in allowed:
                matches.append((node, match))
    matches.sort(key=lambda pair: rank_key(*pair))
    return [candidate(node, match.match_type) for node, match in matches[:limits.MAX_SUGGESTIONS]]
