"""Structural analysis: symbols, bindings and name uses, one file at a time.

Python uses the standard ``ast`` module. JavaScript, TypeScript, Java, Kotlin,
C, C++, C#, Go, Rust, Swift, PHP and Ruby use tree-sitter grammars. Both only
parse source text; nothing is compiled, imported or executed. A language without
an analyzer is ``unsupported``; a parser failure is ``failed``. Neither stops
the analysis of other files.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from functools import lru_cache
from typing import TYPE_CHECKING

from app.analyzers.symbols.base import FAILED, UNSUPPORTED, StructureResult
from app.analyzers.symbols.python import PythonStructureAnalyzer
from app.core.logging import get_logger, log_event

if TYPE_CHECKING:
    from app.analyzers.symbols.treesitter.walker import LanguageSpec

logger = get_logger("symbols")

_TSX_SUFFIX = ".tsx"  # TSX needs its own grammar: ``<T>x`` is a cast in .ts but JSX in .tsx


@lru_cache(maxsize=1)
def _tree_sitter_specs() -> Mapping[str, LanguageSpec]:
    """Language name -> ``LanguageSpec``. Empty when tree-sitter itself is not installed."""
    try:
        from app.analyzers.symbols.treesitter.languages import (
            c_family,
            csharp,
            go,
            java,
            javascript,
            kotlin,
            php,
            ruby,
            rust,
            swift,
        )
    except ImportError as exc:
        log_event(logger, logging.WARNING, "structure_parser_unavailable", error_type=type(exc).__name__)
        return {}
    return {
        "JavaScript": javascript.JAVASCRIPT,
        "TypeScript": javascript.TYPESCRIPT,
        "Java": java.JAVA,
        "Kotlin": kotlin.KOTLIN,
        "C": c_family.C,
        "C++": c_family.CPP,
        "C#": csharp.CSHARP,
        "Go": go.GO,
        "Rust": rust.RUST,
        "Swift": swift.SWIFT,
        "PHP": php.PHP,
        "Ruby": ruby.RUBY,
    }


def supported_languages() -> frozenset[str]:
    return frozenset({"Python", *_tree_sitter_specs()})


class StructureAnalyzer:
    def __init__(self) -> None:
        self._python = PythonStructureAnalyzer()

    def analyze(self, language: str, text: str, path: str) -> StructureResult:
        """Symbols of one file. Never raises: failures become ``FAILED`` and are logged without contents."""
        try:
            if language == "Python":
                return self._python.analyze(text, path, language)
            spec = _tree_sitter_specs().get(language)
            if spec is None:
                return UNSUPPORTED
            return _analyze_with_tree_sitter(spec, language, text, path)
        except Exception as exc:  # noqa: BLE001 - one malformed file must not abort the analysis
            # Log only the exception type: messages can quote source text.
            log_event(logger, logging.WARNING, "structure_analysis_failed", file_path=path,
                      language=language, error_type=type(exc).__name__)
            return FAILED


def _analyze_with_tree_sitter(spec: LanguageSpec, language: str, text: str, path: str) -> StructureResult:
    from app.analyzers.symbols.treesitter.languages.javascript import TSX
    from app.analyzers.symbols.treesitter.parsing import default_grammars
    from app.analyzers.symbols.treesitter.walker import Walker

    if language == "TypeScript" and path.lower().endswith(_TSX_SUFFIX):
        spec = TSX
    tree = default_grammars().parse(spec.grammar, text.encode("utf-8", errors="replace"))
    if tree is None:
        return UNSUPPORTED  # the grammar could not be loaded; already logged once
    return Walker(spec, text, path, language).run(tree.root_node)


__all__ = ["StructureAnalyzer", "StructureResult", "supported_languages"]
