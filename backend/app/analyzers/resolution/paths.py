"""Resolution for languages whose imports are file paths.

Covers Ruby, PHP, shell, HTML, stylesheets and Rust ``mod`` declarations.
Namespace-style imports in these languages (PHP ``use``, Rust ``use``) need
semantic analysis and stay ``unresolved`` in Phase 1, except Rust's standard
crates, which are ``external``.
"""

from __future__ import annotations

import posixpath
from collections.abc import Iterator

from app.analyzers.imports.base import ExtractedImport
from app.analyzers.resolution.base import EXTERNAL, UNRESOLVED, Resolution
from app.analyzers.resolution.index import RepositoryIndex, join, join_relative, parent_dir
from app.models.enums import ImportKind

_URL_PREFIXES = ("http://", "https://", "//")
_STYLESHEET_EXTENSIONS = (".css", ".scss", ".sass", ".less")
_RUST_STD_CRATES = frozenset({"std", "core", "alloc", "proc_macro", "test"})
_RUST_MODULE_OWNERS = frozenset({"mod.rs", "lib.rs", "main.rs"})


def _with_extensions(path: str | None, extensions: tuple[str, ...]) -> Iterator[str]:
    if path is None:
        return
    yield path
    for extension in extensions:
        yield path + extension


def _internal_or(found: str | None, fallback: Resolution) -> Resolution:
    return Resolution.internal([found]) if found else fallback


class RubyResolver:
    """``require_relative`` resolves against the file; ``require`` checks ``lib/`` and the root."""

    def __init__(self, index: RepositoryIndex) -> None:
        self._index = index

    def resolve(self, importer: str, imported: ExtractedImport) -> Resolution:
        if imported.is_relative:
            target = join_relative(parent_dir(importer), imported.module)
            return _internal_or(self._index.first_existing(_with_extensions(target, (".rb",))), UNRESOLVED)
        candidates = (
            candidate
            for load_dir in ("lib", "")
            for candidate in _with_extensions(join_relative(load_dir, imported.module), (".rb",))
        )
        return _internal_or(self._index.first_existing(candidates), EXTERNAL)


class ScriptIncludeResolver:
    """PHP ``include``/``require`` and shell ``source``: relative to the file, then to the root."""

    def __init__(self, index: RepositoryIndex) -> None:
        self._index = index

    def resolve(self, importer: str, imported: ExtractedImport) -> Resolution:
        if imported.kind is ImportKind.USE or not imported.is_relative:
            return UNRESOLVED
        candidates = [join_relative(parent_dir(importer), imported.module), join_relative("", imported.module)]
        return _internal_or(self._index.first_existing(candidates), UNRESOLVED)


class WebAssetResolver:
    """HTML ``src``/``href`` and stylesheet ``@import``/``@use`` references."""

    def __init__(self, index: RepositoryIndex) -> None:
        self._index = index

    def resolve(self, importer: str, imported: ExtractedImport) -> Resolution:
        reference = imported.module.split("?", 1)[0].split("#", 1)[0]
        if reference.startswith(_URL_PREFIXES) or ":" in reference:
            return EXTERNAL  # remote URLs and built-ins such as "sass:math"
        if reference.startswith("/"):
            targets = [join_relative("", reference.lstrip("/"))]
        else:
            targets = [join_relative(parent_dir(importer), reference)]
        return _internal_or(self._index.first_existing(self._candidates(targets)), UNRESOLVED)

    @staticmethod
    def _candidates(targets: list[str | None]) -> Iterator[str]:
        for target in targets:
            yield from _with_extensions(target, _STYLESHEET_EXTENSIONS)
            if target:  # Sass partials: "@use 'theme'" may load "_theme.scss"
                directory, name = posixpath.split(target)
                yield from _with_extensions(join(directory, "_" + name), _STYLESHEET_EXTENSIONS)


class RustResolver:
    """``mod name;`` loads ``name.rs`` or ``name/mod.rs`` from the declaring module's directory."""

    def __init__(self, index: RepositoryIndex) -> None:
        self._index = index

    def resolve(self, importer: str, imported: ExtractedImport) -> Resolution:
        if imported.kind is not ImportKind.MODULE:
            crate = imported.module.split("::", 1)[0]
            return EXTERNAL if crate in _RUST_STD_CRATES else UNRESOLVED
        directory, filename = posixpath.split(importer)
        if filename not in _RUST_MODULE_OWNERS:
            directory = join(directory, posixpath.splitext(filename)[0])
        candidates = [join(directory, imported.module + ".rs"), join(directory, imported.module, "mod.rs")]
        return _internal_or(self._index.first_existing(candidates), UNRESOLVED)
