"""Python import extraction.

Uses the standard library ``ast`` parser, which only parses and never executes
anything. If a file does not parse (Python 2, syntax errors, templates), a
line-based fallback reports the imports it can still recognise.
"""

from __future__ import annotations

import ast
import re
import threading
import warnings

from app.analyzers.imports.base import ExtractedImport, by_line
from app.models.enums import ImportKind
from app.utils.text import LineIndex

_FALLBACK_IMPORT = re.compile(r"^[ \t]*import[ \t]+(?P<body>[\w. \t,]+)", re.M)
_FALLBACK_FROM = re.compile(
    r"^[ \t]*from[ \t]+(?P<module>\.+[\w.]*|[\w.]+)[ \t]+import[ \t]+(?P<names>\([^)]*\)|[^\n#;]+)",
    re.M,
)
_IDENTIFIER = re.compile(r"^(?:\*|[A-Za-z_]\w*)$")
_DOTTED = re.compile(r"^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*$")


# One-entry, per-thread memo: the import extractor and the symbol analyzer both
# need the AST of the same text, one after the other. Keyed by object identity.
_parse_memo = threading.local()


def parse_python(text: str) -> ast.Module | None:
    """Parse source text with ``ast`` (parse only, nothing is executed). None on syntax errors."""
    cached = getattr(_parse_memo, "entry", None)
    if cached is not None and cached[0] is text:
        return cached[1]
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # e.g. SyntaxWarning for invalid escape sequences
            tree: ast.Module | None = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        tree = None
    _parse_memo.entry = (text, tree)
    return tree


def extract_python_imports(text: str) -> list[ExtractedImport]:
    tree = parse_python(text)
    if tree is None:
        return _extract_with_patterns(text)

    results: list[ExtractedImport] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                results.append(ExtractedImport(alias.name, ImportKind.IMPORT, node.lineno))
        elif isinstance(node, ast.ImportFrom):
            level = node.level or 0
            results.append(
                ExtractedImport(
                    module="." * level + (node.module or ""),
                    kind=ImportKind.FROM_IMPORT,
                    line=node.lineno,
                    names=tuple(alias.name for alias in node.names),
                    is_relative=level > 0,
                )
            )
    return by_line(results)


def _extract_with_patterns(text: str) -> list[ExtractedImport]:
    """Best-effort extraction for files that ``ast`` cannot parse."""
    results: list[ExtractedImport] = []
    lines = LineIndex(text)

    for match in _FALLBACK_IMPORT.finditer(text):
        line = lines.line_of(match.start())
        for part in match.group("body").split(","):
            module = part.strip().split()[0] if part.strip() else ""
            if _DOTTED.match(module):
                results.append(ExtractedImport(module, ImportKind.IMPORT, line))

    for match in _FALLBACK_FROM.finditer(text):
        module = match.group("module")
        names = tuple(
            name
            for name in (part.strip().split()[0] for part in match.group("names").strip("()").split(",") if part.strip())
            if _IDENTIFIER.match(name)
        )
        results.append(
            ExtractedImport(
                module,
                ImportKind.FROM_IMPORT,
                lines.line_of(match.start()),
                names=names,
                is_relative=module.startswith("."),
            )
        )
    return by_line(results)

