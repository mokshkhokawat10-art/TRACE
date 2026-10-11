"""Phase 6 codebase chat: multi-turn conversations about one repository, on top of the AI reasoning engine.

    Chat API -> ConversationManager -> ReferenceResolver -> ConversationContextBuilder
             -> AIReasoningEngine (Phase 5) -> query planner -> query engine -> knowledge graph -> evidence
             -> answer with citations -> conversation history (with tracked entities) -> reply

The chat layer is orchestration and memory, not a second reasoning engine. It keeps each
conversation bound to one repository, resolves follow-up references ("it", "those callers")
deterministically from TRACE's evidence, asks back when a target is ambiguous, and sends the model
a bounded, untrusted conversation context. Everything is in memory and read-only.

Modules: ``manager`` (ConversationManager), ``history`` (bounded in-memory store), ``resolution``
(follow-up references and ambiguous names), ``entities`` (structured memory of each answer),
``context`` (bounded conversation context), ``staleness`` (re-analysis: re-check tracked entities),
``markdown`` (safe Markdown), ``models``, ``exceptions``.
"""

from __future__ import annotations

from app.chat.manager import ConversationManager
from app.chat.models import ChatMessage, ChatReply, Conversation, MessageRole

__all__ = ["ChatMessage", "ChatReply", "Conversation", "ConversationManager", "MessageRole"]
