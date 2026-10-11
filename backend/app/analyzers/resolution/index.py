"""In-memory index of the repository's files, used by import resolvers."""

from __future__ import annotations

import posixpath
from collections import defaultdict
from collections.abc import Iterable


def parent_dir(path: str) -> str:
    """POSIX dirname where the repository root is ``''``."""
    return posixpath.dirname(path)


def join(base: str, *parts: str) -> str:
    """Join repository-relative POSIX path parts, where ``''`` is the repository root."""
    return "/".join(part for part in (base, *parts) if part)


def join_relative(base_dir: str, spec: str) -> str | None:
    """Resolve ``spec`` against ``base_dir``. Returns ``None`` if the result leaves the repository."""
    spec = spec.replace("\\", "/")
    combined = posixpath.normpath(posixpath.join(base_dir, spec)) if spec else base_dir
    if combined == ".":
        return ""
    if combined == ".." or combined.startswith(("../", "/")):
        return None
    return combined


def is_within(directory: str, ancestor: str) -> bool:
    return ancestor == "" or directory == ancestor or directory.startswith(ancestor + "/")


class RepositoryIndex:
    """Fast lookups over the analyzed files (repository-relative POSIX paths)."""

    def __init__(self, paths: Iterable[str]) -> None:
        self.files: frozenset[str] = frozenset(paths)
        directories: set[str] = {""}
        by_name: dict[str, list[str]] = defaultdict(list)
        for path in self.files:
            by_name[posixpath.basename(path)].append(path)
            directory = parent_dir(path)
            while directory not in directories:
                directories.add(directory)
                directory = parent_dir(directory)
        self.directories: frozenset[str] = frozenset(directories)
        self._by_name = {name: sorted(paths) for name, paths in by_name.items()}

    def has_file(self, path: str | None) -> bool:
        return path is not None and path in self.files

    def has_dir(self, path: str | None) -> bool:
        return path is not None and path in self.directories

    def files_named(self, name: str) -> list[str]:
        return self._by_name.get(name, [])

    def find_by_suffix(self, suffix: str) -> list[str]:
        """Files whose path equals ``suffix`` or ends with ``/`` + ``suffix``."""
        suffix = suffix.strip("/")
        if not suffix or ".." in suffix.split("/"):
            return []
        return [
            path
            for path in self.files_named(posixpath.basename(suffix))
            if path == suffix or path.endswith("/" + suffix)
        ]

    def first_existing(self, candidates: Iterable[str | None]) -> str | None:
        for candidate in candidates:
            if candidate and candidate in self.files:
                return candidate
        return None
