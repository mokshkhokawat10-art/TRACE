"""Codebase chat endpoints (Phase 6).

Conversations about one repository, answered by the Phase 5 reasoning engine. Routes only translate
HTTP; the work is in ``ConversationManager``. Clients send only user messages (``content``): there is
no way to submit a SYSTEM or ASSISTANT message. ``DELETE`` and ``/clear`` remove chat history from
TRACE's memory; nothing touches the repository.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi import Path as PathParam

from app.api.dependencies import get_chat_manager
from app.api.errors import CHAT_ERROR_RESPONSES
from app.chat.manager import ConversationManager
from app.chat.models import (
    CONVERSATION_ID_PATTERN,
    ChatReply,
    ChatRequest,
    Conversation,
    CreateConversationRequest,
    DeletedConversation,
    MessageList,
    SendMessageRequest,
)

router = APIRouter(prefix="/chat", tags=["chat"])

Manager = Annotated[ConversationManager, Depends(get_chat_manager)]
ConversationId = Annotated[str, PathParam(pattern=CONVERSATION_ID_PATTERN, description="From POST /api/chat/conversations.")]


@router.post("", response_model=ChatReply, responses=CHAT_ERROR_RESPONSES, summary="Send a chat message")
def chat(request: ChatRequest, manager: Manager) -> ChatReply:
    """One message: to ``conversation_id``, or to a new conversation about ``repository_id`` (or ``path``).

    The reply is the assistant message with ``conversation_id``, so the next message can continue it.
    """
    return manager.chat(request)


@router.post("/conversations", response_model=Conversation, responses=CHAT_ERROR_RESPONSES,
             summary="Create a conversation about a repository")
def create_conversation(request: CreateConversationRequest, manager: Manager) -> Conversation:
    """The repository must exist: a graph built with POST /api/graph (``repository_id``), or a ``path``
    whose graph is built read-only if needed. A conversation belongs to that repository only."""
    return manager.create(request)


@router.get("/conversations/{conversation_id}", response_model=Conversation, responses=CHAT_ERROR_RESPONSES,
            summary="Get a conversation")
def get_conversation(conversation_id: ConversationId, manager: Manager) -> Conversation:
    return manager.get(conversation_id)


@router.get("/conversations/{conversation_id}/messages", response_model=MessageList, responses=CHAT_ERROR_RESPONSES,
            summary="List a conversation's messages")
def list_messages(conversation_id: ConversationId, manager: Manager,
                  limit: Annotated[int | None, Query(ge=1, le=10_000, description="Only the most recent messages.")] = None,
                  ) -> MessageList:
    return manager.messages(conversation_id, limit)


@router.post("/conversations/{conversation_id}/messages", response_model=ChatReply, responses=CHAT_ERROR_RESPONSES,
             summary="Send a message in a conversation")
def send_message(conversation_id: ConversationId, request: SendMessageRequest, manager: Manager) -> ChatReply:
    """Answer a question in the context of the conversation. Follow-ups such as "What calls it?" are
    resolved from earlier answers; an ambiguous target is asked back (``kind: clarification``)."""
    return manager.send(conversation_id, request.content)


@router.post("/conversations/{conversation_id}/clear", response_model=Conversation, responses=CHAT_ERROR_RESPONSES,
             summary="Clear a conversation's history")
def clear_conversation(conversation_id: ConversationId, manager: Manager) -> Conversation:
    return manager.clear(conversation_id)


@router.delete("/conversations/{conversation_id}", response_model=DeletedConversation, responses=CHAT_ERROR_RESPONSES,
               summary="Delete a conversation")
def delete_conversation(conversation_id: ConversationId, manager: Manager) -> DeletedConversation:
    return manager.delete(conversation_id)
