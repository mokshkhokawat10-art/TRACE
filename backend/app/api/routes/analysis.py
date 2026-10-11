from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.dependencies import get_analysis_service
from app.api.errors import ERROR_RESPONSES
from app.models.analysis import AnalysisResult
from app.models.requests import AnalyzeRequest
from app.services.analysis_service import AnalysisService

router = APIRouter(tags=["analysis"])


@router.post(
    "/analyze",
    response_model=AnalysisResult,
    responses=ERROR_RESPONSES,
    summary="Analyze a local repository",
)
def analyze_repository(
    request: AnalyzeRequest,
    service: AnalysisService = Depends(get_analysis_service),
) -> AnalysisResult:
    """Scan a local directory and return its files, languages, imports, symbols and relationships.

    Analysis is **read-only**: TRACE reads and parses text files. It never
    executes or imports repository code, and never runs scripts or build tools.
    """
    # A plain ``def`` endpoint runs in FastAPI's threadpool, so this blocking
    # filesystem work does not stall the event loop.
    return service.analyze(request.path, exclude=request.exclude)
