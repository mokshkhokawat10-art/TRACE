"""Run validated operations through TRACE's existing query engine and record the evidence.

    AI planner -> OperationValidator -> OperationExecutor -> QueryService -> QueryEngine -> graph

There is no graph or query logic here: a query operation is a Phase 4 ``Query`` executed by
``QueryService`` (with its per-graph cache and logging), and GET_STATISTICS is Phase 3's
``GraphQueryService.get_statistics``. The repository is always the one the request selected.

A query that TRACE refuses (no such target, an ambiguous name, a filter that does not apply) is
not an error for the whole question: it is recorded as ``failed`` with TRACE's message, and the
candidates of an ambiguous or unknown target become evidence so a later round can pick one.
"""

from __future__ import annotations

from app.ai.evidence import EvidenceCollector
from app.ai.models import OperationRecord
from app.ai.operations import ValidatedOperation
from app.core.exceptions import AmbiguousTargetError, GraphNotFoundError, TargetNotFoundError, TraceError
from app.graph.query import GraphQueryService
from app.services.query_service import QueryService


class OperationExecutor:
    def __init__(self, query_service: QueryService, graph_query: GraphQueryService, collector: EvidenceCollector) -> None:
        self._queries = query_service
        self._graph_query = graph_query
        self._collector = collector

    def execute(self, operation: ValidatedOperation, record: OperationRecord) -> OperationRecord:
        if operation.query is None:  # GET_STATISTICS
            evidence_id = self._collector.statistics(self._graph_query.get_statistics(), record.index)
            return record.model_copy(update={"status": "executed", "total": 1, "returned": 1,
                                             "evidence_ids": [evidence_id]})
        repository_id = self._graph_query.graph.repository_id
        try:
            response = self._queries.execute(operation.query, repository_id=repository_id)
        except GraphNotFoundError:
            raise  # the graph was dropped from memory: the whole question fails
        except (AmbiguousTargetError, TargetNotFoundError) as exc:
            why = "candidate for an ambiguous target" if isinstance(exc, AmbiguousTargetError) else "close match"
            candidates = self._collector.candidates(exc.details, record.index, operation.name, why)
            return record.model_copy(update={"status": "failed", "message": f"{exc.code}: {exc.message}",
                                             "evidence_ids": candidates})
        except TraceError as exc:
            return record.model_copy(update={"status": "failed", "message": f"{exc.code}: {exc.message}"})
        evidence_ids = self._collector.from_response(response, record.index)
        notes = " ".join(response.notes)
        return record.model_copy(update={
            "status": "executed", "total": response.total, "returned": response.returned,
            "truncated": response.truncated, "limit_reached": response.limit_reached,
            "evidence_ids": evidence_ids, "message": notes[:600] or None,
        })
