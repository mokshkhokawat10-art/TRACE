"""Import resolution: map extracted imports to files inside the repository.

Resolution only looks up paths in an in-memory index of the analyzed files. It
never imports, loads or executes repository code.
"""

from __future__ import annotations

from app.analyzers.imports.base import ExtractedImport
from app.analyzers.resolution.base import UNRESOLVED, Resolution, Resolver
from app.analyzers.resolution.c_family import CIncludeResolver
from app.analyzers.resolution.index import RepositoryIndex
from app.analyzers.resolution.javascript import JavaScriptResolver
from app.analyzers.resolution.jvm import JvmResolver
from app.analyzers.resolution.paths import RubyResolver, RustResolver, ScriptIncludeResolver, WebAssetResolver
from app.analyzers.resolution.python import PythonResolver


class DependencyResolver:
    """Dispatches each import to the resolver for its language.

    Languages without a resolver (Go, C#, Swift for now) get ``unresolved``.
    """

    def __init__(self, index: RepositoryIndex) -> None:
        javascript = JavaScriptResolver(index)
        c_family = CIncludeResolver(index)
        jvm = JvmResolver(index)
        scripts = ScriptIncludeResolver(index)
        web = WebAssetResolver(index)
        self._by_language: dict[str, Resolver] = {
            "Python": PythonResolver(index),
            "JavaScript": javascript,
            "TypeScript": javascript,
            "Vue": javascript,
            "Svelte": javascript,
            "C": c_family,
            "C++": c_family,
            "Objective-C": c_family,
            "Java": jvm,
            "Kotlin": jvm,
            "Scala": jvm,
            "Ruby": RubyResolver(index),
            "PHP": scripts,
            "Shell": scripts,
            "Rust": RustResolver(index),
            "HTML": web,
            "CSS": web,
            "SCSS": web,
            "Sass": web,
            "Less": web,
        }

    def resolve(self, language: str, importer: str, imported: ExtractedImport) -> Resolution:
        resolver = self._by_language.get(language)
        return resolver.resolve(importer, imported) if resolver else UNRESOLVED


__all__ = ["DependencyResolver", "RepositoryIndex", "Resolution"]
