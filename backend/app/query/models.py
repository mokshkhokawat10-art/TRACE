"""Query engine contracts (Phase 4): the query, its filters and options, result items and the response.

A ``Query`` is a structured request: there is no natural-language interpretation. Every
response has the same envelope (``QueryResponse``): the normalized query, how its target was
resolved, typed ``results`` (each with a ``kind``), ``total``/``returned``/``truncated``, the
limit that stopped the query (if any), a per-type ``summary``, ``notes`` and execution facts.

Node types and relationship types use the graph's lowercase values (``"method"``, ``"calls"``).
Query types are uppercase (``"FIND_SYMBOL"``); input is accepted in any case.
"""

from __future__ import annotations

from enum import Enum
from typing import Annotated, Any, Literal, Union

from pydantic import AfterValidator, AliasChoices, BaseModel, BeforeValidator, ConfigDict, Field

from app.models.enums import Confidence, CycleKind, EdgeType, NodeType, SymbolType, TargetResolution
from app.query import limits


class QueryType(str, Enum):
    FIND_SYMBOL = "FIND_SYMBOL"  # exact lookup: (qualified) name, any case, qualified-name suffix
    FIND_FILE = "FIND_FILE"  # exact lookup: path, path suffix, file name, file name without extension
    FIND_CLASS = "FIND_CLASS"  # FIND_SYMBOL restricted to classes
    FIND_FUNCTION = "FIND_FUNCTION"  # ... to functions
    FIND_METHOD = "FIND_METHOD"  # ... to methods
    FIND_REFERENCES = "FIND_REFERENCES"  # direct uses of a node: calls, imports, inheritance, references, uses
    FIND_CALLERS = "FIND_CALLERS"
    FIND_CALLEES = "FIND_CALLEES"
    FIND_DEPENDENCIES = "FIND_DEPENDENCIES"  # what a node needs, directly and transitively
    FIND_DEPENDENTS = "FIND_DEPENDENTS"  # what needs a node, directly and transitively
    FIND_CHILDREN = "FIND_CHILDREN"  # what a node contains or defines
    FIND_PARENTS = "FIND_PARENTS"  # what contains or defines a node
    FIND_SUBCLASSES = "FIND_SUBCLASSES"  # types inheriting from or implementing a type (whole hierarchy)
    FIND_BASE_CLASSES = "FIND_BASE_CLASSES"  # types a type inherits from or implements (whole hierarchy)
    FIND_PATH = "FIND_PATH"  # shortest relationship path from source to target
    FIND_IMPACT = "FIND_IMPACT"  # potential impact of changing a node
    FIND_CYCLES = "FIND_CYCLES"
    FIND_ORPHANS = "FIND_ORPHANS"  # potentially orphaned code
    FIND_UNRESOLVED = "FIND_UNRESOLVED"  # relationships whose target could not be resolved
    SEARCH_CODE = "SEARCH_CODE"  # static text search in the analyzed source files
    SEARCH_FILES = "SEARCH_FILES"  # ranked partial file search
    SEARCH_SYMBOLS = "SEARCH_SYMBOLS"  # ranked partial symbol search

    @classmethod
    def _missing_(cls, value: object) -> QueryType | None:
        """Accept ``find_symbol`` and ``find-symbol`` as well as ``FIND_SYMBOL``."""
        if isinstance(value, str):
            return cls.__members__.get(value.strip().upper().replace("-", "_"))
        return None


LimitName = Literal["max_depth", "max_nodes", "max_files", "max_bytes"]


# -- input helpers -------------------------------------------------------------------------


def _as_list(value: Any) -> Any:
    if value is None:
        return []
    if isinstance(value, (str, Enum)):
        return [value]
    return value


def _lowered_list(value: Any) -> Any:
    """One value or a list, matched case-insensitively against lowercase enum values."""
    return [item.strip().lower() if isinstance(item, str) else item for item in _as_list(value)]


def _stripped_list(value: Any) -> Any:
    return [item.strip() if isinstance(item, str) else item for item in _as_list(value)]


def _clean_text(value: str | None) -> str | None:
    """Strip whitespace; blank becomes None; control characters are rejected."""
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if any(ord(ch) < 32 for ch in value):
        raise ValueError("must not contain control characters")
    return value


def _no_control_characters(value: str) -> str:
    if any(ord(ch) < 32 for ch in value):
        raise ValueError("must not contain control characters")
    return value


