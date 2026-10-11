"""Phase 6: multi-turn conversations through the ConversationManager and the Phase 5 engine (MockLLMProvider)."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest

from ai_support import AIEnv, evidence_id
from app.ai.exceptions import AITimeoutError
from app.ai.models import AnswerConfidence
from app.ai.providers.base import GenerationRequest
from app.ai.providers.mock import MockLLMProvider, heuristic_answer, heuristic_plan
from app.chat.exceptions import ConversationBusyError, ConversationNotFoundError, MessageTooLongError
from app.chat.models import ChatRequest, MessageKind, MessageRole
from app.core.exceptions import GraphNotFoundError
from chat_support import Chat, answering, heuristic, make_manager, planner_questions
from conftest import write_tree


def scripted(answer: str, confidence: str = "HIGH", claims: list[dict[str, Any]] | None = None) -> str:
    return json.dumps({"status": "answer", "answer": answer, "confidence": confidence, "claims": claims or [],
                       "limitations": [], "operations": []})


# -- the spec's conversation -------------------------------------------------------------------------


def test_multi_turn_follow_ups(ai_env: AIEnv) -> None:
    provider = heuristic()
    chat = Chat(make_manager(ai_env, provider), ai_env)

    first = chat.say("Where is AuthService.authenticate defined?")
    assert first.kind is MessageKind.ANSWER and first.role is MessageRole.ASSISTANT
    assert first.referenced_entities[0].role == "subject" and first.referenced_entities[0].name == "AuthService.authenticate"
    assert first.interpreted_question is None and first.resolved_references == []

    second = chat.say("What calls it?")
    target = "`backend/services/auth.py::AuthService.authenticate`"
    assert second.interpreted_question == f"What calls {target}?"
    assert planner_questions(provider)[-1] == f"What calls {target}?"
    assert "FIND_CALLERS" in second.queries_used
    assert [(e.role, e.group, e.name) for e in second.referenced_entities][:2] == [
        ("subject", None, "AuthService.authenticate"), ("result", "callers", "handle_login")]

    third = chat.say("What does this file import?")
    assert third.resolved_references[0].method == "file_of_subject"
    assert third.interpreted_question == "What does `backend/services/auth.py` import?"
    assert {e.name for e in third.referenced_entities if e.group == "dependencies"} >= {"backend/database.py"}

    fourth = chat.say("How does create_app reach connect?")
    assert "FIND_PATH" in fourth.queries_used

    fifth = chat.say("What would be affected if I changed it?")
    assert fifth.kind is MessageKind.CLARIFICATION and fifth.confidence is None and fifth.citations == []
    assert [c.name for c in fifth.clarification.candidates] == ["create_app", "connect", "backend/services/auth.py"]
    assert chat.manager.get(chat.id).metadata.pending_clarification

    sixth = chat.say("the second one")
    assert sixth.interpreted_question == "What would be affected if I changed `backend/database.py::connect`?"
    assert "FIND_IMPACT" in sixth.queries_used and sixth.resolved_references[0].method == "clarification"

    conversation = chat.manager.get(chat.id)
    assert conversation.metadata.turns == 6 and conversation.metadata.focus.name == "connect"
    assert [m.role for m in conversation.messages[:3]] == [MessageRole.SYSTEM, MessageRole.USER, MessageRole.ASSISTANT]


def test_entity_continuity_across_turns(ai_env: AIEnv) -> None:
    provider = heuristic()
    chat = Chat(make_manager(ai_env, provider), ai_env)
    chat.say("Where is AdminUser?")
    sub = chat.say("What are its subclasses?")
    assert "FIND_SUBCLASSES" in sub.queries_used and sub.referenced_entities[0].name == "AdminUser"
    assert any(e.name == "SuperAdmin" for e in sub.referenced_entities)
    base = chat.say("What does it inherit?")
    assert base.referenced_entities[0].name == "AdminUser"  # still AdminUser, not one of its subclasses
    assert planner_questions(provider)[-1] == "What does `backend/models.py::AdminUser` inherit?"


def test_ambiguous_target_is_asked_back_without_a_model_call(ai_env: AIEnv) -> None:
    provider = heuristic()
    chat = Chat(make_manager(ai_env, provider), ai_env)
    reply = chat.say("What calls save?")
    assert reply.kind is MessageKind.CLARIFICATION and provider.requests == []
    assert reply.content.startswith("There are multiple possible targets for `save`. Which one do you mean?")
    assert [e.role for e in reply.referenced_entities] == ["candidate", "candidate"]
    answer = chat.say("User.save")
    assert answer.kind is MessageKind.ANSWER and answer.interpreted_question == "What calls `backend/models.py::User.save`?"
    assert not chat.manager.get(chat.id).metadata.pending_clarification


def test_a_new_question_replaces_a_pending_clarification(ai_env: AIEnv) -> None:
    chat = Chat(make_manager(ai_env, heuristic()), ai_env)
    chat.say("What calls save?")
    reply = chat.say("Where is query_user defined?")
    assert reply.kind is MessageKind.ANSWER and reply.resolved_references == []
    assert not chat.manager.get(chat.id).metadata.pending_clarification


# -- citations and verification are Phase 5's -------------------------------------------------------


def test_chat_citations_are_trace_evidence(ai_env: AIEnv) -> None:
    chat = Chat(make_manager(ai_env, heuristic()), ai_env)
    chat.say("Where is AuthService.authenticate defined?")
    reply = chat.say("What calls it?")
    graph = ai_env.build.graph
    assert reply.citations
    for citation in reply.citations:
        node = graph.node(citation.node_id) if citation.node_id else None
        assert node is not None and citation.file
        if citation.evidence_type.value == "symbol":
            assert (citation.file, citation.start_line, citation.end_line) == (node.file_path, node.start_line, node.end_line)


def test_fabrications_are_still_caught(ai_env: AIEnv) -> None:
    def answer(request: GenerationRequest) -> str:
        symbol = evidence_id(request, type="symbol", name="AuthService.authenticate")
        return scripted(f"It is in `backend/services/auth.py:8-11` [{symbol}], called from `backend/payments.py:7` "
                        "[E77] and `PaymentGateway.charge`.", claims=[
                            {"text": "PaymentGateway.charge calls it at runtime.", "status": "CONFIRMED",
                             "evidence_ids": [symbol]}])

    chat = Chat(make_manager(ai_env, answering(answer)), ai_env)
    reply = chat.say("Where is AuthService.authenticate defined?")
    assert "[unverified citation]" in reply.content and "[not found by TRACE]" in reply.content
    assert reply.claims[0].status.value == "INFERRED" and reply.confidence is not AnswerConfidence.HIGH


def test_code_snippets_must_be_verbatim(ai_env: AIEnv) -> None:
    def answer(request: GenerationRequest) -> str:
        symbol = evidence_id(request, type="symbol", name="AuthService.authenticate")
        return scripted(
            f"`backend/services/auth.py:8-11` [{symbol}]\n\n```python\n"
            "def authenticate(self, username, password):\n    ...\n    return query_user(username, password_hash)\n```\n\n"
            "Simplified:\n\n```python\ndef authenticate(user):\n    return db.check(user)\n```")

    chat = Chat(make_manager(ai_env, answering(answer)), ai_env)
    reply = chat.say("Where is AuthService.authenticate defined?")
    assert "def authenticate(self, username, password):" in reply.content  # verbatim: kept
    assert "db.check" not in reply.content and "[code removed: TRACE could not match it" in reply.content
    assert any("removed 1 code snippet" in note for note in reply.limitations)


def test_long_snippets_are_cut(ai_env: AIEnv) -> None:
    def answer(request: GenerationRequest) -> str:
        message = request.messages[0].content
        lines = re.findall(r"^\s*\d+ \| (.*)$", message, re.MULTILINE)
        body = "\n".join((lines * 10)[:35])
        return scripted(f"Code:\n\n```python\n{body}\n```")

    chat = Chat(make_manager(ai_env, answering(answer)), ai_env)
    reply = chat.say("Where is AuthService defined?")
    block = re.search(r"```python\n(.*?)\n```", reply.content, re.DOTALL)
    assert block is not None and len(block.group(1).split("\n")) == 21 and block.group(1).endswith("...")


# -- failures, limits, lifecycle ----------------------------------------------------------------------


def test_a_failed_turn_keeps_the_question_and_invents_nothing(ai_env: AIEnv) -> None:
    script = iter([None, None])
    def flaky(request: GenerationRequest) -> str:
        if request.purpose == "plan" and next(script, "fail") == "fail":
            raise AITimeoutError("The AI provider did not respond in time.")
        return heuristic_plan(request) if request.purpose == "plan" else heuristic_answer(request)

    chat = Chat(make_manager(ai_env, MockLLMProvider(flaky)), ai_env)
    chat.say("Where is AuthService.authenticate defined?")
    assert chat.say("What calls it?").kind is MessageKind.ANSWER
    before = chat.manager.get(chat.id)
    with pytest.raises(AITimeoutError) as raised:
        chat.say("What does it depend on?")  # resolved, so the engine is called, and the provider fails
    after = chat.manager.get(chat.id)
    kept = after.messages[-1]
    assert [m.message_id for m in after.messages[:-1]] == [m.message_id for m in before.messages]
    assert (kept.role, kept.content, kept.error_code) == (MessageRole.USER, "What does it depend on?", "ai_timeout")
    assert raised.value.details[-1] == {"conversation_id": chat.id, "user_message_id": kept.message_id, "stored": True}
    assert after.metadata.focus == before.metadata.focus and after.metadata.turns == before.metadata.turns


def test_one_message_at_a_time(ai_env: AIEnv) -> None:
    chat = Chat(make_manager(ai_env, heuristic()), ai_env)
    with chat.state.lock:
        with pytest.raises(ConversationBusyError) as raised:
            chat.say("What calls connect?")
    assert raised.value.code == "conversation_busy" and raised.value.status_code == 409


def test_message_length_limit(ai_env: AIEnv) -> None:
    chat = Chat(make_manager(ai_env, heuristic(), max_message_length=40), ai_env)
    with pytest.raises(MessageTooLongError):
        chat.say("What calls the function that handles the login of the users?")
    assert chat.manager.get(chat.id).metadata.message_count == 1


def test_stored_history_is_bounded(ai_env: AIEnv) -> None:
    chat = Chat(make_manager(ai_env, heuristic(), max_messages_per_conversation=10), ai_env)
    for _ in range(7):
        chat.say("Where is connect defined?")
    conversation = chat.manager.get(chat.id)
    assert conversation.metadata.message_count == 10 and conversation.metadata.dropped_messages == 5
    assert chat.manager.messages(chat.id, limit=3).total == 10 and len(chat.manager.messages(chat.id, limit=3).messages) == 3


def test_clear_and_delete(ai_env: AIEnv) -> None:
    chat = Chat(make_manager(ai_env, heuristic()), ai_env)
    chat.say("Where is AuthService.authenticate defined?")
    cleared = chat.manager.clear(chat.id)
    assert [m.role for m in cleared.messages] == [MessageRole.SYSTEM] and cleared.metadata.focus is None
    reply = chat.say("What calls it?")
    assert reply.kind is MessageKind.CLARIFICATION and reply.clarification.reason == "unresolved_reference"
    chat.manager.delete(chat.id)
    with pytest.raises(ConversationNotFoundError):
        chat.say("What calls connect?")


def test_post_chat_creates_and_continues(ai_env: AIEnv) -> None:
    manager = make_manager(ai_env, heuristic())
    repository_id = ai_env.build.graph.repository_id
    first = manager.chat(ChatRequest(repository_id=repository_id, content="Where is AuthService.authenticate defined?"))
    second = manager.chat(ChatRequest(conversation_id=first.conversation_id, content="What calls it?"))
    assert second.conversation_id == first.conversation_id and second.resolved_references[0].phrase == "it"
    failing = make_manager(ai_env, MockLLMProvider([AITimeoutError("slow")]))
    with pytest.raises(AITimeoutError) as raised:
        failing.chat(ChatRequest(repository_id=repository_id, content="Where is connect?"))
    created = raised.value.details[-1]["conversation_id"]  # the error names the new conversation: retry there
    assert [m.content for m in failing.get(created).messages[1:]] == ["Where is connect?"]


def test_conversation_survives_a_graph_rebuild(tmp_path_factory: pytest.TempPathFactory) -> None:
    """When the graph store drops a conversation's graph, sending fails clearly; rebuilding resumes it."""
    from ai_support import AI_REPO, AIEnv
    from app.core.config import AISettings, Settings
    from app.services.analysis_service import AnalysisService
    from app.services.graph_service import GraphService
    from app.services.query_service import QueryService

    base = tmp_path_factory.mktemp("rebuild")
    first = write_tree(base / "repo", AI_REPO)
    other = write_tree(base / "other", {"other.py": "def other():\n    pass\n"})
    settings = Settings(log_level="WARNING", max_graphs=1, ai=AISettings(provider="mock"))
    graphs = GraphService(settings, AnalysisService(settings))
    env = AIEnv(first, settings, graphs, QueryService(settings, graphs), graphs.build(str(first)))
    chat = Chat(make_manager(env, heuristic()), env)
    chat.say("Where is AuthService.authenticate defined?")
    graphs.build(str(other))  # a store of one graph drops the conversation's graph
    with pytest.raises(GraphNotFoundError) as raised:
        chat.say("What calls it?")
    assert "Build it again with POST /api/graph" in raised.value.message
    kept = chat.manager.get(chat.id).messages[-1]
    assert (kept.content, kept.error_code) == ("What calls it?", "graph_not_found")  # kept, not answered
    graphs.build(str(first))
    assert chat.say("What calls it?").interpreted_question == (
        "What calls `backend/services/auth.py::AuthService.authenticate`?")
