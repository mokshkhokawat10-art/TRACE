from __future__ import annotations

from fastapi import APIRouter

from app import __version__
from app.models.common import HealthResponse

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse, summary="Service health check")
def health() -> HealthResponse:
    """Return ``{"status": "ok"}`` when the API is up."""
    return HealthResponse(version=__version__)
