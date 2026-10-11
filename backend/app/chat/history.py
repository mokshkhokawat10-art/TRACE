"""In-memory conversation storage, bounded in every direction.

* At most ``max_conversations`` conversations; the least recently used is dropped first.
* At most ``max_messages_per_conversation`` messages per conversation; the oldest are dropped first (counted
  in ``dropped_messages``).
* Per answered turn, the entities TRACE tracked (``Turn``), at most ``MAX_TURNS``.

Nothing is written to disk: conversations end with the process. Each conversation has its own lock,
so its messages are answered one at a time and never interleave.
"""

from __future__ import annotations

import secrets
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.chat.exceptions import ConversationNotFoundError
from app.chat.models import (
    ChatMessage,
    Clarification,
    Conversation,
    ConversationMetadata,
    MessageKind,
    MessageRole,
    ReferencedEntity,
)

MAX_TURNS = 50  # entity memory per conversation; older turns are only reachable through their messages


def now() -> datetime:
    return datetime.now(timezone.utc)


def new_conversation_id() -> str:
    return f"conv_{secrets.token_hex(12)}"  # unguessable: a conversation id is its only handle


def new_message_id() -> str:
    return f"msg_{secrets.token_hex(8)}"


@dataclass
class Turn:
    """What one answered question was about: TRACE's structured memory for follow-up questions."""

    message_id: str  # the assistant message
    subject: ReferencedEntity | None  # what "it" means after this turn
    entities: list[ReferencedEntity]  # subject first, then results and mentions
    ambiguous_subjects: list[ReferencedEntity] = field(default_factory=list)  # e.g. both ends of a path
    analysis_id: str | None = None  # the repository analysis the entities come from


@dataclass
class PendingClarification:
    """A question TRACE asked back. The next message may pick one of the candidates."""

    question: str  # the question with every reference resolved except ``phrase``
    phrase: str
    clarification: Clarification
    candidates: list[ReferencedEntity]
    replace_span: tuple[int, int]  # where ``phrase`` is in ``question``
    possessive: bool = False


@dataclass
class ConversationState:
    conversation_id: str
    repository_id: str
    repository_name: str | None
    created_at: datetime
    updated_at: datetime
    messages: list[ChatMessage] = field(default_factory=list)
    turns: list[Turn] = field(default_factory=list)
    pending: PendingClarification | None = None
    dropped_messages: int = 0
    analysis_id: str | None = None  # the repository analysis the tracked entities match
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def focus(self) -> ReferencedEntity | None:
        for turn in reversed(self.turns):
            if turn.subject is not None:
                return turn.subject
        return None

    def snapshot(self, limit: int | None = None) -> Conversation:
        messages = self.messages[-limit:] if limit else list(self.messages)
        return Conversation(
            conversation_id=self.conversation_id, repository_id=self.repository_id, created_at=self.created_at,
            updated_at=self.updated_at, messages=[message.model_copy(deep=True) for message in messages],
            metadata=ConversationMetadata(
                repository_name=self.repository_name, message_count=len(self.messages),
                turns=sum(1 for message in self.messages if message.role is MessageRole.ASSISTANT),
                dropped_messages=self.dropped_messages, focus=self.focus,
                pending_clarification=self.pending is not None, analysis_id=self.analysis_id,
            ),
        )


def system_message(content: str) -> ChatMessage:
    return ChatMessage(message_id=new_message_id(), role=MessageRole.SYSTEM, kind=MessageKind.NOTICE,
                       content=content, timestamp=now())


class ConversationStore:
    def __init__(self, max_conversations: int, max_messages_per_conversation: int) -> None:
        self._max_conversations = max_conversations
        self._max_messages = max_messages_per_conversation
        self._conversations: OrderedDict[str, ConversationState] = OrderedDict()
        self._lock = threading.Lock()
        self.evicted = 0

    def create(self, repository_id: str, repository_name: str | None, notice: str,
               analysis_id: str | None = None) -> ConversationState:
        created = now()
        state = ConversationState(new_conversation_id(), repository_id, repository_name, created, created,
                                  analysis_id=analysis_id)
        state.messages.append(system_message(notice))
        with self._lock:
            self._conversations[state.conversation_id] = state
            while len(self._conversations) > self._max_conversations:
                self._conversations.popitem(last=False)
                self.evicted += 1
        return state

    def get(self, conversation_id: str) -> ConversationState:
        with self._lock:
            state = self._conversations.get(conversation_id)
            if state is None:
                raise ConversationNotFoundError(
                    f"No conversation {conversation_id!r}. It may have been deleted, or dropped from memory "
                    "(TRACE_CHAT_MAX_CONVERSATIONS); start a new one."
                )
            self._conversations.move_to_end(conversation_id)
            return state

    def delete(self, conversation_id: str) -> None:
        with self._lock:
            if self._conversations.pop(conversation_id, None) is None:
                raise ConversationNotFoundError(f"No conversation {conversation_id!r}.")

    def append(self, state: ConversationState, *messages: ChatMessage, turn: Turn | None = None) -> None:
        """Add messages (and the turn's entities); drop the oldest beyond the limits."""
        state.messages.extend(messages)
        overflow = len(state.messages) - self._max_messages
        if overflow > 0:
            del state.messages[:overflow]
            state.dropped_messages += overflow
        if turn is not None:
            state.turns.append(turn)
            del state.turns[:-MAX_TURNS]
        state.updated_at = now()

    def clear(self, state: ConversationState, notice: str) -> None:
        state.messages = [system_message(notice)]
        state.turns = []
        state.pending = None
        state.dropped_messages = 0
        state.updated_at = now()

    def __len__(self) -> int:
        with self._lock:
            return len(self._conversations)
