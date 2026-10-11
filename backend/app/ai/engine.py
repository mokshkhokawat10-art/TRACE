"""AIReasoningEngine: answers one developer question from TRACE's evidence, in a bounded loop.

    question
      -> QueryPlanner (model call): structured query operations
      -> OperationValidator: allowlist, parameters, limits, node ids, repository-relative paths
      -> OperationExecutor -> QueryService -> QueryEngine -> knowledge graph        (round 1)
      -> EvidenceCollector: facts with provenance, repository text redacted
      -> ContextBuilder: bounded context (evidence items + read-only source excerpts)
      -> reasoning call (model): an answer, or a request for more operations
           -> more operations: one more bounded round, up to TRACE_AI_MAX_REASONING_ROUNDS
      -> AnswerVerifier: citations, mentions, claim status, confidence
      -> AskResponse

TRACE's analysis is the source of repository facts; the model is only the reasoning layer. It
cannot execute anything: the only thing it can ask for is a read-only TRACE query, and every
request is validated before it runs. One question makes at most ``1 + max_reasoning_rounds``
model calls and runs at most ``max_operations`` operations per round.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field

from app.ai.context import BuiltContext, ContextBuilder
from app.ai.evidence import EvidenceCollector, EvidenceStore
from app.ai.exceptions import AIContextTooLargeError, AIInvalidPlanError
from app.ai.executor import OperationExecutor
from app.ai.models import (
    AIUsage,
    AnswerConfidence,
    AskResponse,
    Claim,
    ClaimStatus,
    EvidenceType,
    OperationRecord,
    VerificationReport,
)
from app.ai.operations import OperationValidator, RejectedOperation
from app.ai.parsing import AnswerOutput, parse_answer
from app.ai.planner import QueryPlanner
from app.ai.prompts import ANSWER_SCHEMA, PROMPT_VERSION, REASONING_SYSTEM_PROMPT, neutralize, reasoning_message
from app.ai.providers.base import ChatMessage, GenerationRequest, GenerationResult, LLMProvider
from app.ai.redaction import Redactor
from app.ai.safety import INSUFFICIENT_ANSWER, AnswerVerifier, SnippetLimits
from app.ai.source import SourceReader
from app.core.config import AISettings
from app.core.logging import get_logger, log_event
from app.graph.query import GraphQueryService
from app.services.query_service import QueryService

logger = get_logger("ai")

MAX_CONSIDERED_OPERATIONS = 20  # operations looked at per round; the rest of a longer list is ignored
MAX_LOG_IDS = 30  # evidence ids listed per operation in the query log
MAX_LIMITATIONS = 15
MESSAGE_OVERHEAD_CHARS = 40_000  # question, query log and instructions on top of max_context_chars


@dataclass
class _Run:
    """The state of one question."""

    store: EvidenceStore
    collector: EvidenceCollector
    validator: OperationValidator
    executor: OperationExecutor
    redactor: Redactor
    operations: list[OperationRecord] = field(default_factory=list)
    executed_keys: set[str] = field(default_factory=set)
    generations: list[GenerationResult] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)


class AIReasoningEngine:
    def __init__(self, provider: LLMProvider, settings: AISettings, query_service: QueryService,
                 graph_query: GraphQueryService, *, max_file_size_bytes: int) -> None:
        self._provider = provider
        self._settings = settings
        self._queries = query_service
        self._graph_query = graph_query
        self._max_file_size = max_file_size_bytes
        self._planner = QueryPlanner(provider, settings)

    def ask(self, question: str, *, include_evidence: bool = False, conversation: str | None = None) -> AskResponse:
        """Answer one question. ``conversation`` is the bounded context of a chat (Phase 6): earlier turns
        and tracked entities, rendered by ``app.chat``. It helps planning and wording; it is never evidence."""
        clock = time.perf_counter()
        graph = self._graph_query.graph
        redactor = Redactor()
        store = EvidenceStore(graph.repository_id)
        collector = EvidenceCollector(graph, store, redactor)
        run = _Run(store, collector, OperationValidator(graph),
                   OperationExecutor(self._queries, self._graph_query, collector), redactor)
        builder = ContextBuilder(self._settings, SourceReader(graph, self._max_file_size, redactor), redactor)
        # The question is the developer's, but it is redacted too: it may contain a pasted secret. So may
        # the conversation, which also quotes earlier answers.
        prompt_question = neutralize(redactor.redact(question))
        prompt_conversation = redactor.redact(conversation) if conversation else None

        plan = self._planner.plan(prompt_question, graph, prompt_conversation)
        run.generations.append(plan.generation)
        if not plan.operations:
            note = "The question could not be mapped to any TRACE query" + (f": {plan.intent}" if plan.intent else ".")
            return self._insufficient(run, note, clock, include_evidence)

        self._run_round(run, 1, plan.operations)
        if not any(record.status in ("executed", "failed") for record in run.operations):
            raise AIInvalidPlanError(
                "Every query operation the model planned was rejected by TRACE's validation.",
                details=[{"type": record.type, "status": record.status, "message": record.message}
                         for record in run.operations[:10]],
            )

        round_number, force_final = 1, False
        while True:
            final = force_final or round_number >= self._settings.max_reasoning_rounds
            context = builder.build(store, collector.sensitive_withheld)
            output = self._reason(run, prompt_question, context, round_number, final, prompt_conversation)
            if output.status != "need_more_evidence" or final:
                break
            round_number += 1
            if self._run_round(run, round_number, output.operations) == 0:
                force_final = True  # nothing new could run: the next call must answer

        if output.status == "need_more_evidence":
            run.limitations.append(
                f"The model asked for more evidence after the last allowed round (TRACE_AI_MAX_REASONING_ROUNDS="
                f"{self._settings.max_reasoning_rounds}); the answer uses only what was collected."
            )
        sent = [item for item in (store.get(evidence_id) for evidence_id in context.sent_ids) if item is not None]
        limits = SnippetLimits(self._settings.max_answer_snippet_lines, self._settings.max_answer_snippet_characters,
                               self._settings.max_answer_snippet_files)
        verified = AnswerVerifier(graph, limits).verify(output, sent, context.text, context.shown_ranges,
                                                        evidence_total=len(store))
        confidence = verified.confidence
        if output.status == "need_more_evidence":
            confidence = confidence.downgraded()
        limitations = [*verified.limitations, *output.limitations, *run.limitations, *self._pipeline_notes(run, context)]
        return AskResponse(
            answer=verified.answer,
            confidence=confidence,
            citations=verified.citations,
            evidence_count=len(store),
            queries_used=_queries_used(run.operations),
            limitations=_unique(limitations),
            claims=verified.claims,
            repository_id=graph.repository_id,
            rounds=round_number,
            operations=run.operations,
            verification=verified.report,
            context=context.report,
            usage=self._usage(run, clock),
            evidence=list(store) if include_evidence else None,
        )

    # -- rounds -----------------------------------------------------------------------------------

    def _run_round(self, run: _Run, round_number: int, raw_operations: list[object]) -> int:
        """Validate and run one round of operations. Returns how many were run (executed or failed)."""
        if len(raw_operations) > MAX_CONSIDERED_OPERATIONS:
            run.limitations.append(f"The model asked for {len(raw_operations)} operations in round {round_number}; "
                                   f"TRACE looked at the first {MAX_CONSIDERED_OPERATIONS}.")
        attempted = 0
        for raw in raw_operations[:MAX_CONSIDERED_OPERATIONS]:
            index = len(run.operations)
            checked = run.validator.validate(raw)
            if isinstance(checked, RejectedOperation):
                record = OperationRecord(index=index, round=round_number, type=checked.type, target=checked.target,
                                         source=checked.source, status="rejected", message=checked.message,
                                         reason=checked.reason)
            else:
                record = OperationRecord(index=index, round=round_number, type=checked.name,
                                         target=_cut(checked.target), source=_cut(checked.source),
                                         status="executed", reason=checked.reason)
                if attempted >= self._settings.max_operations:
                    record.status = "over_limit"
                    record.message = (f"Only {self._settings.max_operations} operations run per round "
                                      "(TRACE_AI_MAX_OPERATIONS).")
                elif checked.key in run.executed_keys:
                    record.status = "duplicate"
                    record.message = "The same operation already ran; its evidence is in the context."
                else:
                    run.executed_keys.add(checked.key)
                    attempted += 1
                    record = run.executor.execute(checked, record)
            run.operations.append(record)
            # Never log targets: a search text can name a secret.
            log_event(logger, logging.INFO, "ai_operation", round=round_number, operation=record.type,
                      status=record.status, total=record.total, evidence=len(record.evidence_ids))
        return attempted

    def _reason(self, run: _Run, question: str, context: BuiltContext, round_number: int, final: bool,
                conversation: str | None = None) -> AnswerOutput:
        message = reasoning_message(
            question, context.evidence_text, context.source_text, _query_log(run.operations, set(context.sent_ids)),
            context.boundary, round_number=round_number, max_rounds=self._settings.max_reasoning_rounds,
            max_operations=self._settings.max_operations, final=final, conversation=conversation,
        )
        if len(message) > self._settings.max_context_chars + MESSAGE_OVERHEAD_CHARS + len(conversation or ""):
            raise AIContextTooLargeError("The context for this question exceeded TRACE_AI_MAX_CONTEXT_CHARS.")
        generation = self._provider.generate(GenerationRequest(
            purpose="answer", system=REASONING_SYSTEM_PROMPT, messages=[ChatMessage(role="user", content=message)],
            max_output_tokens=self._settings.max_output_tokens, temperature=self._settings.temperature,
            json_schema=ANSWER_SCHEMA,
        ))
        run.generations.append(generation)
        return parse_answer(generation.text)

    # -- results ----------------------------------------------------------------------------------

    def _insufficient(self, run: _Run, note: str, clock: float, include_evidence: bool) -> AskResponse:
        """No query could be planned: say so instead of guessing."""
        return AskResponse(
            answer=INSUFFICIENT_ANSWER,
            confidence=AnswerConfidence.INSUFFICIENT_EVIDENCE,
            citations=[],
            evidence_count=0,
            queries_used=[],
            limitations=[note],
            claims=[Claim(text=note, status=ClaimStatus.UNKNOWN, verified=True)],
            repository_id=run.store.repository_id,
            rounds=0,
            operations=[],
            verification=VerificationReport(checks=["no query operations were planned"]),
            context=None,
            usage=self._usage(run, clock),
            evidence=[] if include_evidence else None,
        )

    def _pipeline_notes(self, run: _Run, context: BuiltContext) -> list[str]:
        notes: list[str] = []
        records = run.operations
        rejected = [record for record in records if record.status == "rejected"]
        if rejected:
            notes.append(f"TRACE rejected {len(rejected)} requested operation(s) that its validation does not allow "
                         "(see operations).")
        failed = [record for record in records if record.status == "failed"]
        if failed:
            shown = "; ".join(f"{record.type} {record.target or record.source or ''}".strip() + f" ({_code(record)})"
                              for record in failed[:3])
            notes.append(f"{len(failed)} query operation(s) found nothing to run on: {shown}.")
        if any(record.status == "over_limit" for record in records):
            notes.append("Some requested operations were not run because of TRACE_AI_MAX_OPERATIONS.")
        report = context.report
        if report.evidence_sent < report.evidence_collected:
            notes.append(f"Context limits: the model saw {report.evidence_sent} of {report.evidence_collected} "
                         "evidence items (TRACE_AI_MAX_EVIDENCE_ITEMS, TRACE_AI_MAX_FILES, TRACE_AI_MAX_CONTEXT_CHARS).")
        elif report.truncated:
            notes.append(f"Context limits: long definitions were shown in partial excerpts ({report.source_lines} "
                         "source lines in total; TRACE_AI_MAX_SNIPPET_LINES, TRACE_AI_MAX_SOURCE_LINES).")
        unresolved = sum(1 for item in run.store if item.type is EvidenceType.UNRESOLVED)
        if unresolved:
            notes.append(f"{unresolved} relationship(s) in the evidence could not be resolved statically; their "
                         "targets are unknown.")
        if run.collector.sensitive_withheld or report.sensitive_files_withheld:
            notes.append("Lines from files that usually hold credentials (.env, keys...) were withheld.")
        if any(item.details.get("changed_since_analysis") for item in run.store):
            notes.append("Some files changed since the analysis; line numbers may have moved. Rebuild the graph "
                         "(refresh_graph) for current results.")
        if run.redactor.count:
            notes.append(f"TRACE redacted {run.redactor.count} secret-like value(s) before sending evidence to the model.")
        if self._graph_query.graph.repository.metadata.get("truncated"):
            notes.append("The analysis stopped at the file limit (TRACE_MAX_FILES): part of the repository is not "
                         "in the graph.")
        return notes

    def _usage(self, run: _Run, clock: float) -> AIUsage:
        def total(name: str) -> int | None:
            values = [getattr(generation.usage, name) for generation in run.generations]
            known = [value for value in values if value is not None]
            return sum(known) if known else None

        return AIUsage(
            provider=self._provider.name, model=self._provider.model,
            served_by=list(dict.fromkeys(generation.model for generation in run.generations)),
            llm_calls=len(run.generations), input_tokens=total("input_tokens"), output_tokens=total("output_tokens"),
            duration_ms=round((time.perf_counter() - clock) * 1000, 2), prompt_version=PROMPT_VERSION,
        )


def _query_log(records: list[OperationRecord], sent: set[str]) -> str:
    """What each requested operation did, for the model. Only evidence ids it can see are listed."""
    lines = []
    for record in records:
        head = f"#{record.index + 1} round {record.round} {record.type}"
        if record.source:
            head += f" source={json.dumps(record.source, ensure_ascii=False)}"
        if record.target:
            head += f" target={json.dumps(record.target, ensure_ascii=False)}"
        visible = [evidence_id for evidence_id in record.evidence_ids if evidence_id in sent]
        ids = ", ".join(visible[:MAX_LOG_IDS]) + (f" (+{len(visible) - MAX_LOG_IDS} more)" if len(visible) > MAX_LOG_IDS else "")
        if record.status == "executed":
            tail = f"executed, {record.returned} of {record.total} result(s)"
            if record.truncated:
                tail += " (more exist)"
            if record.limit_reached:
                tail += f", stopped by {record.limit_reached}"
            tail += f" -> {ids}" if ids else " -> no evidence"
            if record.message:
                tail += f"; TRACE notes: {record.message[:300]}"
        else:
            tail = f"{record.status}: {(record.message or '')[:300]}"
            if ids:
                tail += f" (candidates: {ids})"
        lines.append(f"{head}: {tail}")
    return neutralize("\n".join(lines))


def _queries_used(records: list[OperationRecord]) -> list[str]:
    return list(dict.fromkeys(record.type for record in records if record.status in ("executed", "failed")))


def _code(record: OperationRecord) -> str:
    return (record.message or "failed").split(":", 1)[0]


def _cut(value: str | None, limit: int = 200) -> str | None:
    if value is None:
        return None
    return value if len(value) <= limit else value[:limit] + "…"


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(item for item in items if item))[:MAX_LIMITATIONS]
