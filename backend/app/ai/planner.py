"""AI-assisted query planning: question -> structured TRACE query operations.

The planner asks the model which read-only operations would collect the evidence for a question
and returns them as raw JSON objects. It does not trust them: the engine validates every one
against the allowlist and the repository's graph (``operations.OperationValidator``) before
anything runs. The planner sees the question, a few repository-wide counts and, in a chat, the
bounded conversation context; never source code.
"""

from __future__ import annotations

import json
import secrets
from collections import Counter
from dataclasses import dataclass

from app.ai.parsing import PlanOutput, parse_plan
from app.ai.prompts import PLAN_SCHEMA, PLANNER_SYSTEM_PROMPT, neutralize, planner_message
from app.ai.providers.base import ChatMessage, GenerationRequest, GenerationResult, LLMProvider
from app.core.config import AISettings
from app.graph.knowledge_graph import KnowledgeGraph
from app.models.enums import EdgeType, NodeType

MAX_TOP_LEVEL_ENTRIES = 20


@dataclass(frozen=True)
class Plan:
    intent: str
    operations: list[object]
    generation: GenerationResult


class QueryPlanner:
    def __init__(self, provider: LLMProvider, settings: AISettings) -> None:
        self._provider = provider
        self._settings = settings

    def plan(self, question: str, graph: KnowledgeGraph, conversation: str | None = None) -> Plan:
        """``conversation``: redacted chat context (earlier turns, tracked entities), or None."""
        request = GenerationRequest(
            purpose="plan",
            system=PLANNER_SYSTEM_PROMPT,
            messages=[ChatMessage(role="user", content=planner_message(
                question, repository_summary(graph), self._settings.max_operations, conversation=conversation,
                boundary=secrets.token_hex(6)))],
            max_output_tokens=self._settings.max_output_tokens,
            temperature=self._settings.temperature,
            json_schema=PLAN_SCHEMA,
        )
        generation = self._provider.generate(request)
        output: PlanOutput = parse_plan(generation.text)
        return Plan(output.intent, list(output.operations), generation)


def repository_summary(graph: KnowledgeGraph) -> str:
    """A few counts that help choose filters: files, symbols, languages, top-level entries."""
    files = graph.nodes_of_type(NodeType.FILE)
    languages = Counter(file.language for file in files if file.language)
    symbols = sum(graph.count_of_type(node_type) for node_type in NodeType if node_type.is_symbol)
    top_level = sorted(
        (graph.require_node(edge.target_id).qualified_name + ("/" if graph.require_node(edge.target_id).node_type
                                                              is NodeType.DIRECTORY else ""))
        for edge in graph.outgoing(graph.repository_id, (EdgeType.CONTAINS,)) if edge.target_id
    )
    summary = {
        "files": len(files),
        "symbols": symbols,
        "languages": dict(languages.most_common(10)),
        "top_level": top_level[:MAX_TOP_LEVEL_ENTRIES],
    }
    return neutralize(json.dumps(summary, ensure_ascii=False).replace("<", "\\u003c"))
