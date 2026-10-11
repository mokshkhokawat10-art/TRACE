"""Chat errors. Each has a stable ``code`` and HTTP status, like every other ``TraceError``."""

from __future__ import annotations

from app.core.exceptions import TraceError


class ChatError(TraceError):
    code = "chat_error"
    status_code = 400


class ConversationNotFoundError(ChatError):
    """No such conversation: never created, deleted, or dropped from memory (least recently used)."""

    code = "conversation_not_found"
    status_code = 404


class ConversationBusyError(ChatError):
    """The conversation is answering another message; messages are answered one at a time."""

    code = "conversation_busy"
    status_code = 409


class MessageTooLongError(ChatError):
    code = "message_too_long"
    status_code = 422


class ConversationRepositoryMismatchError(ChatError):
    """A request named a repository other than the one the conversation belongs to."""

    code = "conversation_repository_mismatch"
    status_code = 400
