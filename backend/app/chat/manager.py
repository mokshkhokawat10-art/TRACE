"""ConversationManager: the chat layer's orchestration (Phase 6).

    Chat API -> ConversationManager -> history + current question
                 -> ReferenceResolver (deterministic: "it", "those callers", ambiguous names)
                 -> ConversationContextBuilder (bounded context)
                 -> AIService.reason -> AIReasoningEngine -> planner -> query engine -> graph -> evidence
                 -> entities (structured memory for the next question) -> history -> reply

The manager adds no reasoning of its own: every answer comes from the Phase 5 engine, with its
validation, evidence, citations and verification. What the chat layer adds is conversation state:
which repository, what was said, what "it" refers to, and when to ask back instead of guessing.

When answering fails (provider unavailable, timeout, malformed output...), TRACE does not invent an
answer and does not retry beyond the provider's bounded retries: the user's message is kept (with the
error's code) and the structured error is returned with the conversation and message ids. Messages are
stored redacted: a secret pasted into a question is never kept. When the repository was analyzed again
since the last turn, the tracked entities are re-checked first (``staleness``). Messages of one
conversation are answered one at a time. The chat layer reads no files and runs nothing: it only calls
the query engine (to check names and refresh entities) and the reasoning engine.
"""

from __future__ import annotations

import logging
import time

from app.ai.models import AnswerConfidence, AskResponse
from app.ai.providers import LLMProvider
from app.ai.redaction import Redactor
from app.ai.safety import INSUFFICIENT_ANSWER
from app.chat.context import ConversationContextBuilder
from app.chat.entities import build_turn
from app.chat.exceptions import ConversationBusyError, ConversationRepositoryMismatchError, MessageTooLongError
from app.chat.history import ConversationState, ConversationStore, new_message_id, now
from app.chat.markdown import sanitize_markdown
from app.chat.models import (
    ChatMessage,
    ChatReply,
    ChatRequest,
    Conversation,
    CreateConversationRequest,
    DeletedConversation,
    MessageKind,
    MessageList,
    MessageRole,
)
from app.chat.resolution import ReferenceResolver, ResolutionResult, clarification_text
from app.chat.staleness import EntityRefresher, StaleReport
from app.core.config import Settings
from app.core.exceptions import GraphNotFoundError, InvalidQueryError, TraceError
from app.core.logging import get_logger, log_event
from app.graph.query import GraphQueryService
from app.services.ai_service import AIService
from app.services.graph_service import GraphService
from app.services.query_service import QueryService

logger = get_logger("chat")

CREATED_NOTICE = ("Conversation about repository `{name}` ({repository_id}). TRACE answers from its static analysis "
                  "of this repository; it never runs or changes the code.")
CLEARED_NOTICE = "Conversation history cleared. Earlier questions and the entities they discussed are forgotten."
INSUFFICIENT = "I don't have enough evidence in TRACE's analysis to answer that reliably."


