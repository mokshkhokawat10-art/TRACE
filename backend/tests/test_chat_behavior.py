"""Phase 6: errors, failure behavior, history hygiene, limits and performance (spec sections 19-28, 32)."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from ai_support import ANTHROPIC_TEST_KEY, AIEnv, make_env
from app.ai.exceptions import AITimeoutError
from app.ai.models import AnswerConfidence
from app.ai.providers.base import GenerationRequest
from app.ai.providers.mock import MockLLMProvider, heuristic_answer, heuristic_plan
from app.chat.exceptions import ConversationBusyError
from app.chat.manager import INSUFFICIENT
from app.chat.models import MessageKind
from app.core.config import ChatSettings, Settings
from chat_support import Chat, heuristic, make_manager
from conftest import write_tree


def test_query_failures_are_reported_not_fatal(ai_env: AIEnv) -> None:
    reply = Chat(make_manager(ai_env, heuristic()), ai_env).say("What calls DoesNotExistAnywhere?")
    assert reply.kind is MessageKind.ANSWER and "FIND_CALLERS" in reply.queries_used
    assert any("found nothing to run on" in note for note in reply.limitations)


def test_insufficient_evidence_is_said_plainly(ai_env: AIEnv) -> None:
    reply = Chat(make_manager(ai_env, heuristic()), ai_env).say("Where is the kubernetes operator configured?")
    assert reply.confidence is AnswerConfidence.INSUFFICIENT_EVIDENCE and reply.evidence_count == 0
    assert reply.content == INSUFFICIENT == "I don't have enough evidence in TRACE's analysis to answer that reliably."
    assert reply.citations == []


def test_secrets_are_never_stored_in_history(ai_env: AIEnv) -> None:
    chat = Chat(make_manager(ai_env, heuristic()), ai_env)
    reply = chat.say(f"Where is load_settings? Use the key {ANTHROPIC_TEST_KEY} if needed.")
    stored = chat.manager.get(chat.id).model_dump_json()
    assert ANTHROPIC_TEST_KEY not in stored and ANTHROPIC_TEST_KEY not in reply.model_dump_json()
    assert "Use the key [REDACTED] if needed." in chat.manager.get(chat.id).messages[1].content


def test_an_unanswered_question_is_kept_and_marked_for_the_model(ai_env: AIEnv) -> None:
    failures = iter([AITimeoutError("Timed out.")])

    def flaky(request: GenerationRequest) -> str:
        if request.purpose == "plan" and "Where is connect" in request.messages[0].content:
            error = next(failures, None)
            if error is not None:
                raise error
        return heuristic_plan(request) if request.purpose == "plan" else heuristic_answer(request)

    provider = MockLLMProvider(flaky)
    chat = Chat(make_manager(ai_env, provider), ai_env)
    with pytest.raises(AITimeoutError):
        chat.say("Where is connect defined?")
    chat.say("Where is connect defined?")  # sent again: answered
    context = provider.requests[-1].messages[0].content
    assert "USER (not answered: ai_timeout): Where is connect defined?" in context
    roles = [(m.role.value, m.error_code) for m in chat.manager.get(chat.id).messages[1:]]
    assert roles == [("USER", "ai_timeout"), ("USER", None), ("ASSISTANT", None)]


def test_delete_and_clear_wait_for_the_answer_in_progress(ai_env: AIEnv) -> None:
    chat = Chat(make_manager(ai_env, heuristic()), ai_env)
    with chat.state.lock:
        for action in (lambda: chat.manager.delete(chat.id), lambda: chat.manager.clear(chat.id)):
            with pytest.raises(ConversationBusyError):
                action()
    assert chat.manager.delete(chat.id).deleted


def test_limit_names_from_the_specification() -> None:
    chat = Settings.from_env({"TRACE_CHAT_MAX_CONTEXT_SIZE": "4000", "TRACE_CHAT_MAX_REFERENCED_ENTITIES": "7",
                              "TRACE_CHAT_MAX_MESSAGES_PER_CONVERSATION": "30"}).chat
    assert (chat.max_context_characters, chat.max_evidence_items, chat.max_messages_per_conversation) == (4000, 7, 30)
    both = ChatSettings.from_env({"TRACE_CHAT_MAX_CONTEXT_SIZE": "4000", "TRACE_CHAT_MAX_CONTEXT_CHARACTERS": "5000"})
    assert both.max_context_characters == 5000  # the field's own name wins


def test_show_me_the_source_is_about_the_current_subject(ai_env: AIEnv) -> None:
    provider = heuristic()
    chat = Chat(make_manager(ai_env, provider), ai_env)
    chat.say("Where is AuthService.authenticate defined?")
    reply = chat.say("Show me the relevant source locations.")
    assert reply.interpreted_question == (
        "Show me the relevant source locations of `backend/services/auth.py::AuthService.authenticate`.")
    assert any(citation.symbol == "AuthService.authenticate" for citation in reply.citations)
    named = chat.say("Show me the code of connect.")
    assert named.interpreted_question is None  # a name is given: nothing to resolve


# -- performance (section 32) ----------------------------------------------------------------------------


def synthetic_repository(modules: int) -> dict[str, str]:
    files = {"pkg/__init__.py": ""}
    for index in range(modules):
        nxt = f"from pkg.m{index + 1} import f{index + 1}\n\n\n" if index + 1 < modules else ""
        call = f"    return f{index + 1}(x) + helper{index}(x)\n" if index + 1 < modules else "    return x\n"
        files[f"pkg/m{index}.py"] = (f"{nxt}def helper{index}(x):\n    return x\n\n\nclass Service{index}:\n"
                                     f"    def run(self, x):\n        return f{index}(x)\n\n\ndef f{index}(x):\n{call}")
    return files


def test_a_multi_message_conversation_is_fast_and_never_rebuilds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = make_env(write_tree(tmp_path / "synthetic", synthetic_repository(150)))
    builds: list[str] = []
    original = env.graphs.build
    monkeypatch.setattr(env.graphs, "build", lambda *args, **kwargs: builds.append("build") or original(*args, **kwargs))
    chat = Chat(make_manager(env, heuristic()), env)
    durations = []
    for question in ("Where is f40 defined?", "What calls it?", "What does it depend on?", "Which files depend on it?",
                     "What could be affected if it changes?", "Where is Service75 defined?", "What calls this class?",
                     "Show me the relevant source locations."):
        clock = time.perf_counter()
        reply = chat.say(question)
        durations.append(time.perf_counter() - clock)
        assert reply.kind is MessageKind.ANSWER, question
    assert builds == []  # the graph built once, before the conversation, is reused for every message
    assert max(durations) < 5.0 and sum(durations) < 15.0, durations  # generous: CI machines throttle
