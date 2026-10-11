"""What each query type does: its family, target rules, relationships, allowed targets and defaults.

One table drives both validation and dispatch, so a query type is defined in one place.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Literal

from app.models.enums import DEPENDENCY_EDGE_TYPES, EdgeType, NodeType
from app.query import limits
from app.query.models import QueryType


class Family(str, Enum):
    SEARCH = "search"  # symbol and file lookups and searches
    RELATIONSHIP = "relationship"  # bounded traversal from one node
    PATH = "path"
    IMPACT = "impact"
    CYCLES = "cycles"
    ORPHANS = "orphans"
    UNRESOLVED = "unresolved"
    CODE = "code"


class TargetRule(str, Enum):
    REQUIRED = "required"
    OPTIONAL = "optional"  # searches: a target, or at least one filter
    NONE = "none"


SYMBOL_NODE_TYPES = frozenset(node_type for node_type in NodeType if node_type.is_symbol)
TYPE_NODE_TYPES = frozenset({NodeType.CLASS, NodeType.INTERFACE, NodeType.ENUM, NodeType.TYPE})
CODE_NODE_TYPES = SYMBOL_NODE_TYPES | {NodeType.FILE}
ALL_NODE_TYPES = frozenset(NodeType)

HIERARCHY_EDGES = frozenset({EdgeType.CONTAINS, EdgeType.DEFINES})
CALL_EDGES = frozenset({EdgeType.CALLS})
TYPE_EDGES = frozenset({EdgeType.INHERITS, EdgeType.IMPLEMENTS})
USAGE_EDGES = frozenset({
    EdgeType.IMPORTS, EdgeType.CALLS, EdgeType.INHERITS, EdgeType.IMPLEMENTS, EdgeType.REFERENCES, EdgeType.USES,
})
FILE_DEPENDENCY_EDGES = frozenset({EdgeType.IMPORTS, EdgeType.DEPENDS_ON})
SYMBOL_DEPENDENCY_EDGES = frozenset({
    EdgeType.CALLS, EdgeType.INHERITS, EdgeType.IMPLEMENTS, EdgeType.REFERENCES, EdgeType.USES,
})
ALL_EDGES = frozenset(EdgeType)

# When several relationships link the same two nodes, the first one listed here is the main one.
EDGE_PREFERENCE = (
    EdgeType.CALLS, EdgeType.INHERITS, EdgeType.IMPLEMENTS, EdgeType.IMPORTS, EdgeType.REFERENCES,
    EdgeType.USES, EdgeType.DEPENDS_ON, EdgeType.DEFINES, EdgeType.CONTAINS, EdgeType.PARENT_OF,
)


@dataclass(frozen=True)
class QuerySpec:
    family: Family
    target: TargetRule = TargetRule.NONE
    universe: Literal["symbols", "files"] | None = None  # searches: which nodes are searched
    node_types: frozenset[NodeType] | None = None  # searches: implied node types (FIND_CLASS -> class)
    exact: bool = False  # searches: exact lookups only (FIND_*), no partial matches
    direction: Literal["incoming", "outgoing"] | None = None
    relationships: frozenset[EdgeType] = frozenset()  # values relationship_type may take
    defaults: frozenset[EdgeType] | None = None  # followed by default; None: chosen by the target's kind
    anchors: frozenset[NodeType] | None = None  # node types the target may resolve to
    default_depth: int | None = None
    default_max_results: int = limits.DEFAULT_MAX_RESULTS

    def default_relationships(self, anchor: NodeType) -> frozenset[EdgeType]:
        if self.defaults is not None:
            return self.defaults
        # Dependencies: files depend on files (imports, depends_on); symbols on symbols.
        return FILE_DEPENDENCY_EDGES if anchor is NodeType.FILE else SYMBOL_DEPENDENCY_EDGES


def _search(universe: Literal["symbols", "files"], exact: bool, node_type: NodeType | None = None) -> QuerySpec:
    return QuerySpec(Family.SEARCH, TargetRule.OPTIONAL, universe=universe, exact=exact,
                     node_types=frozenset({node_type}) if node_type else None)


def _relationship(
    direction: Literal["incoming", "outgoing"], relationships: frozenset[EdgeType], anchors: frozenset[NodeType],
    depth: int, *, by_anchor: bool = False,
) -> QuerySpec:
    return QuerySpec(Family.RELATIONSHIP, TargetRule.REQUIRED, direction=direction, relationships=relationships,
                     defaults=None if by_anchor else relationships, anchors=anchors, default_depth=depth)


SPECS: dict[QueryType, QuerySpec] = {
    QueryType.FIND_SYMBOL: _search("symbols", exact=True),
    QueryType.FIND_CLASS: _search("symbols", exact=True, node_type=NodeType.CLASS),
    QueryType.FIND_FUNCTION: _search("symbols", exact=True, node_type=NodeType.FUNCTION),
    QueryType.FIND_METHOD: _search("symbols", exact=True, node_type=NodeType.METHOD),
    QueryType.SEARCH_SYMBOLS: _search("symbols", exact=False),
    QueryType.FIND_FILE: _search("files", exact=True),
    QueryType.SEARCH_FILES: _search("files", exact=False),
    QueryType.FIND_CALLERS: _relationship("incoming", CALL_EDGES, SYMBOL_NODE_TYPES, depth=1),
    QueryType.FIND_CALLEES: _relationship("outgoing", CALL_EDGES, CODE_NODE_TYPES, depth=1),
    QueryType.FIND_REFERENCES: _relationship("incoming", USAGE_EDGES, CODE_NODE_TYPES, depth=1),
    QueryType.FIND_DEPENDENCIES: _relationship("outgoing", DEPENDENCY_EDGE_TYPES, CODE_NODE_TYPES, depth=3, by_anchor=True),
    QueryType.FIND_DEPENDENTS: _relationship("incoming", DEPENDENCY_EDGE_TYPES, CODE_NODE_TYPES, depth=3, by_anchor=True),
    QueryType.FIND_CHILDREN: _relationship("outgoing", HIERARCHY_EDGES, ALL_NODE_TYPES, depth=1),
    QueryType.FIND_PARENTS: _relationship("incoming", HIERARCHY_EDGES, ALL_NODE_TYPES - {NodeType.REPOSITORY}, depth=1),
    QueryType.FIND_SUBCLASSES: _relationship("incoming", TYPE_EDGES, TYPE_NODE_TYPES, depth=10),
    QueryType.FIND_BASE_CLASSES: _relationship("outgoing", TYPE_EDGES, TYPE_NODE_TYPES, depth=10),
    QueryType.FIND_PATH: QuerySpec(Family.PATH, TargetRule.REQUIRED, relationships=ALL_EDGES, defaults=ALL_EDGES,
                                   anchors=ALL_NODE_TYPES, default_depth=10, default_max_results=1),
    QueryType.FIND_IMPACT: QuerySpec(Family.IMPACT, TargetRule.REQUIRED, anchors=ALL_NODE_TYPES - {NodeType.REPOSITORY},
                                     default_depth=5),
    QueryType.FIND_CYCLES: QuerySpec(Family.CYCLES),
    QueryType.FIND_ORPHANS: QuerySpec(Family.ORPHANS),
    QueryType.FIND_UNRESOLVED: QuerySpec(Family.UNRESOLVED, TargetRule.OPTIONAL, relationships=USAGE_EDGES,
                                         defaults=CALL_EDGES),
    QueryType.SEARCH_CODE: QuerySpec(Family.CODE, TargetRule.REQUIRED),
}

assert set(SPECS) == set(QueryType), "every query type needs a spec"


def describe_types(node_types: frozenset[NodeType]) -> str:
    names = [node_type.value for node_type in NodeType if node_type in node_types]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]