NodeTypeList = Annotated[list[NodeType], BeforeValidator(_lowered_list), Field(max_length=limits.MAX_FILTER_VALUES)]
EdgeTypeList = Annotated[list[EdgeType], BeforeValidator(_lowered_list), Field(max_length=limits.MAX_FILTER_VALUES)]
SymbolTypeList = Annotated[list[SymbolType], BeforeValidator(_lowered_list), Field(max_length=limits.MAX_FILTER_VALUES)]
TextList = Annotated[
    list[Annotated[str, Field(min_length=1, max_length=limits.MAX_FILTER_LENGTH), AfterValidator(_no_control_characters)]],
    BeforeValidator(_stripped_list),
    Field(max_length=limits.MAX_FILTER_VALUES),
]
Text = Annotated[str | None, Field(max_length=limits.MAX_FILTER_LENGTH), AfterValidator(_clean_text)]
Target = Annotated[str | None, Field(max_length=limits.MAX_TARGET_LENGTH), AfterValidator(_clean_text)]
RepositoryId = Annotated[str | None, Field(max_length=limits.MAX_REPOSITORY_ID_LENGTH), AfterValidator(_clean_text)]


class QueryFilters(BaseModel):
    """Conditions every returned node must meet. All given filters must match.

    For relationship, path, impact, cycle and orphan queries the filters select which
    *reached* nodes are returned; traversal still passes through other nodes.
    """

    model_config = ConfigDict(extra="forbid")

    directory: Text = Field(default=None, description="Only nodes in this repository-relative directory (recursive).")
    exclude_directories: TextList = Field(default_factory=list, description="Leave out nodes in these directories.")
    extension: TextList = Field(default_factory=list, description="File extensions, e.g. '.py' or 'py'.")
    name: Text = Field(default=None, description="Exact name.")
    name_contains: Text = Field(default=None, description="Name contains this text (case-insensitive).")
    qualified_name: Text = Field(default=None, description="Exact qualified name (files: their path).")
    symbol_type: SymbolTypeList = Field(
        default_factory=list, description="Exact Phase 2 symbol types, e.g. 'async_method', 'struct', 'constant'."
    )


class QueryOptions(BaseModel):
    """How to match and traverse. Options that do not apply to a query type are ignored."""

    model_config = ConfigDict(extra="forbid")

    case_sensitive: bool = Field(default=False, description="Searches: match case exactly.")
    exact: bool = Field(
        default=False,
        description="SEARCH_SYMBOLS/SEARCH_FILES: exact matches only (as FIND_*). SEARCH_CODE: match the text "
        "as one exact phrase instead of requiring every word somewhere on the line.",
    )
    whole_word: bool = Field(default=False, description="SEARCH_CODE: match whole words only.")
    context_lines: int = Field(
        default=limits.DEFAULT_CONTEXT_LINES, ge=0, le=limits.MAX_CONTEXT_LINES,
        description="SEARCH_CODE: lines of context before and after each match.",
    )
    include_non_source: bool = Field(
        default=False, description="SEARCH_CODE: also search documentation, data and build files."
    )
    include_members: bool = Field(
        default=True, description="FIND_IMPACT: a change to a file or class also covers what it contains."
    )
    cycle_kind: CycleKind = Field(default=CycleKind.FILES, description="FIND_CYCLES: which cycles to find.")


