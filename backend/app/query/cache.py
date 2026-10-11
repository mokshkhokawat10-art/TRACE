"""Per-graph engine state: the search index and a small cache of query responses.

A graph never changes after it is built, so a response computed from it stays correct for the
graph's lifetime and needs no invalidation: building the repository again creates a new graph
with new state. The cache key is the whole normalized query, so every parameter that can change
a result is part of the key. SEARCH_CODE reads files, which can change, and is never cached.

The state holds no reference to its graph. A store keyed by graph can therefore drop it with the
graph (see ``QueryService``), and two repositories never share state.
"""

from __future__ import annotations

import threading
from collections import OrderedDict

from app.graph.knowledge_graph import KnowledgeGraph
from app.query import limits
from app.query.index import SearchIndex
from app.query.models import QueryResponse


class QueryCache:
    """A thread-safe least-recently-used map of query key -> response."""

    def __init__(self, capacity: int = limits.CACHE_ENTRIES) -> None:
        self._capacity = capacity
        self._entries: OrderedDict[str, QueryResponse] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> QueryResponse | None:
        with self._lock:
            response = self._entries.get(key)
            if response is not None:
                self._entries.move_to_end(key)
            return response

    def put(self, key: str, response: QueryResponse) -> None:
        if self._capacity < 1:
            return
        with self._lock:
            self._entries[key] = response
            self._entries.move_to_end(key)
            while len(self._entries) > self._capacity:
                self._entries.popitem(last=False)

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)


class GraphQueryState:
    def __init__(self, cache_entries: int = limits.CACHE_ENTRIES) -> None:
        self.cache = QueryCache(cache_entries)
        self._index: SearchIndex | None = None
        self._lock = threading.Lock()

    def index(self, graph: KnowledgeGraph) -> SearchIndex:
        """The search index, built on first use."""
        if self._index is None:
            with self._lock:
                if self._index is None:
                    self._index = SearchIndex(graph)
        return self._index
