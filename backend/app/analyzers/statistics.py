"""Aggregate statistics over analyzed files."""

from __future__ import annotations

import posixpath
from collections import Counter
from collections.abc import Iterable

from app.models.analysis import (
    DirectoryInfo,
    FileDependencies,
    FileInfo,
    FileSummary,
    ImportStatistics,
    LanguageStats,
    Relationship,
    SkippedEntry,
)
from app.models.enums import ImportResolution, RelationshipType, StructureStatus, TargetResolution
from app.models.symbols import ComplexityHotspot, ResolutionCounts, Symbol, SymbolHotspot, SymbolStatistics

ROOT_DIRECTORY = "."


def language_breakdown(files: Iterable[FileInfo]) -> dict[str, LanguageStats]:
    """Per-language totals for source files, ordered by file count, then lines."""
    totals: dict[str, list[int]] = {}
    for file in files:
        if file.is_source:
            entry = totals.setdefault(file.language, [0, 0, 0])
            entry[0] += 1
            entry[1] += file.lines
            entry[2] += file.size_bytes
    ordered = sorted(totals.items(), key=lambda item: (-item[1][0], -item[1][1], item[0]))
    return {name: LanguageStats(files=f, lines=lines, size_bytes=size) for name, (f, lines, size) in ordered}


def directory_breakdown(files: Iterable[FileInfo]) -> list[DirectoryInfo]:
    """Statistics for every directory that contains analyzed files, ordered by path."""
    direct: dict[str, list[int]] = {}
    recursive: Counter[str] = Counter()
    for file in files:
        directory = posixpath.dirname(file.path) or ROOT_DIRECTORY
        entry = direct.setdefault(directory, [0, 0, 0, 0])
        entry[0] += 1
        entry[1] += int(file.is_source)
        entry[2] += file.lines
        entry[3] += file.size_bytes
        for ancestor in _self_and_ancestors(directory):
            recursive[ancestor] += 1

    directories: list[DirectoryInfo] = []
    for path in sorted(recursive, key=lambda p: (p != ROOT_DIRECTORY, p)):
        file_count, source_count, lines, size = direct.get(path, (0, 0, 0, 0))
        directories.append(
            DirectoryInfo(
                path=path,
                depth=0 if path == ROOT_DIRECTORY else path.count("/") + 1,
                file_count=file_count,
                source_file_count=source_count,
                line_count=lines,
                size_bytes=size,
                total_file_count=recursive[path],
            )
        )
    return directories


def _self_and_ancestors(directory: str) -> Iterable[str]:
    yield directory
    while directory != ROOT_DIRECTORY:
        directory = posixpath.dirname(directory) or ROOT_DIRECTORY
        yield directory


def largest_files(files: Iterable[FileInfo], limit: int) -> list[FileSummary]:
    ranked = sorted(files, key=lambda file: (-file.size_bytes, file.path))
    return [
        FileSummary(path=file.path, language=file.language, size_bytes=file.size_bytes, lines=file.lines)
        for file in ranked[:limit]
    ]


def import_statistics(dependencies: Iterable[FileDependencies]) -> ImportStatistics:
    counts: Counter[ImportResolution] = Counter()
    files_with_imports = 0
    for file_deps in dependencies:
        if file_deps.imports:
            files_with_imports += 1
        counts.update(record.resolution for record in file_deps.imports)
    return ImportStatistics(
        total=sum(counts.values()),
        internal=counts[ImportResolution.INTERNAL],
        external=counts[ImportResolution.EXTERNAL],
        unresolved=counts[ImportResolution.UNRESOLVED],
        files_with_imports=files_with_imports,
    )


def skipped_by_reason(skipped: Iterable[SkippedEntry]) -> dict[str, int]:
    counts = Counter(entry.reason.value for entry in skipped)
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def relationships_by_type(relationships: Iterable[Relationship]) -> dict[str, int]:
    counts = Counter(edge.type.value for edge in relationships)
    return {kind.value: counts[kind.value] for kind in RelationshipType if counts[kind.value]}


def symbol_statistics(
    symbols: list[Symbol],
    statuses: dict[str, StructureStatus],
    relationships: Iterable[Relationship],
    *,
    call_sites: int,
    limit: int,
) -> SymbolStatistics:
    """Symbol counts, per-file parse status (source files only), call resolution and hotspots."""
    by_id = {symbol.id: symbol for symbol in symbols}
    calls = [edge for edge in relationships if edge.type is RelationshipType.CALLS]
    resolutions = Counter(edge.resolution for edge in calls)

    callers: dict[str, set[str]] = {}
    for edge in calls:
        if edge.target is not None:
            callers.setdefault(edge.target, set()).add(edge.source)
    most_called = sorted(callers.items(), key=lambda item: (-len(item[1]), by_id[item[0]].qualified_name, item[0]))

    callables = [symbol for symbol in symbols if symbol.metrics and symbol.metrics.cyclomatic_complexity is not None]
    most_complex = sorted(
        callables,
        key=lambda symbol: (-symbol.metrics.cyclomatic_complexity, -symbol.metrics.line_count, symbol.id),  # type: ignore[union-attr,operator]
    )

    return SymbolStatistics(
        total=len(symbols),
        by_type=_ranked(Counter(symbol.symbol_type.value for symbol in symbols)),
        by_language=_ranked(Counter(symbol.language for symbol in symbols)),
        files_by_status=_ranked(Counter(status.value for status in statuses.values())),
        partial_files=sorted(path for path, status in statuses.items() if status is StructureStatus.PARTIAL),
        failed_files=sorted(path for path, status in statuses.items() if status is StructureStatus.FAILED),
        calls=ResolutionCounts(
            total=len(calls),
            internal=resolutions[TargetResolution.INTERNAL],
            external=resolutions[TargetResolution.EXTERNAL],
            unresolved=resolutions[TargetResolution.UNRESOLVED],
        ),
        call_sites=call_sites,
        most_called=[
            SymbolHotspot(
                id=symbol_id,
                qualified_name=by_id[symbol_id].qualified_name,
                file_path=by_id[symbol_id].file_path,
                count=len(sources),
            )
            for symbol_id, sources in most_called[:limit]
        ],
        most_complex=[
            ComplexityHotspot(
                id=symbol.id,
                qualified_name=symbol.qualified_name,
                file_path=symbol.file_path,
                cyclomatic_complexity=symbol.metrics.cyclomatic_complexity,  # type: ignore[union-attr,arg-type]
                line_count=symbol.metrics.line_count,  # type: ignore[union-attr]
            )
            for symbol in most_complex[:limit]
        ],
    )


def _ranked(counts: Counter[str]) -> dict[str, int]:
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))
