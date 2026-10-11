"""JavaScript / TypeScript module resolution (Node-style, relative specifiers only).

* ``./x`` and ``../x`` are resolved against the importing file. TRACE tries the
  exact path, then known extensions, then ``x/index.*``, and maps
  ``./x.js`` to ``./x.ts`` (the TypeScript ESM convention).
* Bare specifiers (``react``, ``node:fs``, ``@scope/pkg``) are ``external``.
* Path aliases (``@/x``, ``~/x``, ``#x``) and absolute paths need build-tool
  configuration, which Phase 1 does not read, so they are ``unresolved``.
"""

from __future__ import annotations

import posixpath
from collections.abc import Iterator

from app.analyzers.imports.base import ExtractedImport
from app.analyzers.resolution.base import EXTERNAL, UNRESOLVED, Resolution
from app.analyzers.resolution.index import RepositoryIndex, join, join_relative, parent_dir

_EXTENSIONS = (".ts", ".tsx", ".d.ts", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts", ".vue", ".svelte", ".json")
_TS_EQUIVALENTS = {".js": (".ts", ".tsx"), ".jsx": (".tsx",), ".mjs": (".mts",), ".cjs": (".cts",)}
_ALIAS_PREFIXES = ("@/", "~/", "#")


class JavaScriptResolver:
    def __init__(self, index: RepositoryIndex) -> None:
        self._index = index

    def resolve(self, importer: str, imported: ExtractedImport) -> Resolution:
        spec = imported.module.split("?", 1)[0]  # drop bundler queries such as "?raw"
        if not imported.is_relative:
            if spec.startswith(_ALIAS_PREFIXES) or spec.startswith("/"):
                return UNRESOLVED
            return EXTERNAL
        target = join_relative(parent_dir(importer), spec)
        if target is None:
            return UNRESOLVED
        found = self._index.first_existing(self._candidates(target))
        return Resolution.internal([found]) if found else UNRESOLVED

    @staticmethod
    def _candidates(target: str) -> Iterator[str]:
        yield target
        stem, extension = posixpath.splitext(target)
        for equivalent in _TS_EQUIVALENTS.get(extension, ()):
            yield stem + equivalent
        if target:
            for extension in _EXTENSIONS:
                yield target + extension
        for extension in _EXTENSIONS:
            yield join(target, "index" + extension)
