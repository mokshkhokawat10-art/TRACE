"""Knowledge-graph use case: analyze a repository, build its graph, keep it for queries.

Pipeline: AnalysisService (Phase 1/2, read-only) -> GraphBuilder -> GraphStore.
The graph layer only converts analysis results; it never reads or runs repository code.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass

from app import __version__
from app.core.config import Settings
from app.core.exceptions import GraphNotFoundError
from app.core.logging import get_logger, log_event
from app.core.security import validate_repository_path
from app.graph import GraphBuilder, GraphQueryService, GraphStore, KnowledgeGraph, ids
from app.models.graph import GraphBuildMetadata
from app.services.analysis_service import AnalysisService

logger = get_logger("graph")


@dataclass(frozen=True)
class GraphBuild:
    graph: KnowledgeGraph
    query: GraphQueryService
    metadata: GraphBuildMetadata


class GraphService:
    def __init__(self, settings: Settings, analysis_service: AnalysisService, store: GraphStore | None = None) -> None:
        self._settings = settings
        self._analysis = analysis_service
        self._builder = GraphBuilder()
        self._store = store or GraphStore(settings.max_graphs)
        self._analysis_ids: dict[str, str] = {}  # repository_id -> the analysis its current graph came from

    def build(self, raw_path: str, *, exclude: Sequence[str] = ()) -> GraphBuild:
        """Analyze ``raw_path``, build its graph and store it (replacing an older graph of the same repository)."""
        analysis = self._analysis.analyze(raw_path, exclude=exclude)
        clock = time.perf_counter()
        graph = self._builder.build(analysis)
        build_ms = round((time.perf_counter() - clock) * 1000, 2)
        query = self._store.put(graph)
        self._analysis_ids[graph.repository_id] = analysis.metadata.analysis_id
        log_event(logger, logging.INFO, "graph_built", analysis_id=analysis.metadata.analysis_id,
                  repository_id=graph.repository_id, nodes=graph.node_count, edges=graph.edge_count,
                  build_ms=build_ms)
        metadata = GraphBuildMetadata(
            analysis_id=analysis.metadata.analysis_id,
            trace_version=__version__,
            analysis_ms=analysis.metadata.duration_ms,
            build_ms=build_ms,
            truncated=analysis.metadata.truncated,
            warnings=analysis.metadata.warnings,
        )
        return GraphBuild(graph, query, metadata)

    def repository_id_for_path(self, raw_path: str) -> str:
        """The repository_id that the graph of ``raw_path`` has. The path is validated as for an analysis
        (absolute, existing, allowed root...) but nothing is analyzed or read."""
        root = validate_repository_path(raw_path, allowed_roots=self._settings.allowed_roots,
                                        allow_unc_paths=self._settings.allow_unc_paths)
        return ids.repository_id(str(root))

    def analysis_id(self, repository_id: str) -> str | None:
        """The id of the analysis the repository's current graph was built from (it changes on every build)."""
        return self._analysis_ids.get(repository_id)

    def query(self, repository_id: str) -> GraphQueryService:
        """The query service of a stored graph."""
        service = self._store.get(repository_id)
        if service is None:
            raise GraphNotFoundError(
                f"No graph for repository {repository_id!r}. Build it first with POST /api/graph."
            )
        return service
