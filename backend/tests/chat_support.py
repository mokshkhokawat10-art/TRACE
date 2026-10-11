"""Shared helpers for the Phase 6 chat tests (not a test file).

Chats run on ``ai_support.AI_REPO`` (the Phase 4 repository plus secrets and injection text) with
``MockLLMProvider``: no network, no key. ``heuristic`` plans by itself; ``answering`` keeps the
heuristic planner and scripts only the answers.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ai_support import AIEnv
from app.ai.providers.base import GenerationRequest
from app.ai.providers.mock import MockLLMProvider, heuristic_answer, heuristic_plan
from app.chat.history import ConversationState, Turn, now
from app.chat.manager import ConversationManager
from app.chat.models import ChatReply, CreateConversationRequest, ReferencedEntity
from app.core.config import ChatSettings
from app.services.ai_service import AIService


def make_manager(ai_env: AIEnv, provider: MockLLMProvider | None = None, **chat: Any) -> ConversationManager:
    settings = ai_env.settings.model_copy(update={"chat": ChatSettings(**chat)})
    ai_service = AIService(settings, ai_env.graphs, ai_env.queries, provider=provider or MockLLMProvider())
    return ConversationManager(settings, ai_env.graphs, ai_env.queries, ai_service)


def answering(answer: Callable[[GenerationRequest], str]) -> MockLLMProvider:
    """The heuristic planner, with scripted answers."""
    return MockLLMProvider(lambda request: heuristic_plan(request) if request.purpose == "plan" else answer(request))


def heuristic() -> MockLLMProvider:
    return MockLLMProvider(lambda request: heuristic_plan(request) if request.purpose == "plan"
                           else heuristic_answer(request))


class Chat:
    """A conversation driven through the ConversationManager."""

    def __init__(self, manager: ConversationManager, ai_env: AIEnv) -> None:
        self.manager = manager
        self.id = manager.create(CreateConversationRequest(repository_id=ai_env.build.graph.repository_id)).conversation_id

    def say(self, content: str) -> ChatReply:
        return self.manager.send(self.id, content)

    @property
    def state(self) -> ConversationState:
        return self.manager.store.get(self.id)


def entity(name: str, kind: str = "method", file_path: str | None = "backend/services/auth.py", *,
           node_id: str | None = None, role: str = "result", group: str | None = None,
           start_line: int | None = 1) -> ReferencedEntity:
    return ReferencedEntity(node_id=node_id or f"symbol_{abs(hash(name)) % 16**16:016x}", name=name, kind=kind,
                            file_path=file_path, start_line=start_line, role=role, group=group)  # type: ignore[arg-type]


def state_with(*turns: Turn, repository_id: str = "repo_test") -> ConversationState:
    created = now()
    state = ConversationState("conv_" + "0" * 24, repository_id, "repo", created, created)
    state.turns.extend(turns)
    return state


def planner_questions(provider: MockLLMProvider) -> list[str]:
    """The question each planning request carried."""
    out = []
    for request in provider.requests:
        if request.purpose == "plan":
            message = request.messages[0].content
            out.append(message.split("<question>\n", 1)[1].split("\n</question>", 1)[0])
    return out
