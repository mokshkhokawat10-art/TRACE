"""Source excerpt contract (Phase 7): a bounded line range of one analyzed file, for a source viewer."""

from __future__ import annotations

from pydantic import BaseModel, Field


class SourceLine(BaseModel):
    number: int = Field(..., description="1-based line number.")
    text: str = Field(..., description="The line, redacted, cut to 300 characters.")


class SourceExcerpt(BaseModel):
    repository_id: str
    file_path: str = Field(..., description="Repository-relative path of the file.")
    language: str | None = None
    start_line: int = Field(..., description="First line returned.")
    end_line: int = Field(..., description="Last line returned.")
    total_lines: int | None = Field(default=None, description="Lines in the file when it was analyzed.")
    lines: list[SourceLine]
    truncated: bool = Field(..., description="The requested range was longer than the per-request line limit.")
    changed_since_analysis: bool = Field(
        ..., description="The file's size differs from the analysis: lines may not match the graph's locations."
    )
    redactions: int = Field(..., description="Secrets replaced by [REDACTED] in the returned lines.")
