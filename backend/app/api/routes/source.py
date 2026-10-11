"""Source excerpt endpoint (Phase 7).

``GET /api/source`` returns a bounded, redacted line range of one file of a built graph, for the
frontend's source viewer. Only files the analysis discovered can be read, credential files are
withheld, and nothing is executed or written. The work is in ``SourceService``.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_source_service
from app.api.errors import GRAPH_QUERY_ERROR_RESPONSES
from app.models.common import ErrorResponse
from app.models.source import SourceExcerpt
from app.query import limits
from app.services.source_service import MAX_SOURCE_LINES, SourceService

router = APIRouter(tags=["source"])

SOURCE_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    **GRAPH_QUERY_ERROR_RESPONSES,
    400: {"model": ErrorResponse, "description": "line_out_of_range: the file has no such line."},
    403: {"model": ErrorResponse, "description": "source_withheld: a file that usually holds credentials (.env, keys...)."},
    404: {"model": ErrorResponse, "description": "graph_not_found (build it first with POST /api/graph) or file_not_found "
          "(not a file of the analysis)."},
    422: {"model": ErrorResponse, "description": "A parameter failed validation, or source_unavailable (the file is gone, "
          "binary, too large, a link...; details give the reason)."},
}


@router.get("/source", response_model=SourceExcerpt, responses=SOURCE_ERROR_RESPONSES,
            summary="Lines of an analyzed source file")
def source(
    repository_id: Annotated[str, Query(min_length=1, max_length=limits.MAX_REPOSITORY_ID_LENGTH,
                                        description="The repository_id returned by POST /api/graph.")],
    file_path: Annotated[str, Query(min_length=1, max_length=4096,
                                    description="Repository-relative path of a file in the analysis.")],
    service: Annotated[SourceService, Depends(get_source_service)],
    start_line: Annotated[int, Query(ge=1, description="First line (1-based).")] = 1,
    end_line: Annotated[int | None, Query(ge=1, description=f"Last line. At most {MAX_SOURCE_LINES} lines are "
                                          "returned per request; default 200.")] = None,
) -> SourceExcerpt:
    """Read-only lines of a file TRACE analyzed, with secrets redacted as in AI excerpts.

    The file is looked up in the repository's graph, never opened from the given path, so only
    analyzed files inside the repository can be read. Files that usually hold credentials are refused.
    """
    return service.excerpt(repository_id, file_path, start_line, end_line)
