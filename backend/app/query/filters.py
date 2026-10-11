"""Query filters: normalization, validation and the node predicate.

Filters are checked against the query type and the graph before anything runs. An unknown
language, an absolute path, a ``..`` segment, or a filter that cannot apply to the query type is
an ``invalid_filter`` error, not a silently empty result.
"""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass
from functools import lru_cache

from app.analyzers.languages import UNKNOWN_LANGUAGE_NAME, default_registry, file_extension
from app.core.exceptions import InvalidFilterError
from app.models.enums import NodeType
from app.models.graph import GraphNode
from app.query.catalog import SYMBOL_NODE_TYPES, Family, QuerySpec, describe_types
from app.query.index import SearchIndex
from app.query.models import Query
from app.query.ranking import normalize_path_text

_DRIVE = re.compile(r"^[A-Za-z]:")
_CODE_SEARCH_FILTERS = frozenset({"directory", "exclude_directories", "extension"})


@dataclass(frozen=True)
class NodeFilter:
    """Every given condition must hold. An empty filter matches everything."""

    node_types: frozenset[NodeType] = frozenset()
    symbol_types: frozenset[str] = frozenset()
    languages: frozenset[str] = frozenset()
    file_path: str | None = None
    directory: str | None = None
    exclude_directories: tuple[str, ...] = ()
    extensions: frozenset[str] = frozenset()
    name: str | None = None
    name_contains: str | None = None
    qualified_name: str | None = None
    case_sensitive: bool = False

    @property
    def has_node_conditions(self) -> bool:
        """Conditions that external and unresolved targets (which are not nodes) can never meet."""
        return bool(self.node_types or self.symbol_types or self.languages or self.file_path is not None
                    or self.directory is not None or self.exclude_directories or self.extensions
                    or self.qualified_name is not None)

    @property
    def active(self) -> bool:
        return self.has_node_conditions or self.name is not None or self.name_contains is not None

    def matches(self, node: GraphNode) -> bool:
        if self.node_types and node.node_type not in self.node_types:
            return False
        if self.symbol_types and node.metadata.get("symbol_type") not in self.symbol_types:
            return False
        if self.languages and node.language not in self.languages:
            return False
        if self.file_path is not None and not _same_or_suffix(node.file_path, self.file_path):
            return False
        location = _location(node)
        if self.directory is not None and not _under(location, self.directory):
            return False
        if any(_under(location, excluded) for excluded in self.exclude_directories):
            return False
        if self.extensions and _extension(node) not in self.extensions:
            return False
        if self.qualified_name is not None and node.qualified_name != self.qualified_name:
            return False
        return self.matches_name(node.name)

    def matches_name(self, name: str) -> bool:
        if self.name is not None and name != self.name:
            return False
        if self.name_contains is not None:
            if self.case_sensitive:
                return self.name_contains in name
            return self.name_contains.casefold() in name.casefold()
        return True

    def matches_target_name(self, target_name: str) -> bool:
        """For external and unresolved targets: only name conditions can hold."""
        return not self.has_node_conditions and self.matches_name(target_name)


def build_filter(query: Query, spec: QuerySpec, index: SearchIndex) -> NodeFilter:
    """Validate the query's filters for its type and turn them into a ``NodeFilter``."""
    filters = query.filters
    given = {name for name, value in filters.model_dump().items() if value not in (None, [])}
    if query.node_type:
        given.add("node_type")
    if query.file_path is not None:
        given.add("file_path")
    if query.language:
        given.add("language")

    if spec.family is Family.PATH and given:
        raise InvalidFilterError(f"Filters do not apply to {query.type.value}: {', '.join(sorted(given))}.")
    if spec.family is Family.CODE:
        unsupported = given - _CODE_SEARCH_FILTERS - {"file_path", "language"}
        if unsupported:
            raise InvalidFilterError(
                f"SEARCH_CODE searches file text; these filters do not apply: {', '.join(sorted(unsupported))}."
            )

    return NodeFilter(
        node_types=_node_types(query, spec),
        symbol_types=frozenset(symbol_type.value for symbol_type in filters.symbol_type),
        languages=frozenset(_language(name, index) for name in query.language),
        file_path=_relative_path(query.file_path, "file_path") if query.file_path is not None else None,
        directory=_directory(filters.directory, "filters.directory") if filters.directory is not None else None,
        exclude_directories=tuple(_directory(path, "filters.exclude_directories") for path in filters.exclude_directories),
        extensions=frozenset(_extension_value(value) for value in filters.extension),
        name=filters.name,
        name_contains=filters.name_contains,
        qualified_name=filters.qualified_name,
        case_sensitive=query.options.case_sensitive,
    )


def _node_types(query: Query, spec: QuerySpec) -> frozenset[NodeType]:
    requested = frozenset(query.node_type)
    if spec.node_types is not None:  # FIND_CLASS, FIND_FUNCTION, FIND_METHOD
        if requested - spec.node_types:
            raise InvalidFilterError(
                f"{query.type.value} only returns {describe_types(spec.node_types)} nodes; node_type "
                f"{', '.join(sorted(t.value for t in requested))} conflicts with it."
            )
        return spec.node_types
    if spec.universe == "symbols" and requested - SYMBOL_NODE_TYPES:
        raise InvalidFilterError(f"{query.type.value} searches symbols; use SEARCH_FILES or FIND_FILE for files.")
    if spec.universe == "files" and requested - {NodeType.FILE}:
        raise InvalidFilterError(f"{query.type.value} searches files; use SEARCH_SYMBOLS or FIND_SYMBOL for symbols.")
    return requested


def _language(name: str, index: SearchIndex) -> str:
    canonical = index.canonical_language(name) or _known_languages().get(name.casefold())
    if canonical is None:
        raise InvalidFilterError(
            f"Unknown language {name!r}.", details=[{"languages_in_repository": index.language_names()}]
        )
    return canonical


@lru_cache(maxsize=1)
def _known_languages() -> dict[str, str]:
    names = [language.name for language in default_registry().languages] + [UNKNOWN_LANGUAGE_NAME]
    return {name.casefold(): name for name in names}


def _relative_path(text: str, field: str) -> str:
    """A repository-relative POSIX path. Absolute paths and '..' segments are rejected."""
    if _DRIVE.match(text) or text.startswith(("\\\\", "//")):
        raise InvalidFilterError(f"{field} must be relative to the repository root, got {text!r}.")
    value = normalize_path_text(text)
    if ".." in value.split("/"):
        raise InvalidFilterError(f"{field} must not contain '..' segments.")
    return value


def _directory(text: str, field: str) -> str:
    value = _relative_path(text, field).rstrip("/")
    return "" if value in ("", ".") else value


def _extension_value(text: str) -> str:
    value = text.lower()
    if "/" in value or "\\" in value:
        raise InvalidFilterError(f"Invalid extension {text!r}.")
    return value if value.startswith(".") else "." + value


def _same_or_suffix(path: str | None, wanted: str) -> bool:
    return path is not None and (path == wanted or path.endswith("/" + wanted))


def _location(node: GraphNode) -> str | None:
    """Where a node lives: its file, or the directory's own path. The repository has none."""
    if node.node_type is NodeType.DIRECTORY:
        return node.qualified_name
    return node.file_path


def _under(path: str | None, directory: str) -> bool:
    if path is None:
        return False
    return directory == "" or path.startswith(directory + "/")


def _extension(node: GraphNode) -> str | None:
    if node.file_path is None:
        return None
    return file_extension(posixpath.basename(node.file_path))

