"""AI use case (Phase 5): answer a question about one repository with the AI reasoning engine.

Pipeline: provider (``ai_not_configured`` if none) -> the repository's graph (built read-only on
first use when the request gives a path) -> AIReasoningEngine -> AskResponse.

The provider is created on first use, so a missing SDK or a bad provider setting only affects the
AI endpoints: analysis, graph and query endpoints work with or without AI. Logs carry counts,
names of query types, the provider and the model, never the question, prompts, evidence, model
output or credentials.
"""

from __future__ import annotations

import logging
import threading
import time

from app.ai.engine import AIReasoningEngine
from app.ai.exceptions import AIError
from app.ai.models import AIHealthResponse, AskRequest, AskResponse
from app.ai.prompts import PROMPT_VERSION
from app.ai.providers import LLMProvider, create_provider
from app.core.config import Settings
from app.core.exceptions import GraphNotFoundError, InvalidQueryError, TraceError
from app.core.logging import get_logger, log_event
from app.graph.query import GraphQueryService
from app.services.graph_service import GraphService
from app.services.query_service import QueryService

logger = get_logger("ai")


class AIService:
    def __init__(self, settings: Settings, graph_service: GraphService, query_service: QueryService,
                 provider: LLMProvider | None = None) -> None:
        self._settings = settings
        self._graphs = graph_service
        self._queries = query_service
        self._provider = provider
        self._lock = threading.Lock()

    @property
    def configured(self) -> bool:
        return self._provider is not None or self._settings.ai.provider is not None

    def provider(self) -> LLMProvider:
        """The provider, created on first use. Raises ``ai_not_configured`` (or the creation error)."""
        with self._lock:
            if self._provider is None:
                self._provider = create_provider(self._settings.ai)
            return self._provider

    def health(self, live: bool = False) -> AIHealthResponse:
        if not self.configured:
            return AIHealthResponse(available=False, configured=False, prompt_version=PROMPT_VERSION,
                                    reason="No AI provider is configured (TRACE_AI_PROVIDER).")
        try:
            provider = self.provider()
        except AIError as exc:
            return AIHealthResponse(available=False, configured=True, provider=self._settings.ai.provider,
                                    reason=exc.message, prompt_version=PROMPT_VERSION)
        health = provider.health_check(live=live)
        return AIHealthResponse(available=health.available, configured=True, provider=health.provider,
                                model=health.model, reason=health.reason, checked_live=health.checked_live,
                                prompt_version=PROMPT_VERSION, details=health.details or None)

    def ask(self, request: AskRequest) -> AskResponse:
        provider = self.provider()  # before any analysis: without a provider nothing else is done
        graph_query = self._graph(request)
        return self.reason(graph_query, request.question, include_evidence=request.include_evidence, provider=provider)

    def reason(self, graph_query: GraphQueryService, question: str, *, include_evidence: bool = False,
               conversation: str | None = None, provider: LLMProvider | None = None,
               conversation_id: str | None = None) -> AskResponse:
        """Run the reasoning engine on one repository's graph: ``POST /api/ai/ask`` and every chat turn."""
        clock = time.perf_counter()
        provider = provider or self.provider()
        repository_id = graph_query.graph.repository_id
        chat = {"conversation_id": conversation_id} if conversation_id else {}
        log_event(logger, logging.INFO, "ai_request_started", repository_id=repository_id, provider=provider.name,
                  model=provider.model, question_chars=len(question), **chat)
        engine = AIReasoningEngine(provider, self._settings.ai, self._queries, graph_query,
                                   max_file_size_bytes=self._settings.max_file_size_bytes)
        try:
            response = engine.ask(question, include_evidence=include_evidence, conversation=conversation)
        except TraceError as exc:
            log_event(logger, logging.WARNING, "ai_request_failed", repository_id=repository_id,
                      provider=provider.name, model=provider.model, error_code=exc.code,
                      duration_ms=round((time.perf_counter() - clock) * 1000, 2), **chat)
            raise
        executed = [record for record in response.operations if record.status in ("executed", "failed")]
        log_event(
            logger, logging.INFO, "ai_request_completed", repository_id=repository_id, provider=provider.name,
            model=provider.model, served_by=response.usage.served_by, rounds=response.rounds,
            operations=len(response.operations), executed=len(executed),
            rejected=sum(1 for record in response.operations if record.status == "rejected"),
            queries=response.queries_used, evidence_count=response.evidence_count,
            evidence_sent=response.context.evidence_sent if response.context else 0,
            confidence=response.confidence.value, citations=len(response.citations),
            unverified_mentions=len(response.verification.unverified_mentions),
            llm_calls=response.usage.llm_calls, input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens, duration_ms=response.usage.duration_ms, **chat,
        )
        return response

    def _graph(self, request: AskRequest) -> GraphQueryService:
        """The graph to reason about: by repository_id (must exist), or by path (built if missing)."""
        if request.path is None:
            assert request.repository_id is not None  # AskRequest requires one of them
            return self._graphs.query(request.repository_id)
        repository_id = self._graphs.repository_id_for_path(request.path)
        if request.repository_id is not None and request.repository_id != repository_id:
            raise InvalidQueryError("path and repository_id name different repositories; a question is about one.")
        if not request.refresh_graph:
            try:
                return self._graphs.query(repository_id)
            except GraphNotFoundError:
                pass
        log_event(logger, logging.INFO, "ai_graph_build", repository_id=repository_id, refresh=request.refresh_graph)
        return self._graphs.build(request.path).query

