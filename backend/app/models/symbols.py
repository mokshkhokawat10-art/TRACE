"""Symbol-level contracts (Phase 2): symbols, their metadata, metrics and statistics.

Locations: lines are 1-based. Columns are 0-based character offsets;
``end_column`` is exclusive. A symbol's range starts at its declaration
keyword (for Python, the ``def``/``class`` line; decorators are listed separately).
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.models.enums import ParameterKind, SymbolModifier, SymbolType, Visibility


class SymbolMetrics(BaseModel):
    line_count: int = Field(..., description="Lines spanned by the symbol, including its body.")
    parameter_count: int | None = Field(
        default=None, description="Declared parameters, excluding an implicit self/cls receiver."
    )
    nesting_depth: int | None = Field(
        default=None, description="Deepest nesting of control-flow blocks in the body (0 = flat)."
    )
    cyclomatic_complexity: int | None = Field(
        default=None, description="1 + decision points (branches, loops, cases, handlers, boolean operators)."
    )


class Parameter(BaseModel):
    name: str = Field(..., description="Parameter name, or the pattern as written for destructured parameters.")
    kind: ParameterKind = ParameterKind.POSITIONAL
    annotation: str | None = Field(default=None, description="Declared type as written.")
    default: str | None = Field(default=None, description="Default value as written.")


class SymbolMetadata(BaseModel):
    visibility: Visibility | None = Field(default=None, description="None when not inferable.")
    modifiers: list[SymbolModifier] = Field(default_factory=list)
    bases: list[str] = Field(default_factory=list, description="Declared supertypes as written, in order.")
    signature: str | None = Field(default=None, description="Parameter list and return type as written.")
    parameters: list[Parameter] = Field(default_factory=list, description="Declared parameters, in order.")
    return_type: str | None = Field(default=None, description="Declared return type as written.")


class Symbol(BaseModel):
    id: str = Field(..., description="Deterministic id derived from file, type, qualified name and occurrence.")
    name: str
    qualified_name: str = Field(..., description="Dotted path within the file, e.g. 'AuthService.authenticate'.")
    symbol_type: SymbolType
    language: str
    file_path: str = Field(..., description="Repository-relative path of the defining file.")
    start_line: int
    end_line: int
    start_column: int
    end_column: int
    parent_id: str | None = Field(default=None, description="Enclosing symbol; None for top-level symbols.")
    decorators: list[str] = Field(default_factory=list, description="Decorators/annotations/attributes as written.")
    metadata: SymbolMetadata = Field(default_factory=SymbolMetadata)
    metrics: SymbolMetrics | None = Field(default=None, description="Present for functions and methods.")


class SymbolHotspot(BaseModel):
    id: str
    qualified_name: str
    file_path: str
    count: int


class ComplexityHotspot(BaseModel):
    id: str
    qualified_name: str
    file_path: str
    cyclomatic_complexity: int
    line_count: int


class ResolutionCounts(BaseModel):
    total: int = 0
    internal: int = 0
    external: int = 0
    unresolved: int = 0


class SymbolStatistics(BaseModel):
    total: int = 0
    by_type: dict[str, int] = Field(default_factory=dict)
    by_language: dict[str, int] = Field(default_factory=dict)
    files_by_status: dict[str, int] = Field(
        default_factory=dict, description="Source files per structure status (parsed/partial/failed/unsupported)."
    )
    partial_files: list[str] = Field(default_factory=list, description="Files with syntax errors; symbols may be missing.")
    failed_files: list[str] = Field(default_factory=list, description="Files whose parser failed; no symbols.")
    calls: ResolutionCounts = Field(
        default_factory=ResolutionCounts, description="Distinct ``calls`` relationships by resolution."
    )
    call_sites: int = Field(default=0, description="Call expressions found by static analysis (Python).")
    most_called: list[SymbolHotspot] = Field(default_factory=list, description="By number of distinct callers.")
    most_complex: list[ComplexityHotspot] = Field(default_factory=list)
