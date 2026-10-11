"""Python import resolution.

Absolute imports are looked up under the likely import roots ("source roots"):
* the directory of the importing file, when that directory is not a package
  (Python puts a script's directory on ``sys.path``);
* the parent of every top-level package (a directory with ``__init__.py``
  whose parent has none);
* every directory containing project markers (``pyproject.toml``, ``setup.py``,
  ``setup.cfg``, ``requirements.txt``) and every ``src`` directory;
* the repository root.

An absolute import that is not found under any root is ``external`` (standard
library or third-party). A relative import that cannot be found is ``unresolved``.
"""

from __future__ import annotations

import posixpath

from app.analyzers.imports.base import ExtractedImport
from app.analyzers.resolution.base import EXTERNAL, UNRESOLVED, Resolution
from app.analyzers.resolution.index import RepositoryIndex, is_within, join, parent_dir
from app.models.enums import ImportKind

_PROJECT_MARKERS = ("pyproject.toml", "setup.py", "setup.cfg", "requirements.txt")
_MODULE_SUFFIXES = (".py", "/__init__.py", ".pyi", "/__init__.pyi")


class PythonResolver:
    def __init__(self, index: RepositoryIndex) -> None:
        self._index = index
        self._packages = frozenset(
            directory for directory in index.directories if index.has_file(join(directory, "__init__.py"))
        )
        self._python_dirs = frozenset(parent_dir(path) for path in index.files if path.endswith((".py", ".pyi")))

        roots = {""}
        roots.update(parent_dir(package) for package in self._packages if parent_dir(package) not in self._packages)
        for marker in _PROJECT_MARKERS:
            roots.update(parent_dir(path) for path in index.files_named(marker))
        roots.update(directory for directory in index.directories if posixpath.basename(directory) == "src")
        # Deepest first: the most specific root wins.
        self._roots = sorted(roots, key=lambda root: (-root.count("/") - (root != ""), root))
        self._roots_cache: dict[str, list[str]] = {}

    def resolve(self, importer: str, imported: ExtractedImport) -> Resolution:
        names = imported.names if imported.kind is ImportKind.FROM_IMPORT else ()
        if imported.is_relative:
            return self._resolve_relative(importer, imported.module, names)
        for root in self._roots_for(parent_dir(importer)):
            found = self._resolve_in(root, imported.module, names)
            if found is not None:
                return found
        return EXTERNAL

    def _resolve_relative(self, importer: str, module: str, names: tuple[str, ...]) -> Resolution:
        level = len(module) - len(module.lstrip("."))
        base = parent_dir(importer)
        for _ in range(level - 1):
            if base == "":
                return UNRESOLVED  # climbs above the repository root
            base = parent_dir(base)
        return self._resolve_in(base, module[level:], names) or UNRESOLVED

    def _resolve_in(self, root: str, module: str, names: tuple[str, ...]) -> Resolution | None:
        """Resolve ``module`` (and ``from module import names``) under one root."""
        module_path = join(root, module.replace(".", "/"))
        module_file = self._module_file(module_path)

        explicit_names = [name for name in names if name != "*"]
        submodules = [
            found for found in (self._module_file(join(module_path, name)) for name in explicit_names) if found
        ]
        if submodules:
            # Names that are not submodules are attributes of the module itself.
            if module_file and (len(submodules) < len(explicit_names) or "*" in names):
                submodules.insert(0, module_file)
            return Resolution.internal(submodules)
        if module_file:
            return Resolution.internal([module_file])
        if module and module_path in self._python_dirs:
            return Resolution.internal()  # namespace package: a directory without __init__.py
        return None

    def _module_file(self, module_path: str) -> str | None:
        if not module_path:
            return self._index.first_existing(["__init__.py", "__init__.pyi"])
        return self._index.first_existing(module_path + suffix for suffix in _MODULE_SUFFIXES)

    def _roots_for(self, directory: str) -> list[str]:
        cached = self._roots_cache.get(directory)
        if cached is None:
            own = [] if directory in self._packages else [directory]
            enclosing = [root for root in self._roots if is_within(directory, root)]
            others = [root for root in self._roots if not is_within(directory, root)]
            cached = list(dict.fromkeys(own + enclosing + others))
            self._roots_cache[directory] = cached
        return cached
