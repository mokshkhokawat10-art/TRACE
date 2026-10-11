"""The repository analysis contract.

Later TRACE phases (search, knowledge graph, AI reasoning) consume this
structure. Keep it backwards compatible: add fields rather than change existing
ones, and bump ``SCHEMA_VERSION`` when the meaning of a field changes.

All paths in this schema are repository-relative and use forward slashes,
except ``RepositorySummary.path``, which is the absolute resolved path.

Schema history:
* 1.0 (Phase 1): files, languages, imports and file-to-file ``imports`` relationships.
* 2.0 (Phase 2): adds ``symbols``. ``relationships`` becomes the code graph: the
  unchanged ``imports`` edges plus symbol edges (``contains``, ``parent_of``,
  ``calls``, ``inherits``, ``implements``, ``references``). Endpoints are
  identified by ``source_kind``/``target_kind``; a target that cannot be
  resolved is ``null`` with ``resolved: false``.
* 2.0, Phase 3 addition: ``uses`` edges (Python names used without being called). Additive: no
  existing field changed meaning.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, computed_field

from app.models.enums import (
    Confidence,
    ImportKind,
    ImportResolution,
    LanguageCategory,
    NodeKind,
    RelationshipType,
    SkipReason,
    TargetResolution,
)
from app.models.symbols import Symbol, SymbolStatistics

SCHEMA_VERSION = "2.0"


class RepositorySummary(BaseModel):
    name: str = Field(..., description="Directory name of the repository.")
    path: str = Field(..., description="Absolute, resolved path that was analyzed.")
    total_files: int = Field(..., description="Text files analyzed (binary and excluded files are not counted).")
    source_files: int = Field(..., description="Analyzed files classified as source code.")
    total_lines: int = Field(..., description="Lines across all analyzed text files.")
    source_lines: int = Field(..., description="Lines across source files only.")
    total_size_bytes: int = Field(..., description="Combined size of all analyzed files.")
    directory_count: int = Field(..., description="Directories that contain analyzed files.")
    skipped_count: int = Field(..., description="Entries that were excluded or could not be analyzed.")


class LanguageStats(BaseModel):
    files: int
    lines: int
    size_bytes: int


class FileInfo(BaseModel):
    path: str = Field(..., examples=["backend/app/main.py"])
    name: str = Field(..., examples=["main.py"])
    extension: str = Field(..., description="Lower-cased extension including the dot; empty if none.")
    language: str = Field(..., description="Detected language, or 'Unknown'.", examples=["Python"])
    category: LanguageCategory
    is_source: bool = Field(..., description="Whether the file appears to be source code.")
    size_bytes: int
    lines: int
    encoding: str = Field(..., description="Text encoding used to decode the file.")
    imports: list[str] = Field(
        default_factory=list, description="Unique import specifiers, in order of appearance."
    )


class ImportRecord(BaseModel):
    module: str = Field(..., description="The import target as written, e.g. 'app.services.auth' or './utils'.")
    kind: ImportKind
    line: int = Field(..., ge=1, description="1-based line of the import statement.")
    names: list[str] = Field(default_factory=list, description="Imported names, when cheaply known.")
    is_relative: bool = Field(..., description="Whether the target is written relative to the importing file.")
    resolution: ImportResolution
    resolved_paths: list[str] = Field(
        default_factory=list, description="Repository files this import resolves to (internal imports only)."
    )


class FileDependencies(BaseModel):
    file: str
    language: str
    imports: list[ImportRecord]


class Relationship(BaseModel):
    """A directed edge in the code graph.

    Endpoints are file paths (``*_kind == "file"``) or symbol ids (``*_kind == "symbol"``).
    ``imports`` edges keep their Phase 1 meaning: ``source`` file imports ``target`` file.
    When the target of a call, base class or reference cannot be resolved to the
    repository, ``target`` is null and ``target_name`` says what the source names.
    """

    source: str
    target: str | None = Field(..., description="Target file path or symbol id; null when not internal.")
    type: RelationshipType = RelationshipType.IMPORTS
    specifiers: list[str] = Field(default_factory=list, description="Import specifiers that produced an imports edge.")
    source_kind: NodeKind = NodeKind.FILE
    target_kind: NodeKind | None = Field(default=NodeKind.FILE, description="Null when target is null.")
    resolution: TargetResolution = TargetResolution.INTERNAL
    target_name: str | None = Field(
        default=None, description="The target as written in source, e.g. 'self.repo.save' or 'BaseService'."
    )
    confidence: Confidence | None = Field(
        default=None, description="For resolved calls/inherits/implements/references edges."
    )
    lines: list[int] = Field(
        default_factory=list, description="Source lines where the relationship is expressed (calls, bases, references)."
    )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def resolved(self) -> bool:
        """Whether ``target`` identifies a file or symbol in the repository."""
        return self.resolution is TargetResolution.INTERNAL


class DirectoryInfo(BaseModel):
    path: str = Field(..., description="Repository-relative directory path; '.' is the repository root.")
    depth: int = Field(..., description="Nesting depth; the root is 0.")
    file_count: int = Field(..., description="Analyzed files directly inside this directory.")
    source_file_count: int
    line_count: int
    size_bytes: int
    total_file_count: int = Field(..., description="Analyzed files in this directory and all subdirectories.")


class FileSummary(BaseModel):
    path: str
    language: str
    size_bytes: int
    lines: int


class DependencyHotspot(BaseModel):
    path: str
    imported_by: int = Field(..., description="Number of repository files that import this file.")
    imports: int = Field(..., description="Number of repository files this file imports.")


class ImportStatistics(BaseModel):
    total: int
    internal: int
    external: int
    unresolved: int
    files_with_imports: int


class RepositoryStatistics(BaseModel):
    largest_files: list[FileSummary]
    most_imported_files: list[DependencyHotspot]
    imports: ImportStatistics
    relationship_count: int = Field(..., description="Total edges in ``relationships``, of all types.")
    relationships_by_type: dict[str, int] = Field(default_factory=dict)
    skipped_by_reason: dict[str, int]
    symbols: SymbolStatistics = Field(default_factory=SymbolStatistics)


class SkippedEntry(BaseModel):
    path: str
    reason: SkipReason
    is_directory: bool = False
    detail: str | None = Field(default=None, description="Extra context, e.g. the binary type ('image').")


class AnalysisLimits(BaseModel):
    max_file_size_bytes: int
    max_files: int


class AnalysisMetadata(BaseModel):
    analysis_id: str
    trace_version: str
    schema_version: str = SCHEMA_VERSION
    started_at: datetime
    duration_ms: float
    truncated: bool = Field(..., description="True when the file limit was reached and the analysis is partial.")
    limits: AnalysisLimits
    warnings: list[str] = Field(default_factory=list)


class AnalysisResult(BaseModel):
    """Complete structural analysis of one repository."""

    repository: RepositorySummary
    languages: dict[str, LanguageStats] = Field(
        ..., description="Source-file statistics per language, ordered by file count."
    )
    files: list[FileInfo]
    dependencies: list[FileDependencies] = Field(..., description="Per-file import details (files with imports only).")
    relationships: list[Relationship] = Field(
        ..., description="Code graph edges: file imports plus symbol containment, calls, inheritance and references."
    )
    directories: list[DirectoryInfo]
    statistics: RepositoryStatistics
    skipped: list[SkippedEntry]
    metadata: AnalysisMetadata
    symbols: list[Symbol] = Field(
        default_factory=list, description="Classes, functions, methods, variables and other symbols, by file and position."
    )