class Query(BaseModel):
    """One structured query against one repository's knowledge graph."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {"type": "FIND_SYMBOL", "target": "AuthService"},
                {"type": "FIND_CALLERS", "target": "AuthService.authenticate"},
                {"type": "FIND_DEPENDENTS", "target": "database.py", "max_depth": 2},
                {"type": "FIND_PATH", "source": "main.py", "target": "database.py"},
                {"type": "FIND_CLASS", "language": "Python", "filters": {"directory": "backend/services"}},
                {"type": "SEARCH_CODE", "target": "password", "language": "Python"},
            ]
        },
    )

    type: QueryType = Field(..., validation_alias=AliasChoices("type", "query_type"), description="The query type.")
    target: Target = Field(
        default=None,
        description="What the query is about: a node id, qualified name, name or repository-relative path "
        "(use 'path::QualifiedName' to pick a symbol in one file). Searches: the text to search for.",
    )
    source: Target = Field(default=None, description="FIND_PATH: where the path starts.")
    node_type: NodeTypeList = Field(default_factory=list, description="Only return nodes of these types.")
    relationship_type: EdgeTypeList = Field(
        default_factory=list, description="Only follow these relationships (relationship and path queries)."
    )
    file_path: Text = Field(
        default=None,
        description="Only return nodes in this file (a repository-relative path or a path suffix like 'services/auth.py').",
    )
    language: TextList = Field(default_factory=list, description="Only return nodes in these languages.")
    max_depth: int | None = Field(
        default=None, ge=1, le=limits.MAX_DEPTH, description="Traversal depth. Default depends on the query type."
    )
    max_results: int | None = Field(
        default=None, ge=1, le=limits.MAX_RESULTS, description="Results to return. Default 50 (FIND_PATH: 1)."
    )
    max_nodes: int = Field(
        default=limits.DEFAULT_MAX_NODES, ge=1, le=limits.MAX_NODES, description="Nodes a traversal may visit."
    )
    include_external: bool = Field(default=True, description="List targets outside the repository (outgoing queries).")
    include_unresolved: bool = Field(default=True, description="List targets that could not be resolved (outgoing queries).")
    repository_id: RepositoryId = Field(default=None, description="The graph to query (from POST /api/graph).")
    filters: QueryFilters = Field(default_factory=QueryFilters)
    options: QueryOptions = Field(default_factory=QueryOptions)


class QueryRequest(BaseModel):
    """Body of ``POST /api/query``: the repository (by path or repository_id) and the query."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {"path": "C:/Projects/example", "query": {"type": "FIND_SYMBOL", "target": "AuthService"}},
                {"repository_id": "repo_0123456789abcdef", "query": {"type": "FIND_CALLERS", "target": "authenticate"}},
            ]
        },
    )

    path: str | None = Field(
        default=None, min_length=1, max_length=4096,
        description="Absolute path of a repository whose graph was built with POST /api/graph.",
    )
    repository_id: RepositoryId = Field(default=None, description="Alternative to path: the graph's repository_id.")
    query: Query


# -- results -------------------------------------------------------------------------------


class NodeRef(BaseModel):
    """A compact reference to a graph node."""

    node_id: str
    node_type: NodeType
    name: str
    qualified_name: str
    file_path: str | None = None
    language: str | None = None
    start_line: int | None = None
    end_line: int | None = None


class Endpoint(BaseModel):
    """One end of a relationship: a node, or an external/unresolved target named as written."""

    node_id: str | None
    name: str = Field(..., description="Qualified name of the node, or the target as written in source.")
    node_type: NodeType | None = None
    file_path: str | None = None
    resolution: TargetResolution = TargetResolution.INTERNAL


class PathStep(BaseModel):
    node_id: str | None = Field(..., description="Null for an external or unresolved target.")
    name: str
    node_type: NodeType | None = None
    file_path: str | None = None
    relationship: EdgeType | None = Field(
        default=None, description="The relationship from this step to the next one; null on the last step."
    )


class SourceLocation(BaseModel):
    file_path: str | None = Field(..., description="The file where the relationship is expressed.")
    lines: list[int] = Field(default_factory=list, description="Lines that express it (when known).")


class SymbolResult(BaseModel):
    kind: Literal["symbol"] = "symbol"
    node_id: str
    name: str
    qualified_name: str
    node_type: NodeType
    symbol_type: str | None = Field(default=None, description="Exact Phase 2 type, e.g. 'async_method'.")
    language: str | None
    file_path: str | None
    start_line: int | None
    end_line: int | None
    signature: str | None = None
    match_type: str | None = Field(default=None, description="Why it matched; null when listed by filters only.")
    match_score: float | None = None
    matched_field: str | None = None
    reason: str


class FileResult(BaseModel):
    kind: Literal["file"] = "file"
    node_id: str
    path: str
    name: str
    language: str | None
    extension: str | None = None
    category: str | None = None
    is_source: bool | None = None
    size_bytes: int | None = None
    line_count: int | None = None
    symbol_count: int | None = None
    match_type: str | None = None
    match_score: float | None = None
    matched_field: str | None = None
    reason: str


