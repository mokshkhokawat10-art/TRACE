"""Java / Kotlin / Scala import resolution by fully-qualified name.

``com.acme.auth.TokenService`` maps to any file ending in
``com/acme/auth/TokenService.{java,kt,scala}``. Static and nested imports
(``com.acme.Util.helper``) are retried with up to two trailing segments removed.

An import that is not found is ``unresolved`` when its package directory
exists in the repository (e.g. a Kotlin top-level function), otherwise ``external``.
"""

from __future__ import annotations

from app.analyzers.imports.base import ExtractedImport
from app.analyzers.resolution.base import EXTERNAL, UNRESOLVED, Resolution
from app.analyzers.resolution.index import RepositoryIndex

_SOURCE_EXTENSIONS = (".java", ".kt", ".scala")
_MAX_MEMBER_SEGMENTS = 2


class JvmResolver:
    def __init__(self, index: RepositoryIndex) -> None:
        self._index = index
        self._package_cache: dict[str, bool] = {}

    def resolve(self, importer: str, imported: ExtractedImport) -> Resolution:
        wildcard = imported.module.endswith(".*")
        parts = imported.module.removesuffix(".*").split(".")
        if len(parts) < 2 and not wildcard:
            return EXTERNAL

        # For "com.acme.*" the target may itself be a class (a static/nested wildcard import).
        # Keep at least two segments, so "com.acme.Foo" never degrades to a bare "com".
        for drop in range(0, max(0, min(_MAX_MEMBER_SEGMENTS, len(parts) - 2)) + 1):
            class_parts = parts[: len(parts) - drop]
            matches = [
                path
                for extension in _SOURCE_EXTENSIONS
                for path in self._index.find_by_suffix("/".join(class_parts) + extension)
            ]
            if matches:
                return Resolution.internal(sorted(matches))

        package = parts if wildcard else parts[:-1]
        return UNRESOLVED if self._package_exists("/".join(package)) else EXTERNAL

    def _package_exists(self, package_path: str) -> bool:
        if package_path not in self._package_cache:
            self._package_cache[package_path] = bool(package_path) and any(
                directory == package_path or directory.endswith("/" + package_path)
                for directory in self._index.directories
            )
        return self._package_cache[package_path]
