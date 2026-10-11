"""Query limits. Every query is bounded: results, traversal, search text and code-search work.

Traversal bounds reuse the Phase 3 graph limits, so the query engine can never ask the graph
for more than the graph layer itself allows.
"""

from __future__ import annotations

from app.graph import limits as graph_limits

DEFAULT_MAX_RESULTS = 50
MAX_RESULTS = 1_000

MAX_DEPTH = graph_limits.MAX_DEPTH
DEFAULT_MAX_NODES = graph_limits.DEFAULT_MAX_NODES
MAX_NODES = graph_limits.MAX_NODES

MAX_TARGET_LENGTH = 1_024  # names, qualified names, paths, node ids
MAX_CODE_SEARCH_LENGTH = 256  # SEARCH_CODE text
MAX_FILTER_VALUES = 50  # items in one list filter (node types, languages, extensions...)
MAX_FILTER_LENGTH = 1_024
MAX_REPOSITORY_ID_LENGTH = 64

DEFAULT_CONTEXT_LINES = 2
MAX_CONTEXT_LINES = 10
MAX_LINE_CHARS = 300  # matching and context lines are cut to this many characters
CODE_SEARCH_MAX_FILES = 20_000  # files read by one SEARCH_CODE query
CODE_SEARCH_MAX_BYTES = 64 * 1024 * 1024  # bytes read by one SEARCH_CODE query

MAX_LOCATION_LINES = 50  # source lines listed per relationship result
MAX_CYCLE_NODES = 100  # nodes listed per cycle group
MAX_AFFECTED_FILES = 200  # file paths listed in an impact summary
MAX_CANDIDATES = 20  # candidates listed in an ambiguous_target error
MAX_SUGGESTIONS = 5  # close matches listed in a target_not_found error

CACHE_ENTRIES = 256  # cached responses per graph
