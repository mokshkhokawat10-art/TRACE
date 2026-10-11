"""Small response models shared across endpoints."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: str = "TRACE"
    version: str


class ErrorDetail(BaseModel):
    code: str = Field(..., description="Stable machine-readable error code, e.g. 'path_not_found'.")
    message: str = Field(..., description="Human-readable explanation.")
    details: list[dict[str, Any]] | None = Field(
        default=None, description="Optional structured details (e.g. validation errors)."
    )


class ErrorResponse(BaseModel):
    error: ErrorDetail
