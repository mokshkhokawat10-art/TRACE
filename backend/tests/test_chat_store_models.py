"""Phase 6: chat settings, request models and the bounded in-memory conversation store."""

from __future__ import annotations

import re
from typing import Any

import pytest
from pydantic import ValidationError

from app.chat.exceptions import ConversationNotFoundError
from app.chat.history import MAX_TURNS, ConversationStore, Turn, now
from app.chat.models import (
    CONVERSATION_ID_PATTERN,
    ChatMessage,
    ChatRequest,
    CreateConversationRequest,
    MessageKind,
    MessageRole,
    SendMessageRequest,
)
from app.core.config import ChatSettings, Settings


def test_chat_settings_defaults_and_environment() -> None:
    defaults = ChatSettings()
    assert (defaults.max_messages, defaults.max_message_length, defaults.max_context_characters,
            defaults.max_evidence_items) == (10, 2_000, 6_000, 20)
    settings = Settings.from_env({"TRACE_CHAT_MAX_MESSAGES": "4", "TRACE_CHAT_MAX_MESSAGE_LENGTH": "500",
                                  "TRACE_CHAT_MAX_CONTEXT_CHARACTERS": "3000", "TRACE_CHAT_MAX_EVIDENCE_ITEMS": "5",
                                  "TRACE_CHAT_MAX_CONVERSATIONS": "7", "TRACE_CHAT_MAX_MESSAGES_PER_CONVERSATION": "50"})
    chat = settings.chat
    assert (chat.max_messages, chat.max_message_length, chat.max_context_characters, chat.max_evidence_items,
            chat.max_conversations, chat.max_messages_per_conversation) == (4, 500, 3_000, 5, 7, 50)


@pytest.mark.parametrize(("name", "value"), [
    ("TRACE_CHAT_MAX_MESSAGES", "-1"), ("TRACE_CHAT_MAX_MESSAGE_LENGTH", "100000"),
    ("TRACE_CHAT_MAX_CONTEXT_CHARACTERS", "10"), ("TRACE_CHAT_MAX_EVIDENCE_ITEMS", "0"),
    ("TRACE_CHAT_MAX_CONVERSATIONS", "many"), ("TRACE_CHAT_MAX_MESSAGES_PER_CONVERSATION", "1"),
])
def test_invalid_chat_settings_are_rejected(name: str, value: str) -> None:
    with pytest.raises(ValidationError):
        ChatSettings.from_env({name: value})


# -- requests ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("body", [
    {"content": "x", "role": "SYSTEM"},
    {"content": "x", "role": "ASSISTANT"},
    {"content": "x", "kind": "notice"},
    {"content": ""},
    {"content": "   \n "},
    {"content": "a\x00b"},
    {"content": "x" * 2_001},
    {},
])
def test_only_user_content_can_be_sent(body: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        SendMessageRequest.model_validate(body)


def test_content_is_trimmed_and_multiline_is_allowed() -> None:
    assert SendMessageRequest(content="  What calls it?\n\tThanks  ").content == "What calls it?\n\tThanks"


@pytest.mark.parametrize("body", [
    {"content": "hi"},
    {"content": "hi", "conversation_id": "conv_123"},
    {"content": "hi", "conversation_id": "conv_" + "g" * 24},
    {"content": "hi", "repository_id": "repo_1", "role": "SYSTEM"},
    {"content": "", "repository_id": "repo_1"},
])
def test_invalid_chat_requests(body: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ChatRequest.model_validate(body)


def test_create_requires_a_repository() -> None:
    with pytest.raises(ValidationError):
        CreateConversationRequest.model_validate({})
    with pytest.raises(ValidationError):
        CreateConversationRequest.model_validate({"repository_id": "repo_1", "messages": []})
    assert CreateConversationRequest(repository_id="repo_1").repository_id == "repo_1"


# -- store ---------------------------------------------------------------------------------------------


def message(content: str = "q") -> ChatMessage:
    return ChatMessage(message_id="msg_x", role=MessageRole.USER, kind=MessageKind.QUESTION, content=content,
                       timestamp=now())


def test_conversations_start_with_a_system_notice_and_unguessable_ids() -> None:
    store = ConversationStore(10, 50)
    first, second = store.create("repo_a", "a", "about a"), store.create("repo_a", "a", "about a")
    assert re.match(CONVERSATION_ID_PATTERN, first.conversation_id) and first.conversation_id != second.conversation_id
    assert [(m.role, m.kind, m.content) for m in first.messages] == [(MessageRole.SYSTEM, MessageKind.NOTICE, "about a")]
    assert first.repository_id == "repo_a" and first.snapshot().metadata.turns == 0


def test_unknown_and_deleted_conversations() -> None:
    store = ConversationStore(10, 50)
    state = store.create("repo_a", "a", "n")
    store.delete(state.conversation_id)
    for action in (lambda: store.get(state.conversation_id), lambda: store.delete(state.conversation_id),
                   lambda: store.get("conv_" + "f" * 24)):
        with pytest.raises(ConversationNotFoundError) as raised:
            action()
        assert raised.value.code == "conversation_not_found" and raised.value.status_code == 404


def test_least_recently_used_conversations_are_dropped() -> None:
    store = ConversationStore(2, 50)
    old, middle = store.create("r", None, "n"), store.create("r", None, "n")
    store.get(old.conversation_id)  # used: now the most recent
    store.create("r", None, "n")
    assert len(store) == 2 and store.evicted == 1
    store.get(old.conversation_id)
    with pytest.raises(ConversationNotFoundError):
        store.get(middle.conversation_id)


def test_messages_and_turns_are_bounded() -> None:
    store = ConversationStore(5, 10)
    state = store.create("r", None, "n")
    for number in range(15):
        store.append(state, message(f"q{number}"), turn=Turn(f"msg_{number}", None, []))
    assert len(state.messages) == 10 and state.dropped_messages == 6
    assert state.messages[-1].content == "q14"
    for number in range(MAX_TURNS + 5):
        store.append(state, turn=Turn(f"msg_t{number}", None, []))
    assert len(state.turns) == MAX_TURNS and state.turns[-1].message_id == f"msg_t{MAX_TURNS + 4}"


def test_clear_forgets_messages_turns_and_pending_questions() -> None:
    store = ConversationStore(5, 10)
    state = store.create("r", None, "n")
    store.append(state, message(), turn=Turn("msg_1", None, []))
    store.clear(state, "cleared")
    assert [m.content for m in state.messages] == ["cleared"] and state.turns == [] and state.pending is None


def test_snapshots_are_copies() -> None:
    store = ConversationStore(5, 10)
    state = store.create("r", None, "n")
    snapshot = state.snapshot()
    snapshot.messages[0].content = "tampered"
    snapshot.messages.clear()
    assert state.messages[0].content == "n"
