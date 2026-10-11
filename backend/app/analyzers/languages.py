"""Central language registry.

All extension, filename and shebang knowledge lives here. To support a new
language, add one ``Language`` entry to ``LANGUAGES``. Nothing else in the
codebase should check extensions directly.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from app.models.enums import LanguageCategory

UNKNOWN_LANGUAGE_NAME = "Unknown"


@dataclass(frozen=True)
class Language:
    name: str
    category: LanguageCategory
    extensions: tuple[str, ...] = ()
    filenames: tuple[str, ...] = ()
    interpreters: tuple[str, ...] = ()

    @property
    def is_source(self) -> bool:
        return self.category.is_source


UNKNOWN = Language(UNKNOWN_LANGUAGE_NAME, LanguageCategory.UNKNOWN)

_P = LanguageCategory.PROGRAMMING

LANGUAGES: tuple[Language, ...] = (
    # Programming languages
    Language("Python", _P, (".py", ".pyw", ".pyi"), interpreters=("python", "pypy")),
    Language("JavaScript", _P, (".js", ".jsx", ".mjs", ".cjs"), interpreters=("node", "nodejs", "deno", "bun")),
    Language("TypeScript", _P, (".ts", ".tsx", ".mts", ".cts")),
    Language("Java", _P, (".java",)),
    Language("C", _P, (".c", ".h")),
    Language("C++", _P, (".cpp", ".cc", ".cxx", ".c++", ".hpp", ".hh", ".hxx", ".h++", ".ipp", ".tpp", ".inl")),
    Language("C#", _P, (".cs", ".csx")),
    Language("Go", _P, (".go",)),
    Language("Rust", _P, (".rs",)),
    Language("PHP", _P, (".php", ".phtml"), interpreters=("php",)),
    Language("Ruby", _P, (".rb", ".rake", ".gemspec"), ("Rakefile", "Gemfile"), ("ruby",)),
    Language("Swift", _P, (".swift",)),
    Language("Kotlin", _P, (".kt", ".kts")),
    Language("Scala", _P, (".scala", ".sc")),
    Language("Dart", _P, (".dart",)),
    Language("Lua", _P, (".lua",), interpreters=("lua",)),
    Language("Perl", _P, (".pl", ".pm"), interpreters=("perl",)),
    Language("R", _P, (".r",), interpreters=("rscript",)),
    Language("Objective-C", _P, (".m", ".mm")),
    Language("Shell", _P, (".sh", ".bash", ".zsh", ".ksh", ".fish"), interpreters=("sh", "bash", "zsh", "ksh", "dash", "fish")),
    Language("PowerShell", _P, (".ps1", ".psm1", ".psd1"), interpreters=("pwsh", "powershell")),
    Language("Batch", _P, (".bat", ".cmd")),
    Language("Vue", _P, (".vue",)),
    Language("Svelte", _P, (".svelte",)),
    # Markup, styles and queries (counted as source)
    Language("HTML", LanguageCategory.MARKUP, (".html", ".htm", ".xhtml")),
    Language("CSS", LanguageCategory.STYLESHEET, (".css",)),
    Language("SCSS", LanguageCategory.STYLESHEET, (".scss",)),
    Language("Sass", LanguageCategory.STYLESHEET, (".sass",)),
    Language("Less", LanguageCategory.STYLESHEET, (".less",)),
    Language("SQL", LanguageCategory.QUERY, (".sql",)),
    Language("GraphQL", LanguageCategory.QUERY, (".graphql", ".gql")),
    # Data and configuration (not source)
    Language("JSON", LanguageCategory.DATA, (".json", ".jsonc", ".json5")),
    Language("YAML", LanguageCategory.DATA, (".yml", ".yaml")),
    Language("TOML", LanguageCategory.DATA, (".toml",)),
    Language("XML", LanguageCategory.DATA, (".xml", ".xsd", ".xsl", ".plist")),
    Language("INI", LanguageCategory.DATA, (".ini", ".cfg", ".conf", ".properties")),
    Language("CSV", LanguageCategory.DATA, (".csv", ".tsv")),
    Language("SVG", LanguageCategory.DATA, (".svg",)),
    # Documentation
    Language("Markdown", LanguageCategory.DOCUMENTATION, (".md", ".markdown", ".mdx")),
    Language("reStructuredText", LanguageCategory.DOCUMENTATION, (".rst",)),
    Language("Text", LanguageCategory.DOCUMENTATION, (".txt",)),
    # Build tooling
    Language("Dockerfile", LanguageCategory.BUILD, (".dockerfile",), ("Dockerfile", "Containerfile")),
    Language("Makefile", LanguageCategory.BUILD, (".mk", ".mak"), ("Makefile", "makefile", "GNUmakefile")),
    Language("CMake", LanguageCategory.BUILD, (".cmake",), ("CMakeLists.txt",)),
    Language("Gradle", LanguageCategory.BUILD, (".gradle",)),
)

# "#!/usr/bin/env -S python3 -u" -> "python3"; "#!/bin/bash" -> "bash"
_SHEBANG = re.compile(r"^#!\s*(?:\S*/)?(?:env\s+(?:-\S+\s+)*)?(?P<interp>[^\s/]+)")
_VERSION_SUFFIX = re.compile(r"[\d.]+$")


class LanguageRegistry:
    """Index over ``LANGUAGES`` for fast lookups by extension, filename or interpreter."""

    def __init__(self, languages: tuple[Language, ...] = LANGUAGES) -> None:
        self._by_name: dict[str, Language] = {}
        self._by_extension: dict[str, Language] = {}
        self._by_filename: dict[str, Language] = {}
        self._by_interpreter: dict[str, Language] = {}

        for language in languages:
            _register(self._by_name, language.name, language, "language name")
            for ext in language.extensions:
                _register(self._by_extension, ext.lower(), language, "extension")
            for filename in language.filenames:
                _register(self._by_filename, filename, language, "filename")
            for interpreter in language.interpreters:
                _register(self._by_interpreter, interpreter, language, "interpreter")

    @property
    def languages(self) -> tuple[Language, ...]:
        return tuple(self._by_name.values())

    def get(self, name: str) -> Language | None:
        return self._by_name.get(name)

    def detect(self, filename: str, first_line: str | None = None) -> Language:
        """Detect a language from the filename, then the extension, then a shebang line."""
        if filename in self._by_filename:
            return self._by_filename[filename]
        extension = file_extension(filename)
        if extension in self._by_extension:
            return self._by_extension[extension]
        if first_line:
            interpreter = parse_shebang(first_line)
            if interpreter and interpreter in self._by_interpreter:
                return self._by_interpreter[interpreter]
        return UNKNOWN


def _register(index: dict[str, Language], key: str, language: Language, kind: str) -> None:
    existing = index.get(key)
    if existing is not None and existing is not language:
        raise ValueError(f"Duplicate {kind} {key!r}: claimed by {existing.name} and {language.name}")
    index[key] = language


def file_extension(filename: str) -> str:
    """Return the lower-cased final extension, including the dot (``'.py'``), or ``''``."""
    dot = filename.rfind(".")
    if dot <= 0 or dot == len(filename) - 1:  # no dot, dotfile (".gitignore"), or trailing dot
        return ""
    return filename[dot:].lower()


def parse_shebang(line: str) -> str | None:
    """Return the interpreter named in a shebang line without its version (``python3`` -> ``python``)."""
    match = _SHEBANG.match(line.strip())
    if not match:
        return None
    interpreter = match.group("interp").lower()
    if interpreter.endswith(".exe"):
        interpreter = interpreter[:-4]
    return _VERSION_SUFFIX.sub("", interpreter) or None


@lru_cache(maxsize=1)
def default_registry() -> LanguageRegistry:
    return LanguageRegistry()
