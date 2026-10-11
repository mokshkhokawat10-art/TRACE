"""Query use case: select one repository's graph, then run a structured query on it.

Pipeline: repository (path or repository_id) -> GraphService.query (``graph_not_found`` if it
was never built) -> QueryEngine with that graph's state -> QueryResponse.

A query never analyzes or builds anything: build the graph first with ``POST /api/graph``. Each
query runs against exactly one graph, and each graph has its own engine state (search index and
cache). The state is held weakly by the graph's query service, so when the graph store drops a
graph its state goes with it, and a rebuilt graph starts with fresh state.
"""

from __future__ import annotations

import logging
import threading
import weakref

from app.core.config import Settings
from app.core.exceptions import GraphNotFoundError, InvalidQueryError, TraceError
from app.core.logging import get_logger, log_event
from app.graph import GraphQueryService
from app.query import GraphQueryState, Query, QueryEngine, QueryRequest, QueryResponse
from app.services.graph_service import GraphService

logger = get_logger("query")


class QueryService:
    def __init__(self, settings: Settings, graph_service: GraphService) -> None:
        self._settings = settings
        self._graphs = graph_service
        self._states: weakref.WeakKeyDictionary[GraphQueryService, GraphQueryState] = weakref.WeakKeyDictionary()
        self._lock = threading.Lock()

    def run(self, request: QueryRequest) -> QueryResponse:
        return self.execute(request.query, path=request.path, repository_id=request.repository_id)

    def execute(self, query: Query, *, path: str | None = None, repository_id: str | None = None) -> QueryResponse:
        repository = self._repository_id(path, repository_id, query.repository_id)
        try:
            graph_query = self._graphs.query(repository)
        except GraphNotFoundError:
            if path is None:
                raise
            raise GraphNotFoundError(
                f"No graph has been built for {path}. Build it first with POST /api/graph."
            ) from None
        engine = QueryEngine(graph_query, self._state(graph_query),
                             max_file_size_bytes=self._settings.max_file_size_bytes)
        try:
            response = engine.execute(query)
        except TraceError as exc:
            # Never log the query text: a code search can name secrets.
            log_event(logger, logging.INFO, "query_rejected", repository_id=repository,
                      query_type=query.type.value, error_code=exc.code)
            raise
        log_event(logger, logging.INFO, "query_executed", repository_id=repository, query_type=query.type.value,
                  total=response.total, returned=response.returned, cached=response.execution.cached,
                  duration_ms=response.execution.duration_ms)
        return response

    def _repository_id(self, path: str | None, request_id: str | None, query_id: str | None) -> str:
        named = [self._graphs.repository_id_for_path(path)] if path is not None else []
        named += [value for value in (request_id, query_id) if value]
        if not named:
            raise InvalidQueryError("Say which repository to query: give path or repository_id.")
        if len(set(named)) > 1:
            raise InvalidQueryError("path and repository_id name different repositories; a query runs against one.")
        return named[0]

    def _state(self, graph_query: GraphQueryService) -> GraphQueryState:
        with self._lock:
            state = self._states.get(graph_query)
            if state is None:
                state = self._states[graph_query] = GraphQueryState()
            return state

    def cached_graphs(self) -> int:
        """Graphs that currently have engine state (for tests and diagnostics)."""
        with self._lock:
            return len(self._states)