class RelationshipResult(BaseModel):
    """A node (or external/unresolved target) reached through one or more relationships."""

    kind: Literal["relationship"] = "relationship"
    node: NodeRef | None = Field(..., description="The node found; null for an external or unresolved target.")
    name: str = Field(..., description="The node's qualified name, or the target as written.")
    relationship: EdgeType = Field(..., description="The main relationship (several can link the same pair).")
    relationships: list[EdgeType]
    direction: Literal["incoming", "outgoing"] = Field(
        ..., description="incoming: the result points at the query target; outgoing: the target points at the result."
    )
    source: Endpoint
    target: Endpoint
    resolved: bool
    resolution: TargetResolution
    confidence: Confidence | None
    location: SourceLocation
    depth: int | None = Field(..., description="Relationships between the query target and this result.")
    path: list[PathStep] = Field(default_factory=list, description="The chain that reaches it, in edge direction.")
    edge_ids: list[str]
    reason: str


class FoundPath(BaseModel):
    kind: Literal["path"] = "path"
    found: bool = True
    depth: int = Field(..., description="Number of relationships in the path.")
    path: list[PathStep]
    relationships: list[EdgeType]
    edge_ids: list[str]
    description: str
    reason: str


class ImpactedNode(BaseModel):
    kind: Literal["impact"] = "impact"
    impact: Literal["potential"] = "potential"
    node: NodeRef
    depth: int
    relationship: EdgeType = Field(..., description="How this node depends on the next node in its path.")
    path: list[PathStep] = Field(..., description="From this node to the changed node (or its member), in edge direction.")
    through: NodeRef | None = Field(
        default=None, description="The member of the changed node that the path reaches, when it is not the node itself."
    )
    reason: str


class CycleResult(BaseModel):
    kind: Literal["cycle"] = "cycle"
    cycle_kind: CycleKind
    size: int
    nodes: list[NodeRef]
    nodes_truncated: bool = False
    cycle: list[PathStep] = Field(..., description="One concrete cycle; the first node is repeated at the end.")
    description: str
    reason: str


class OrphanResult(BaseModel):
    kind: Literal["orphan"] = "orphan"
    status: Literal["potentially_orphaned"] = "potentially_orphaned"
    node: NodeRef
    reason: str


class CodeLine(BaseModel):
    line: int
    text: str


class CodeMatch(BaseModel):
    kind: Literal["code"] = "code"
    file_id: str
    file_path: str
    language: str | None
    line: int = Field(..., description="1-based line number.")
    column: int = Field(..., description="0-based character offset of the first match on the line.")
    line_text: str = Field(..., description=f"The line, cut to {limits.MAX_LINE_CHARS} characters around the match.")
    match_count: int = Field(..., description="Matches of the search text on this line.")
    context_before: list[CodeLine] = Field(default_factory=list)
    context_after: list[CodeLine] = Field(default_factory=list)
    changed_since_analysis: bool = Field(
        ..., description="The file's size differs from when the graph was built; lines may not match the graph."
    )
    match_type: Literal["phrase", "all_terms"]
    reason: str


QueryResultItem = Annotated[
    Union[SymbolResult, FileResult, RelationshipResult, FoundPath, ImpactedNode, CycleResult, OrphanResult, CodeMatch],
    Field(discriminator="kind"),
]


class ResolvedTarget(BaseModel):
    """How a query's target (or source) text was resolved to one node."""

    input: str
    node: NodeRef
    match_type: str = Field(..., description="node_id, exact_qualified_name, path_suffix, exact_name, ...")
    reason: str


class QueryExecution(BaseModel):
    duration_ms: float
    cached: bool = False
    index: str | None = Field(default=None, description="The index that produced the candidates (searches).")
    candidates_examined: int | None = Field(default=None, description="Nodes checked against the filters (searches).")
    explored_nodes: int | None = Field(default=None, description="Nodes visited by a traversal.")
    files_scanned: int | None = Field(default=None, description="Files read (SEARCH_CODE).")
    bytes_scanned: int | None = None


class QueryResponse(BaseModel):
    query: Query = Field(..., description="The normalized query, with defaults filled in.")
    repository_id: str
    resolved_target: ResolvedTarget | None = None
    resolved_source: ResolvedTarget | None = None
    results: list[QueryResultItem]
    total: int = Field(..., description="Results found (within the traversal and scan limits).")
    returned: int
    truncated: bool = Field(..., description="True when max_results cut the list.")
    limit_reached: LimitName | None = Field(
        default=None, description="A traversal or scan limit stopped the query: more results may exist."
    )
    summary: dict[str, Any] = Field(default_factory=dict, description="Per-type aggregates (see the README).")
    notes: list[str] = Field(default_factory=list)
    execution: QueryExecution
