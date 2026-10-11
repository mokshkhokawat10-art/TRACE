"""Import extraction for PHP, Ruby and shell scripts."""

from __future__ import annotations

import re

from app.analyzers.imports.base import ExtractedImport, by_line, find_imports
from app.analyzers.imports.comments import strip_c_style_and_hash_comments
from app.models.enums import ImportKind
from app.utils.text import LineIndex

_PHP_USE = re.compile(r"^[ \t]*use[ \t]+(?:function[ \t]+|const[ \t]+)?\\?(?P<module>[\w\\]+)", re.M)
_PHP_INCLUDE = re.compile(
    r"""\b(?:require_once|require|include_once|include)\b[ \t]*\(?[ \t]*(['"])(?P<module>[^'"\n]+)\1"""
)

_RUBY = re.compile(
    r"""^[ \t]*(?P<verb>require_relative|require|load)[ \t]*\(?[ \t]*(['"])(?P<module>[^'"\n]+)\2""",
    re.M,
)

_SHELL_SOURCE = re.compile(r"""^[ \t]*(?:source|\.)[ \t]+(['"]?)(?P<module>[^\s'";&|)]+)\1""", re.M)


def extract_php_imports(text: str) -> list[ExtractedImport]:
    code = strip_c_style_and_hash_comments(text)
    lines = LineIndex(code)
    results = [
        ExtractedImport(item.module.rstrip("\\"), item.kind, item.line)
        for item in find_imports(_PHP_USE, code, lines, ImportKind.USE, group="module")
    ]
    results += find_imports(
        _PHP_INCLUDE, code, lines, ImportKind.INCLUDE, group="module",
        is_relative=lambda module: not module.startswith("/"),
    )
    return by_line(results)


def extract_ruby_imports(text: str) -> list[ExtractedImport]:
    lines = LineIndex(text)
    return [
        ExtractedImport(
            module=match.group("module"),
            kind=ImportKind.REQUIRE,
            line=lines.line_of(match.start()),
            is_relative=match.group("verb") == "require_relative",
        )
        for match in _RUBY.finditer(text)
    ]


def extract_shell_imports(text: str) -> list[ExtractedImport]:
    lines = LineIndex(text)
    return [
        item
        for item in find_imports(
            _SHELL_SOURCE, text, lines, ImportKind.SOURCE, group="module",
            is_relative=lambda module: not module.startswith(("/", "~")),
        )
        if "$" not in item.module and "`" not in item.module  # dynamic paths cannot be known statically
    ]
