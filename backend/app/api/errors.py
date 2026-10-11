"""Translate exceptions into consistent JSON error responses.

Every error has the shape ``{"error": {"code": ..., "message": ..., "details": ...}}``.
Unexpected exceptions return a generic message. Internals are logged, not exposed.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.exceptions import TraceError
from app.core.logging import get_logger, log_event
from app.models.common import ErrorDetail, ErrorResponse

logger = get_logger("api")


def error_response(status_code: int, code: str, message: str, details: list[dict[str, Any]] | None = None) -> JSONResponse:
    body = ErrorResponse(error=ErrorDetail(code=code, message=message, details=details))
    return JSONResponse(status_code=status_code, content=body.model_dump(exclude_none=True))


async def _trace_error_handler(request: Request, exc: TraceError) -> JSONResponse:
    details = jsonable_encoder(exc.details) if exc.details else None
    return error_response(exc.status_code, exc.code, exc.message, details)


async def _validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    details = [
        {"location": list(error.get("loc", ())), "message": error.get("msg", ""), "type": error.get("type", "")}
        for error in exc.errors()
    ]
    return error_response(422, "validation_error", "The request is invalid.", jsonable_encoder(details))


async def _http_error_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
    response = error_response(exc.status_code, code, str(exc.detail))
    if exc.headers:
        response.headers.update(exc.headers)
    return response


async def _unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    # Starlette re-raises after this handler, so the server logs the full traceback.
    log_event(
        logger, logging.ERROR, "unhandled_error",
        method=request.method, url_path=request.url.path, error_type=type(exc).__name__,
    )
    return error_response(500, "internal_error", "An unexpected error occurred while processing the request.")


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(TraceError, _trace_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, _validation_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(StarletteHTTPException, _http_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(Exception, _unhandled_error_handler)


# OpenAPI documentation for the error responses each route can return.
ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorResponse, "description": "Invalid path (relative, contains '..', UNC, not a directory, ...)."},
    403: {"model": ErrorResponse, "description": "Permission denied, or path outside TRACE_ALLOWED_ROOTS."},
    404: {"model": ErrorResponse, "description": "The path does not exist."},
    422: {"model": ErrorResponse, "description": "The request body failed validation."},
    500: {"model": ErrorResponse, "description": "Unexpected server error."},
}

GRAPH_QUERY_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorResponse, "description": "Invalid query (e.g. no search filter given)."},
    404: {"model": ErrorResponse, "description": "No graph for this repository_id (graph_not_found), or no such node (node_not_found)."},
    422: {"model": ErrorResponse, "description": "A parameter failed validation (e.g. a limit out of range)."},
    500: {"model": ErrorResponse, "description": "Unexpected server error."},
}

QUERY_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorResponse, "description": "Invalid query: missing_target, invalid_filter, invalid_target, "
          "ambiguous_target (details lists the candidates), invalid_query, or an invalid path."},
    403: {"model": ErrorResponse, "description": "The path is outside TRACE_ALLOWED_ROOTS or not readable."},
    404: {"model": ErrorResponse, "description": "graph_not_found (build it first with POST /api/graph), node_not_found, "
          "target_not_found (details lists close matches), or path_not_found."},
    422: {"model": ErrorResponse, "description": "The request failed validation: unknown query type, limit out of range, "
          "malformed body."},
    500: {"model": ErrorResponse, "description": "Unexpected server error."},
}

AI_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorResponse, "description": "Invalid path, or path and repository_id name different repositories."},
    403: {"model": ErrorResponse, "description": "The path is outside TRACE_ALLOWED_ROOTS or not readable."},
    404: {"model": ErrorResponse, "description": "graph_not_found (repository_id without a built graph) or path_not_found."},
    413: {"model": ErrorResponse, "description": "ai_context_too_large: the request exceeded the context limits."},
    422: {"model": ErrorResponse, "description": "validation_error (malformed body, blank question...) or ai_refused."},
    429: {"model": ErrorResponse, "description": "ai_rate_limited (details may give retry_after_seconds)."},
    502: {"model": ErrorResponse, "description": "ai_authentication_failed, ai_provider_error, ai_malformed_response "
          "or ai_invalid_plan (every planned operation was rejected; details lists why)."},
    503: {"model": ErrorResponse, "description": "ai_not_configured, ai_credentials_missing or ai_provider_unavailable."},
    504: {"model": ErrorResponse, "description": "ai_timeout: the provider did not answer within TRACE_AI_REQUEST_TIMEOUT."},
    500: {"model": ErrorResponse, "description": "Unexpected server error."},
}

CHAT_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    **AI_ERROR_RESPONSES,
    400: {"model": ErrorResponse, "description": "Invalid path, conversation_repository_mismatch, or path and "
          "repository_id naming different repositories."},
    404: {"model": ErrorResponse, "description": "conversation_not_found, graph_not_found (unknown repository, or its "
          "graph is no longer in memory) or path_not_found."},
    409: {"model": ErrorResponse, "description": "conversation_busy: the conversation is answering another message."},
    422: {"model": ErrorResponse, "description": "validation_error (blank content, unknown fields such as role, bad "
          "conversation id), message_too_long, or ai_refused."},
}
