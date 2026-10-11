"""Repository discovery: walk a directory tree and decide which files to analyze.

The walk is iterative (no recursion limit) and never follows symlinks or
junctions, so it cannot leave the repository or loop. Excluded directories are
not entered at all. Files are only stat-ed here; contents are read later by
the file analyzer.
"""

from __future__ import annotations

import logging
import os
import stat
from dataclasses import dataclass, field
from pathlib import Path

from app.analyzers.exclusions import ExclusionRules
from app.analyzers.languages import file_extension
from app.core.logging import get_logger, log_event
from app.models.analysis import SkippedEntry
from app.models.enums import SkipReason
from app.utils.fs import is_link

logger = get_logger("scanner")


@dataclass(frozen=True)
class DiscoveredFile:
    rel_path: str  # repository-relative, POSIX separators
    abs_path: Path
    size_bytes: int

    @property
    def name(self) -> str:
        return self.abs_path.name


@dataclass
class ScanResult:
    root: Path
    files: list[DiscoveredFile] = field(default_factory=list)
    skipped: list[SkippedEntry] = field(default_factory=list)
    truncated: bool = False


class RepositoryScanner:
    def __init__(self, rules: ExclusionRules, *, max_file_size_bytes: int, max_files: int) -> None:
        self._rules = rules
        self._max_file_size = max_file_size_bytes
        self._max_files = max_files

    def scan(self, root: Path) -> ScanResult:
        result = ScanResult(root=root)
        examined = 0
        stack: list[tuple[Path, str]] = [(root, "")]

        while stack:
            directory, rel_dir = stack.pop()
            entries = self._list_directory(directory, rel_dir, result)
            subdirectories: list[tuple[Path, str]] = []

            for entry in entries:
                rel_path = f"{rel_dir}/{entry.name}" if rel_dir else entry.name
                try:
                    entry_stat = entry.stat(follow_symlinks=False)
                except OSError as exc:
                    self._skip(result, rel_path, _os_error_reason(exc), detail=type(exc).__name__)
                    continue
                is_directory = stat.S_ISDIR(entry_stat.st_mode)

                if is_link(entry, entry_stat):
                    self._skip(result, rel_path, SkipReason.SYMLINK, is_directory=is_directory)
                elif is_directory:
                    if self._rules.is_ignored_dir(entry.name, rel_path):
                        self._skip(result, rel_path, SkipReason.IGNORED_DIRECTORY, is_directory=True)
                    else:
                        subdirectories.append((Path(entry.path), rel_path))
                elif not stat.S_ISREG(entry_stat.st_mode):
                    self._skip(result, rel_path, SkipReason.SPECIAL_FILE)
                else:
                    if examined >= self._max_files:
                        result.truncated = True
                        return result
                    examined += 1
                    self._consider_file(result, entry, rel_path, entry_stat.st_size)

            # Reverse so the depth-first walk visits directories in alphabetical order.
            stack.extend(reversed(subdirectories))

        return result

    def _consider_file(self, result: ScanResult, entry: os.DirEntry[str], rel_path: str, size: int) -> None:
        if self._rules.is_ignored_file(entry.name, rel_path):
            self._skip(result, rel_path, SkipReason.IGNORED_FILE)
        elif category := self._rules.binary_category(file_extension(entry.name)):
            self._skip(result, rel_path, SkipReason.BINARY, detail=category)
        elif size > self._max_file_size:
            self._skip(result, rel_path, SkipReason.TOO_LARGE, detail=f"{size} bytes")
        else:
            result.files.append(DiscoveredFile(rel_path, Path(entry.path), size))

    def _list_directory(self, directory: Path, rel_dir: str, result: ScanResult) -> list[os.DirEntry[str]]:
        try:
            with os.scandir(directory) as iterator:
                return sorted(iterator, key=lambda entry: entry.name)
        except OSError as exc:
            if not rel_dir:
                raise  # the root itself is unreadable; path validation should have caught this
            self._skip(result, rel_dir, _os_error_reason(exc), is_directory=True, detail=type(exc).__name__)
            return []

    @staticmethod
    def _skip(
        result: ScanResult,
        rel_path: str,
        reason: SkipReason,
        *,
        is_directory: bool = False,
        detail: str | None = None,
    ) -> None:
        result.skipped.append(SkippedEntry(path=rel_path, reason=reason, is_directory=is_directory, detail=detail))
        log_event(logger, logging.DEBUG, "entry_skipped", entry_path=rel_path, reason=reason.value, detail=detail)


def _os_error_reason(exc: OSError) -> SkipReason:
    return SkipReason.PERMISSION_DENIED if isinstance(exc, PermissionError) else SkipReason.READ_ERROR
