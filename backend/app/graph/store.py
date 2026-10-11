"""In-memory store of built graphs, one per repository, least recently used dropped first.

No database: graphs live only in this process and are lost on restart.
"""

from __future__ import annotations

import threading
from collections import OrderedDict

from app.graph.knowledge_graph import KnowledgeGraph
from app.graph.query import GraphQueryService


class GraphStore:
    def __init__(self, capacity: int) -> None:
        if capacity < 1:
            raise ValueError("capacity must be at least 1")
        self._capacity = capacity
        self._entries: OrderedDict[str, GraphQueryService] = OrderedDict()
        self._lock = threading.Lock()

    def put(self, graph: KnowledgeGraph) -> GraphQueryService:
        """Store a graph, replacing an older graph of the same repository. Returns its query service."""
        service = GraphQueryService(graph)
        with self._lock:
            self._entries[graph.repository_id] = service
            self._entries.move_to_end(graph.repository_id)
            while len(self._entries) > self._capacity:
                self._entries.popitem(last=False)
        return service

    def get(self, repository_id: str) -> GraphQueryService | None:
        with self._lock:
            service = self._entries.get(repository_id)
            if service is not None:
                self._entries.move_to_end(repository_id)
            return service

    def repository_ids(self) -> list[str]:
        with self._lock:
            return list(self._entries)
