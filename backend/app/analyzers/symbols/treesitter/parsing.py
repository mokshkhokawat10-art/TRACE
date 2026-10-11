"""Loading tree-sitter grammars and parsing source text.

Grammars ship as prebuilt Python wheels and are imported lazily, on first use.
Nothing is compiled, downloaded or executed at runtime. A grammar that fails
to load is logged once; files in that language are then reported as
``unsupported`` and analysis continues.
"""

from __future__ import annotations

import importlib
import logging
import threading
from functools import lru_cache

from app.core.logging import get_logger, log_event

logger = get_logger("treesitter")

# grammar key -> (python module, function returning the language pointer)
GRAMMARS: dict[str, tuple[str, str]] = {
    "javascript": ("tree_sitter_javascript", "language"),
    "typescript": ("tree_sitter_typescript", "language_typescript"),
    "tsx": ("tree_sitter_typescript", "language_tsx"),
    "java": ("tree_sitter_java", "language"),
    "kotlin": ("tree_sitter_kotlin", "language"),
    "c": ("tree_sitter_c", "language"),
    "cpp": ("tree_sitter_cpp", "language"),
    "c_sharp": ("tree_sitter_c_sharp", "language"),
    "go": ("tree_sitter_go", "language"),
    "rust": ("tree_sitter_rust", "language"),
    "swift": ("tree_sitter_swift", "language"),
    "php": ("tree_sitter_php", "language_php"),
    "ruby": ("tree_sitter_ruby", "language"),
}


class GrammarRegistry:
    def __init__(self) -> None:
        self._languages: dict[str, object] = {}
        self._unavailable: set[str] = set()
        self._lock = threading.Lock()

    def language(self, key: str):  # -> tree_sitter.Language | None
        with self._lock:
            if key in self._languages:
                return self._languages[key]
            if key in self._unavailable or key not in GRAMMARS:
                return None
            module_name, function_name = GRAMMARS[key]
            try:
                import tree_sitter

                module = importlib.import_module(module_name)
                language = tree_sitter.Language(getattr(module, function_name)())
            except Exception as exc:  # noqa: BLE001 - a missing or incompatible grammar must not break analysis
                self._unavailable.add(key)
                log_event(logger, logging.WARNING, "grammar_unavailable", grammar=key, error_type=type(exc).__name__)
                return None
            self._languages[key] = language
            return language

    def parse(self, key: str, source: bytes):  # -> tree_sitter.Tree | None
        language = self.language(key)
        if language is None:
            return None
        import tree_sitter

        # Parsers are cheap and not thread-safe, so each parse gets its own.
        return tree_sitter.Parser(language).parse(source)


@lru_cache(maxsize=1)
def default_grammars() -> GrammarRegistry:
    return GrammarRegistry()
