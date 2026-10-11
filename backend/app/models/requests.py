"""Request bodies accepted by the API."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_EXCLUDE_PATTERNS = 100
MAX_PATTERN_LENGTH = 256


class AnalyzeRequest(BaseModel):
    """Ask TRACE to analyze a local repository."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {"path": "C:/Projects/example"},
                {"path": "/home/me/projects/example", "exclude": ["docs/generated", "*.snap"]},
            ]
        },
    )

    path: str = Field(
        ...,
        min_length=1,
        max_length=4096,
        description="Absolute path of a local directory to analyze. It is read, never executed.",
    )
    exclude: list[str] = Field(
        default_factory=list,
        max_length=MAX_EXCLUDE_PATTERNS,
        description="Extra glob patterns to skip, on top of the built-in exclusions. A pattern "
        "without '/' matches file and directory names (e.g. '*.snap'); a pattern with '/' "
        "matches repository-relative paths (e.g. 'docs/generated').",
    )

    @field_validator("exclude")
    @classmethod
    def _validate_patterns(cls, patterns: list[str]) -> list[str]:
        cleaned: list[str] = []
        for pattern in patterns:
            value = pattern.strip()
            if not value:
                raise ValueError("exclude patterns must not be empty")
            if len(value) > MAX_PATTERN_LENGTH:
                raise ValueError(f"exclude patterns must be at most {MAX_PATTERN_LENGTH} characters")
            if any(ord(ch) < 32 for ch in value):
                raise ValueError("exclude patterns must not contain control characters")
            cleaned.append(value)
        return cleaned


class GraphRequest(AnalyzeRequest):
    """Build the knowledge graph of a local repository."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{"path": "C:/Projects/example"}, {"path": "C:/Projects/example", "include_graph": False}]},
    )

    include_graph: bool = Field(
        default=True,
        description="Return every node and edge. Set to false for large repositories: the graph is "
        "still built and can be queried with the GET /api/graph/... endpoints.",
    )
