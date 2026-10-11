"""Chat contracts (Phase 6): conversations, messages, tracked entities, resolved references, requests.

A conversation belongs to exactly one repository. Its messages have one of three roles: USER (what
the developer asked), ASSISTANT (TRACE's answers and clarification questions) and SYSTEM (notices
TRACE adds, such as "history cleared"). Clients can only send USER messages: no request model has a
``role`` field, and unknown fields are rejected.

Assistant answers keep Phase 5's contract: ``confidence`` is one of four values, ``citations`` are
built from TRACE evidence, and ``claims`` are CONFIRMED, INFERRED or UNKNOWN.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.ai.models import AIUsage, AnswerConfidence, Citation, Claim
from app.query import limits as query_limits

MAX_CONTENT_CHARS = 2_000  # the hard ceiling; TRACE_CHAT_MAX_MESSAGE_LENGTH may set a lower one
CONVERSATION_ID_PATTERN = r"^conv_[0-9a-f]{24}$"


class MessageRole(str, Enum):
    USER = "USER"
    ASSISTANT = "ASSISTANT"
    SYSTEM = "SYSTEM"


class MessageKind(str, Enum):
    QUESTION = "question"  # USER
    ANSWER = "answer"  # ASSISTANT: an evidence-based answer from the reasoning engine
    CLARIFICATION = "clarification"  # ASSISTANT: TRACE could not tell what a reference means and asks
    NOTICE = "notice"  # SYSTEM


EntityRole = Literal["subject", "result", "mentioned", "candidate"]


class ReferencedEntity(BaseModel):
    """A repository node a turn was about, tracked so later questions can refer to it."""

    node_id: str
    name: str = Field(..., description="Qualified name of a symbol, or the path of a file or directory.")
    kind: str = Field(..., description="Symbol type (method, class...) or node type (file, directory).")
    file_path: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    role: EntityRole = Field(..., description="subject: what the question was about; result: what TRACE found "
                             "for it; mentioned: other cited nodes; candidate: a choice in a clarification.")
    group: str | None = Field(default=None, description="For results: callers, callees, dependents, matches...")
    relationship: str | None = Field(default=None, description="The relationship that linked it, e.g. calls.")
    source_query: str | None = Field(default=None, description="The TRACE query that produced it.")


ReferenceMethod = Literal["subject", "typed", "group", "file_of_subject", "clarification"]


class ResolvedReference(BaseModel):
    """How TRACE resolved a reference such as "it" or "those callers" in a question, deterministically."""

    phrase: str = Field(..., description="The words in the question.")
    method: ReferenceMethod
    entities: list[ReferencedEntity]
    from_message_id: str | None = Field(default=None, description="The earlier answer the entities come from.")


class ClarificationCandidate(BaseModel):
    number: int
    node_id: str
    name: str
    kind: str
    file_path: str | None = None
    start_line: int | None = None


class Clarification(BaseModel):
    reason: Literal["ambiguous_name", "ambiguous_reference", "unresolved_reference"]
    phrase: str = Field(..., description="The name or reference TRACE could not resolve to one target.")
    candidates: list[ClarificationCandidate] = Field(default_factory=list)


class ChatMessage(BaseModel):
    message_id: str
    role: MessageRole
    kind: MessageKind
    content: str = Field(..., description="Plain text (USER) or Markdown without HTML (ASSISTANT, SYSTEM).")
    timestamp: datetime
    confidence: AnswerConfidence | None = Field(default=None, description="Answers only.")
    citations: list[Citation] = Field(default_factory=list)
    evidence_count: int | None = None
    queries_used: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    referenced_entities: list[ReferencedEntity] = Field(default_factory=list)
    claims: list[Claim] = Field(default_factory=list)
    resolved_references: list[ResolvedReference] = Field(default_factory=list)
    interpreted_question: str | None = Field(
        default=None, description="The question TRACE answered, when it differs from what was typed "
        "(references replaced by exact targets).",
    )
    clarification: Clarification | None = None
    usage: AIUsage | None = None
    analysis_id: str | None = Field(default=None, description="ASSISTANT: the repository analysis the answer "
                                    "came from. After a re-analysis, earlier answers keep their own.")
    error_code: str | None = Field(default=None, description="USER: answering this message failed with this "
                                   "error; the message was kept and can be sent again.")


class ConversationMetadata(BaseModel):
    repository_name: str | None = None
    message_count: int
    turns: int = Field(..., description="Questions answered or clarified.")
    dropped_messages: int = Field(0, description="Oldest messages dropped by TRACE_CHAT_MAX_MESSAGES_PER_CONVERSATION.")
    focus: ReferencedEntity | None = Field(default=None, description="What 'it' currently refers to.")
    pending_clarification: bool = False
    analysis_id: str | None = Field(default=None, description="The repository analysis the latest turn used.")


class Conversation(BaseModel):
    conversation_id: str
    repository_id: str
    created_at: datetime
    updated_at: datetime
    messages: list[ChatMessage]
    metadata: ConversationMetadata


class MessageList(BaseModel):
    conversation_id: str
    repository_id: str
    total: int
    messages: list[ChatMessage]


class DeletedConversation(BaseModel):
    conversation_id: str
    deleted: bool = True


class ChatReply(ChatMessage):
    """An assistant message, with the conversation it belongs to and the stored question it answers."""

    conversation_id: str
    repository_id: str
    user_message_id: str


# -- requests -------------------------------------------------------------------------------------


def _clean_content(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("content must not be blank")
    if any(ord(ch) < 32 and ch not in "\n\t" for ch in value):
        raise ValueError("content must not contain control characters")
    return value


class CreateConversationRequest(BaseModel):
    """Body of ``POST /api/chat/conversations``: the repository the conversation is about."""

    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [{"repository_id": "repo_0123456789abcdef"}]})

    repository_id: str | None = Field(default=None, min_length=1, max_length=query_limits.MAX_REPOSITORY_ID_LENGTH,
                                      description="A graph built with POST /api/graph.")
    path: str | None = Field(default=None, min_length=1, max_length=4096,
                             description="Alternative: the repository's path (its graph is built read-only if needed).")

    @model_validator(mode="after")
    def _repository_given(self) -> CreateConversationRequest:
        if self.repository_id is None and self.path is None:
            raise ValueError("give the repository_id (or path) the conversation is about")
        return self


class SendMessageRequest(BaseModel):
    """Body of ``POST /api/chat/conversations/{id}/messages``. Only user messages can be sent."""

    model_config = ConfigDict(extra="forbid",
                              json_schema_extra={"examples": [{"content": "Where is authentication handled?"}]})

    content: str = Field(..., min_length=1, max_length=MAX_CONTENT_CHARS)

    @field_validator("content")
    @classmethod
    def _content(cls, value: str) -> str:
        return _clean_content(value)


class ChatRequest(BaseModel):
    """Body of ``POST /api/chat``: one message, to an existing conversation or a new one."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [
            {"repository_id": "repo_0123456789abcdef", "content": "Where is authentication handled?"},
            {"conversation_id": "conv_0123456789abcdef01234567", "content": "What calls it?"},
        ]},
    )

    content: str = Field(..., min_length=1, max_length=MAX_CONTENT_CHARS)
    conversation_id: str | None = Field(default=None, pattern=CONVERSATION_ID_PATTERN)
    repository_id: str | None = Field(default=None, min_length=1, max_length=query_limits.MAX_REPOSITORY_ID_LENGTH)
    path: str | None = Field(default=None, min_length=1, max_length=4096)

    @field_validator("content")
    @classmethod
    def _content(cls, value: str) -> str:
        return _clean_content(value)

    @model_validator(mode="after")
    def _target_given(self) -> ChatRequest:
        if self.conversation_id is None and self.repository_id is None and self.path is None:
            raise ValueError("give a conversation_id, or the repository_id (or path) for a new conversation")
        return self
