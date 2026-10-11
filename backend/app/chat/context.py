"""Bounded conversation context for the reasoning engine.

The model never receives the whole conversation. For each question TRACE renders at most
``TRACE_CHAT_MAX_CONTEXT_CHARACTERS`` of context, filled in priority order:

1. the current question itself (sent separately, always complete);
2. how references in it were resolved ("it" -> `AuthService.authenticate`, with location and node id);
3. the most recent messages (at most ``TRACE_CHAT_MAX_MESSAGES``, newest first until the budget is used);
4. the entities tracked in earlier answers (subjects first, at most ``TRACE_CHAT_MAX_EVIDENCE_ITEMS``);
5. older turns, only when a reference in the question resolved to something they discussed.

Earlier answers are shortened: their evidence-id citations (which only meant something in their own
turn) and code blocks are removed, and answers from an earlier analysis of the repository are marked
as such. Questions that could not be answered are marked too. SYSTEM notices are not sent. The engine redacts the result and
puts it in a delimited, untrusted ``<conversation>`` block.
"""

from __future__ import annotations

import re

from app.chat.entities import describe
from app.chat.history import ConversationState
from app.chat.models import ChatMessage, MessageKind, MessageRole, ReferencedEntity, ResolvedReference
from app.core.config import ChatSettings

MAX_USER_CHARS = 500  # per earlier user message
MAX_ANSWER_CHARS = 700  # per earlier answer
MAX_REFERENCES_CHARS = 1_500

_CITATION = re.compile(r"\s*\[(?:E\d+(?:\s*,\s*E\d+)*|unverified citation)\]")
_CODE_BLOCK = re.compile(r"(?:^|\n)[ \t]{0,3}(`{3,}|~{3,})[^\n]*\n.*?(?:\n[ \t]{0,3}\1[ \t]*(?=\n|$)|$)", re.DOTALL)
_SPACES = re.compile(r"\s+")


class ConversationContextBuilder:
    def __init__(self, settings: ChatSettings) -> None:
        self._settings = settings

    def render(self, state: ConversationState, references: list[ResolvedReference]) -> str | None:
        """The conversation context for the next question, or None when there is nothing before it."""
        history = [message for message in state.messages if message.role is not MessageRole.SYSTEM]
        if not history and not references:
            return None
        budget = self._settings.max_context_characters

        resolved = _cut("\n".join(_reference_line(reference) for reference in references), MAX_REFERENCES_CHARS)
        budget -= len(resolved)

        recent: list[str] = []
        window = history[-self._settings.max_messages:] if self._settings.max_messages else []
        for message in reversed(window):
            line = _message_line(message, state.analysis_id)
            if len(line) + 1 > budget:
                break
            recent.insert(0, line)
            budget -= len(line) + 1

        entities: list[str] = []
        for entity in _tracked(state, self._settings.max_evidence_items):
            line = _entity_line(entity)
            if len(line) + 1 > budget:
                break
            entities.append(line)
            budget -= len(line) + 1

        earlier: list[str] = []
        shown = {message.message_id for message in window}
        for reference in references:
            message = next((item for item in history if item.message_id == reference.from_message_id), None)
            if message is not None and message.message_id not in shown:
                line = _message_line(message, state.analysis_id)
                if len(line) + 1 <= budget:
                    earlier.append(line)
                    budget -= len(line) + 1
                    shown.add(message.message_id)

        sections = []
        if resolved:
            sections.append("Resolved references in the current question:\n" + resolved)
        if entities:
            sections.append("Entities TRACE tracked in earlier answers (most recent first):\n" + "\n".join(entities))
        if earlier:
            sections.append("Earlier context the references come from:\n" + "\n".join(earlier))
        if recent:
            sections.append("Recent messages (oldest first):\n" + "\n".join(recent))
        return "\n\n".join(sections) if sections else None


def _tracked(state: ConversationState, limit: int) -> list[ReferencedEntity]:
    """Subjects of recent turns, then the latest turn's other entities: at most ``limit``, no repeats."""
    ordered: list[ReferencedEntity] = []
    seen: set[str] = set()
    for turn in reversed(state.turns):
        if turn.subject is not None and turn.subject.node_id not in seen:
            ordered.append(turn.subject)
            seen.add(turn.subject.node_id)
    if state.turns:
        for entity in state.turns[-1].entities:
            if entity.node_id not in seen:
                ordered.append(entity)
                seen.add(entity.node_id)
    return ordered[:limit]


def _reference_line(reference: ResolvedReference) -> str:
    targets = "; ".join(f"{describe(entity)} [node {entity.node_id}]" for entity in reference.entities)
    return f'- "{reference.phrase}" -> {targets}'


def _entity_line(entity: ReferencedEntity) -> str:
    role = entity.role if entity.role != "result" else (entity.group or "result")
    via = f", {entity.relationship}" if entity.relationship else ""
    return f"- {role}{via}: {describe(entity)} [node {entity.node_id}]"


def _message_line(message: ChatMessage, analysis_id: str | None) -> str:
    if message.role is MessageRole.USER:
        unanswered = f" (not answered: {message.error_code})" if message.error_code else ""
        return f"USER{unanswered}: " + _cut(_SPACES.sub(" ", message.content), MAX_USER_CHARS)
    text = _CODE_BLOCK.sub(" [code snippet] ", message.content)
    text = _SPACES.sub(" ", _CITATION.sub("", text)).strip()
    if message.kind is MessageKind.CLARIFICATION:
        return "TRACE (asked back): " + _cut(text, MAX_ANSWER_CHARS)
    confidence = f", confidence {message.confidence.value}" if message.confidence else ""
    earlier = ", from an earlier analysis" if message.analysis_id and analysis_id and message.analysis_id != analysis_id else ""
    return f"TRACE (answer{confidence}{earlier}): " + _cut(text, MAX_ANSWER_CHARS)


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1] + "…"
