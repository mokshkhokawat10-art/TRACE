"""Phase 5 AI reasoning layer: answers developer questions from TRACE's deterministic analysis.

    Repository Analyzer -> Code Intelligence -> Knowledge Graph -> Query Engine -> AI reasoning

TRACE's analysis is the source of repository facts; a language model is only the reasoning layer
on top. The model can ask for read-only TRACE queries (validated against an allowlist before they
run) and must answer from the evidence they return; TRACE verifies the answer's citations, names
and claims before returning it. Nothing here executes, imports or modifies repository code.

Modules: ``engine`` (the bounded reasoning loop), ``planner`` and ``operations`` (query planning and
the allowlist), ``executor`` (runs operations through the Phase 4 query service), ``evidence``
(provenance), ``context`` and ``source`` (bounded model context and read-only excerpts),
``redaction`` (secrets), ``prompts`` (versioned prompts), ``parsing`` (model output), ``safety``
(hallucination control) and ``providers`` (LLM vendors behind one interface).
"""

from __future__ import annotations

from app.ai.engine import AIReasoningEngine
from app.ai.models import AIHealthResponse, AnswerConfidence, AskRequest, AskResponse, ClaimStatus, Evidence
from app.ai.providers import LLMProvider, MockLLMProvider, create_provider

__all__ = [
    "AIHealthResponse", "AIReasoningEngine", "AnswerConfidence", "AskRequest", "AskResponse", "ClaimStatus",
    "Evidence", "LLMProvider", "MockLLMProvider", "create_provider",
]
