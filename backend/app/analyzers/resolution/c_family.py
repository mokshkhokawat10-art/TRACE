"""C / C++ ``#include`` resolution.

Search order:
* quoted includes: the including file's directory first;
* then the repository root and conventional include directories
  (``include``, ``inc``, ``src``, ``lib``);
* finally a *unique* path-suffix match anywhere in the repository. If several
  files match, the include stays unresolved rather than being guessed.

Unfound ``<system>`` headers are ``external``; unfound ``"local"`` headers are ``unresolved``.
"""

from __future__ import annotations

import posixpath

from app.analyzers.imports.base import ExtractedImport
from app.analyzers.resolution.base import EXTERNAL, UNRESOLVED, Resolution
from app.analyzers.resolution.index import RepositoryIndex, join_relative, parent_dir

_INCLUDE_DIR_NAMES = frozenset({"include", "inc", "src", "lib"})


class CIncludeResolver:
    def __init__(self, index: RepositoryIndex) -> None:
        self._index = index
        self._include_dirs = sorted(
            directory for directory in index.directories if posixpath.basename(directory).lower() in _INCLUDE_DIR_NAMES
        )

    def resolve(self, importer: str, imported: ExtractedImport) -> Resolution:
        header = imported.module.replace("\\", "/")
        search_dirs = ([parent_dir(importer)] if imported.is_relative else []) + ["", *self._include_dirs]
        found = self._index.first_existing(join_relative(directory, header) for directory in search_dirs)
        if found is None:
            matches = self._index.find_by_suffix(header)
            found = matches[0] if len(matches) == 1 else None
        if found:
            return Resolution.internal([found])
        return UNRESOLVED if imported.is_relative else EXTERNAL