class ConversationManager:
    def __init__(self, settings: Settings, graph_service: GraphService, query_service: QueryService,
                 ai_service: AIService, store: ConversationStore | None = None) -> None:
        self._settings = settings
        self._chat = settings.chat
        self._graphs = graph_service
        self._queries = query_service
        self._ai = ai_service
        self.store = store or ConversationStore(self._chat.max_conversations,
                                                    self._chat.max_messages_per_conversation)
        self._context = ConversationContextBuilder(self._chat)

    # -- lifecycle ------------------------------------------------------------------------------------

    def create(self, request: CreateConversationRequest) -> Conversation:
        """A new conversation about one repository, which must exist (its graph is built from ``path`` if needed)."""
        self._ai.provider()  # ai_not_configured: a conversation without AI could never be answered
        graph_query = self._repository(request.repository_id, request.path)
        graph = graph_query.graph
        state = self.store.create(graph.repository_id, graph.repository.name,
                                  CREATED_NOTICE.format(name=graph.repository.name, repository_id=graph.repository_id),
                                  self._graphs.analysis_id(graph.repository_id))
        log_event(logger, logging.INFO, "chat_conversation_created", conversation_id=state.conversation_id,
                  repository_id=state.repository_id, conversations=len(self.store), evicted=self.store.evicted)
        return state.snapshot()

    def get(self, conversation_id: str) -> Conversation:
        return self.store.get(conversation_id).snapshot()

    def messages(self, conversation_id: str, limit: int | None = None) -> MessageList:
        state = self.store.get(conversation_id)
        snapshot = state.snapshot(limit)
        return MessageList(conversation_id=state.conversation_id, repository_id=state.repository_id,
                           total=len(state.messages), messages=snapshot.messages)

    def delete(self, conversation_id: str) -> DeletedConversation:
        state = self.store.get(conversation_id)
        with self._locked(state):  # never while a message is being answered
            self.store.delete(conversation_id)
        log_event(logger, logging.INFO, "chat_conversation_deleted", conversation_id=conversation_id)
        return DeletedConversation(conversation_id=conversation_id)

    def clear(self, conversation_id: str) -> Conversation:
        state = self.store.get(conversation_id)
        with self._locked(state):
            self.store.clear(state, CLEARED_NOTICE)
        log_event(logger, logging.INFO, "chat_conversation_cleared", conversation_id=conversation_id)
        return state.snapshot()

    # -- messages -------------------------------------------------------------------------------------

    def chat(self, request: ChatRequest) -> ChatReply:
        """``POST /api/chat``: continue a conversation, or start one about a repository."""
        if request.conversation_id is not None:
            state = self.store.get(request.conversation_id)
            if request.repository_id is not None and request.repository_id != state.repository_id:
                raise ConversationRepositoryMismatchError(
                    f"Conversation {state.conversation_id} is about repository {state.repository_id}, not "
                    f"{request.repository_id}. A conversation belongs to exactly one repository.")
            if request.path is not None and self._graphs.repository_id_for_path(request.path) != state.repository_id:
                raise ConversationRepositoryMismatchError(
                    f"Conversation {state.conversation_id} is about another repository than {request.path}.")
            return self.send(state.conversation_id, request.content)
        created = self.create(CreateConversationRequest(repository_id=request.repository_id, path=request.path))
        return self.send(created.conversation_id, request.content)  # on failure, the error names the conversation

    def send(self, conversation_id: str, content: str) -> ChatReply:
        """Answer one user message in a conversation. If answering fails, the message is kept and the error raised."""
        clock = time.perf_counter()
        state = self.store.get(conversation_id)
        if len(content) > self._chat.max_message_length:
            raise MessageTooLongError(f"A message may have at most {self._chat.max_message_length} characters "
                                      "(TRACE_CHAT_MAX_MESSAGE_LENGTH).")
        content = Redactor().redact(content)  # a pasted secret is never stored, logged or sent
        with self._locked(state):
            question = ChatMessage(message_id=new_message_id(), role=MessageRole.USER, kind=MessageKind.QUESTION,
                                   content=content, timestamp=now())
            try:
                provider = self._ai.provider()
                graph_query = self._graph(state)
                stale = self._refresh(state)
                resolution = ReferenceResolver(self._queries, state.repository_id).resolve(content, state)
                if resolution.clarification is not None:
                    reply = self._clarify(state, question, resolution, stale)
                else:
                    reply = self._answer(state, question, resolution, graph_query, provider, stale)
            except Exception as exc:
                code = getattr(exc, "code", type(exc).__name__)
                question.error_code = code
                self.store.append(state, question)  # the question is kept; no answer is invented
                if isinstance(exc, TraceError):
                    exc.details = [*(exc.details or []), {"conversation_id": state.conversation_id,
                                                          "user_message_id": question.message_id, "stored": True}]
                log_event(logger, logging.WARNING, "chat_turn_failed", conversation_id=conversation_id,
                          repository_id=state.repository_id, error_code=code, duration_ms=_elapsed(clock))
                raise
        log_event(logger, logging.INFO, "chat_turn_completed", conversation_id=conversation_id,
                  repository_id=state.repository_id, kind=reply.kind.value, references=len(reply.resolved_references),
                  reference_methods=[reference.method for reference in reply.resolved_references],
                  confidence=reply.confidence.value if reply.confidence else None, citations=len(reply.citations),
                  entities=len(reply.referenced_entities), duration_ms=_elapsed(clock))
        return reply

    def _refresh(self, state: ConversationState) -> StaleReport | None:
        """After a re-analysis, re-check the tracked entities against the new graph (``staleness``)."""
        current = self._graphs.analysis_id(state.repository_id)
        if current is None or current == state.analysis_id:
            return None
        if state.analysis_id is None:
            state.analysis_id = current
            return None
        report = EntityRefresher(self._queries, state.repository_id).refresh(state, state.analysis_id, current)
        log_event(logger, logging.INFO, "chat_entities_refreshed", conversation_id=state.conversation_id,
                  checked=report.checked, moved=report.moved, removed=report.removed)
        return report

    def _answer(self, state: ConversationState, question: ChatMessage, resolution: ResolutionResult,
                graph_query: GraphQueryService, provider: LLMProvider, stale: StaleReport | None) -> ChatReply:
        conversation = self._context.render(state, resolution.references)
        response: AskResponse = self._ai.reason(
            graph_query, resolution.question, include_evidence=True, conversation=conversation,
            provider=provider, conversation_id=state.conversation_id,
        )
        message_id = new_message_id()
        turn = build_turn(message_id, response, resolution.referred, self._chat.max_evidence_items)
        turn.analysis_id = state.analysis_id
        # Without evidence there is nothing to explain: TRACE says so in one standard sentence.
        insufficient = response.confidence is AnswerConfidence.INSUFFICIENT_EVIDENCE and (
            response.evidence_count == 0 or response.answer.strip() == INSUFFICIENT_ANSWER)
        answer = ChatMessage(
            message_id=message_id, role=MessageRole.ASSISTANT, kind=MessageKind.ANSWER,
            content=INSUFFICIENT if insufficient else sanitize_markdown(response.answer), timestamp=now(),
            confidence=response.confidence, citations=response.citations, evidence_count=response.evidence_count,
            queries_used=response.queries_used, limitations=_with_stale(response.limitations, stale),
            referenced_entities=turn.entities, claims=response.claims, resolved_references=resolution.references,
            interpreted_question=resolution.question if resolution.changed else None, usage=response.usage,
            analysis_id=state.analysis_id,
        )
        state.pending = None
        self.store.append(state, question, answer, turn=turn)
        return self._reply(state, question, answer)

    def _clarify(self, state: ConversationState, question: ChatMessage, resolution: ResolutionResult,
                 stale: StaleReport | None) -> ChatReply:
        """Ask which target the user means instead of guessing. No model call is made."""
        assert resolution.clarification is not None
        answer = ChatMessage(
            message_id=new_message_id(), role=MessageRole.ASSISTANT, kind=MessageKind.CLARIFICATION,
            content=clarification_text(resolution.clarification), timestamp=now(),
            referenced_entities=resolution.candidates, resolved_references=resolution.references,
            clarification=resolution.clarification, limitations=_with_stale([], stale),
            interpreted_question=resolution.question if resolution.changed else None, analysis_id=state.analysis_id,
        )
        state.pending = resolution.pending
        self.store.append(state, question, answer)
        log_event(logger, logging.INFO, "chat_clarification", conversation_id=state.conversation_id,
                  reason=resolution.clarification.reason, candidates=len(resolution.clarification.candidates))
        return self._reply(state, question, answer)

    @staticmethod
    def _reply(state: ConversationState, question: ChatMessage, answer: ChatMessage) -> ChatReply:
        return ChatReply(**answer.model_dump(), conversation_id=state.conversation_id,
                         repository_id=state.repository_id, user_message_id=question.message_id)

    # -- repositories ---------------------------------------------------------------------------------

    def _repository(self, repository_id: str | None, path: str | None) -> GraphQueryService:
        if path is None:
            assert repository_id is not None
            return self._graphs.query(repository_id)  # graph_not_found: no conversation for an unknown repository
        resolved_id = self._graphs.repository_id_for_path(path)
        if repository_id is not None and repository_id != resolved_id:
            raise InvalidQueryError("path and repository_id name different repositories; a conversation is about one.")
        try:
            return self._graphs.query(resolved_id)
        except GraphNotFoundError:
            log_event(logger, logging.INFO, "chat_graph_build", repository_id=resolved_id)
            return self._graphs.build(path).query

    def _graph(self, state: ConversationState) -> GraphQueryService:
        try:
            return self._graphs.query(state.repository_id)
        except GraphNotFoundError:
            raise GraphNotFoundError(
                f"The graph of repository {state.repository_id} is no longer in memory (TRACE_MAX_GRAPHS, or a "
                "restart). Build it again with POST /api/graph; this conversation then continues."
            ) from None

    @staticmethod
    def _locked(state: ConversationState) -> _Lock:
        return _Lock(state)


class _Lock:
    """Hold a conversation's lock, or fail at once with conversation_busy (never queue a request)."""

    def __init__(self, state: ConversationState) -> None:
        self._state = state

    def __enter__(self) -> None:
        if not self._state.lock.acquire(blocking=False):
            raise ConversationBusyError(
                f"Conversation {self._state.conversation_id} is answering another message; send one at a time.")

    def __exit__(self, *_: object) -> None:
        self._state.lock.release()


def _with_stale(limitations: list[str], stale: StaleReport | None) -> list[str]:
    return [stale.note(), *limitations] if stale is not None else list(limitations)


def _elapsed(clock: float) -> float:
    return round((time.perf_counter() - clock) * 1000, 2)
