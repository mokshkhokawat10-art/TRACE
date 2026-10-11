"""AI reasoning endpoints (Phase 5).

``POST /api/ai/ask`` answers a question about one repository from TRACE's evidence, with structured
citations, claims and a fixed confidence scale. ``GET /api/ai/health`` says whether a provider is
configured, without credentials. Routes only translate HTTP; the work is in ``AIService``. Neither
endpoint executes, writes or deletes anything, and neither returns an API key.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.ai.models import AIHealthResponse, AskRequest, AskResponse
from app.api.dependencies import get_ai_service
from app.api.errors import AI_ERROR_RESPONSES
from app.services.ai_service import AIService

router = APIRouter(prefix="/ai", tags=["ai"])

Service = Annotated[AIService, Depends(get_ai_service)]


@router.post("/ask", response_model=AskResponse, responses=AI_ERROR_RESPONSES,
             summary="Ask a question about a repository")
def ask(request: AskRequest, service: Service) -> AskResponse:
    """Answer a developer question using TRACE's analysis as the source of truth.

    The model plans read-only TRACE queries (validated against an allowlist), TRACE runs them, and the
    model answers from the resulting evidence. TRACE then checks the answer: every citation must be
    evidence it produced, files, line ranges and names must exist, and claims are labelled CONFIRMED,
    INFERRED or UNKNOWN. ``confidence`` is HIGH, MEDIUM, LOW or INSUFFICIENT_EVIDENCE.

    Give the repository by ``path`` (its graph is built read-only if needed) or ``repository_id``.
    Without a configured provider the answer is ``503 ai_not_configured``.
    """
    return service.ask(request)


@router.get("/health", response_model=AIHealthResponse, response_model_exclude_none=True,
            summary="AI provider status")
def ai_health(service: Service, live: Annotated[bool, Query(
    description="Also contact the provider (a model metadata lookup; no tokens are generated).")] = False,
) -> AIHealthResponse:
    """Whether AI answers are available: the provider and model, never credentials."""
    return service.health(live=live)
