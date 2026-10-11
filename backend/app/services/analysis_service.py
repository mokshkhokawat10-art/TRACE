"""Repository analysis use case.

Pipeline: validate path -> scan -> analyze files (read once: lines, imports, symbols)
-> resolve imports -> link symbols across files -> build the graph -> statistics.
Every stage only reads from the filesystem; nothing in the repository is executed.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path

from app import __version__
from app.analyzers import statistics
from app.analyzers.exclusions import ExclusionRules
from app.analyzers.file_analyzer import AnalyzedFile, FileAnalyzer
from app.analyzers.graph import DependencyGraph, containment_relationships
from app.analyzers.languages import LanguageRegistry, default_registry
from app.analyzers.linking import FileStructure, Linker
from app.analyzers.resolution import DependencyResolver, RepositoryIndex
from app.analyzers.scanner import RepositoryScanner, ScanResult
from app.analyzers.symbols import StructureAnalyzer
from app.core.config import Settings
from app.core.exceptions import InvalidPathError, PathAccessDeniedError, TraceError
from app.core.logging import get_logger, log_event
from app.core.security import validate_repository_path
from app.models.analysis import (
    AnalysisLimits,
    AnalysisMetadata,
    AnalysisResult,
    FileDependencies,
    FileInfo,
    ImportRecord,
    RepositoryStatistics,
    RepositorySummary,
    SkippedEntry,
)
from app.models.enums import ImportResolution

logger = get_logger("analysis")


class AnalysisService:
    def __init__(self, settings: Settings, registry: LanguageRegistry | None = None) -> None:
        self._settings = settings
        self._registry = registry or default_registry()
        self._base_rules = ExclusionRules().extended(
            dirs=settings.extra_ignored_dirs, patterns=settings.extra_ignored_patterns
        )
        self._structure = StructureAnalyzer()

    def analyze(self, raw_path: str, *, exclude: Sequence[str] = ()) -> AnalysisResult:
        analysis_id = uuid.uuid4().hex[:12]
        started_at = datetime.now(timezone.utc)
        clock = time.perf_counter()

        try:
            root = validate_repository_path(
                raw_path,
                allowed_roots=self._settings.allowed_roots,
                allow_unc_paths=self._settings.allow_unc_paths,
            )
        except TraceError as exc:
            log_event(logger, logging.WARNING, "analysis_rejected", analysis_id=analysis_id,
                      repository_path=raw_path, error_code=exc.code)
            raise

        log_event(logger, logging.INFO, "analysis_started", analysis_id=analysis_id,
                  repository_path=str(root), extra_exclusions=len(exclude))
        try:
            result = self._run(root, analysis_id, started_at, clock, exclude)
        except TraceError:
            raise
        except Exception as exc:
            log_event(logger, logging.ERROR, "analysis_failed", analysis_id=analysis_id,
                      repository_path=str(root), error_type=type(exc).__name__)
            raise

        log_event(
            logger, logging.INFO, "analysis_completed",
            analysis_id=analysis_id,
            repository_path=str(root),
            files=result.repository.total_files,
            source_files=result.repository.source_files,
            skipped=result.repository.skipped_count,
            symbols=result.statistics.symbols.total,
            relationships=result.statistics.relationship_count,
            truncated=result.metadata.truncated,
            duration_ms=result.metadata.duration_ms,
        )
        return result

    def _run(
        self, root: Path, analysis_id: str, started_at: datetime, clock: float, exclude: Sequence[str]
    ) -> AnalysisResult:
        scan = self._scan(root, exclude)
        log_event(logger, logging.INFO, "files_discovered", analysis_id=analysis_id,
                  candidates=len(scan.files), skipped=len(scan.skipped), truncated=scan.truncated)

        analyzer = FileAnalyzer(
            self._registry,
            max_file_size_bytes=self._settings.max_file_size_bytes,
            structure_analyzer=self._structure,
        )
        analyzed: list[AnalyzedFile] = []
        skipped: list[SkippedEntry] = list(scan.skipped)
        for discovered in scan.files:
            outcome = analyzer.analyze(discovered)
            if isinstance(outcome, AnalyzedFile):
                analyzed.append(outcome)
            else:
                skipped.append(outcome)
        analyzed.sort(key=lambda item: item.rel_path)
        skipped.sort(key=lambda item: item.path)

        skipped_counts = statistics.skipped_by_reason(skipped)
        if skipped:
            log_event(logger, logging.INFO, "files_skipped", analysis_id=analysis_id,
                      total=len(skipped), by_reason=skipped_counts)

        files = [_file_info(item) for item in analyzed]
        resolver = DependencyResolver(RepositoryIndex(item.rel_path for item in analyzed))
        dependencies = self._resolve_dependencies(analyzed, resolver)
        graph = DependencyGraph.from_dependencies(dependencies)
        directories = statistics.directory_breakdown(files)

        symbols = [symbol for item in analyzed for symbol in item.structure.symbols]
        imports_by_file = {entry.file: entry.imports for entry in dependencies}
        linked = Linker(
            (
                FileStructure(item.rel_path, item.language.name, item.structure, imports_by_file.get(item.rel_path, ()))
                for item in analyzed
            ),
            resolver,
        ).link()
        relationships = [*graph.relationships, *containment_relationships(symbols), *linked.relationships]
        statuses = {item.rel_path: item.structure.status for item in analyzed if item.language.is_source}

        source_files = [file for file in files if file.is_source]
        warnings = []
        if scan.truncated:
            warnings.append(
                f"File limit of {self._settings.max_files} reached; the analysis is partial. "
                "Raise TRACE_MAX_FILES or exclude more directories."
            )

        return AnalysisResult(
            repository=RepositorySummary(
                name=root.name,
                path=str(root),
                total_files=len(files),
                source_files=len(source_files),
                total_lines=sum(file.lines for file in files),
                source_lines=sum(file.lines for file in source_files),
                total_size_bytes=sum(file.size_bytes for file in files),
                directory_count=len(directories),
                skipped_count=len(skipped),
            ),
            languages=statistics.language_breakdown(files),
            files=files,
            dependencies=dependencies,
            relationships=relationships,
            directories=directories,
            statistics=RepositoryStatistics(
                largest_files=statistics.largest_files(files, self._settings.largest_files_limit),
                most_imported_files=graph.hotspots(self._settings.hotspots_limit),
                imports=statistics.import_statistics(dependencies),
                relationship_count=len(relationships),
                relationships_by_type=statistics.relationships_by_type(relationships),
                skipped_by_reason=skipped_counts,
                symbols=statistics.symbol_statistics(
                    symbols, statuses, relationships,
                    call_sites=linked.call_sites, limit=self._settings.hotspots_limit,
                ),
            ),
            skipped=skipped,
            metadata=AnalysisMetadata(
                analysis_id=analysis_id,
                trace_version=__version__,
                started_at=started_at,
                duration_ms=round((time.perf_counter() - clock) * 1000, 2),
                truncated=scan.truncated,
                limits=AnalysisLimits(
                    max_file_size_bytes=self._settings.max_file_size_bytes,
                    max_files=self._settings.max_files,
                ),
                warnings=warnings,
            ),
            symbols=symbols,
        )

    def _scan(self, root: Path, exclude: Sequence[str]) -> ScanResult:
        rules = self._base_rules.extended(patterns=exclude) if exclude else self._base_rules
        scanner = RepositoryScanner(
            rules,
            max_file_size_bytes=self._settings.max_file_size_bytes,
            max_files=self._settings.max_files,
        )
        try:
            return scanner.scan(root)
        except PermissionError:
            raise PathAccessDeniedError(f"Directory is not readable: {root}") from None
        except OSError as exc:
            raise InvalidPathError(f"Directory could not be read: {root} ({type(exc).__name__})") from None

    @staticmethod
    def _resolve_dependencies(analyzed: list[AnalyzedFile], resolver: DependencyResolver) -> list[FileDependencies]:
        dependencies: list[FileDependencies] = []
        for item in analyzed:
            if not item.imports:
                continue
            records: list[ImportRecord] = []
            for imported in item.imports:
                try:
                    resolution = resolver.resolve(item.language.name, item.rel_path, imported)
                    status, paths = resolution.status, list(resolution.paths)
                except Exception as exc:  # noqa: BLE001 - one bad import must not abort the analysis
                    log_event(logger, logging.WARNING, "import_resolution_failed",
                              file_path=item.rel_path, error_type=type(exc).__name__)
                    status, paths = ImportResolution.UNRESOLVED, []
                records.append(
                    ImportRecord(
                        module=imported.module,
                        kind=imported.kind,
                        line=imported.line,
                        names=list(imported.names),
                        is_relative=imported.is_relative,
                        resolution=status,
                        resolved_paths=paths,
                    )
                )
            dependencies.append(FileDependencies(file=item.rel_path, language=item.language.name, imports=records))
        return dependencies


def _file_info(item: AnalyzedFile) -> FileInfo:
    return FileInfo(
        path=item.rel_path,
        name=item.name,
        extension=item.extension,
        language=item.language.name,
        category=item.language.category,
        is_source=item.language.is_source,
        size_bytes=item.size_bytes,
        lines=item.lines,
        encoding=item.encoding,
        imports=list(dict.fromkeys(imported.module for imported in item.imports)),
    )
