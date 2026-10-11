"""Import extraction for C#, Go, Rust and Swift."""

from __future__ import annotations

import re

from app.analyzers.imports.base import ExtractedImport, by_line, find_imports
from app.analyzers.imports.comments import strip_c_style_comments
from app.models.enums import ImportKind
from app.utils.text import LineIndex

_CSHARP_USING = re.compile(
    r"^[ \t]*(?:global[ \t]+)?using[ \t]+(?:static[ \t]+)?(?:\w+[ \t]*=[ \t]*)?(?P<module>[\w.]+)[ \t]*;",
    re.M,
)

_GO_SINGLE = re.compile(r'^[ \t]*import[ \t]+(?:[\w.]+[ \t]+)?"(?P<module>[^"\n]+)"', re.M)
_GO_BLOCK = re.compile(r"^[ \t]*import[ \t]*\((?P<body>[^)]*)\)", re.M)
_GO_BLOCK_ITEM = re.compile(r'^[ \t]*(?:[\w.]+[ \t]+)?"(?P<module>[^"\n]+)"', re.M)

_RUST_USE = re.compile(r"^[ \t]*(?:pub(?:\([^)\n]*\))?[ \t]+)?use[ \t]+(?:::)?(?P<module>\w+(?:::\w+)*)", re.M)
_RUST_EXTERN_CRATE = re.compile(r"^[ \t]*extern[ \t]+crate[ \t]+(?P<module>\w+)", re.M)
_RUST_MOD = re.compile(r"^[ \t]*(?:pub(?:\([^)\n]*\))?[ \t]+)?mod[ \t]+(?P<module>\w+)[ \t]*;", re.M)

_SWIFT_IMPORT = re.compile(
    r"^[ \t]*(?:@\w+(?:\([^)\n]*\))?[ \t]+)*import[ \t]+"
    r"(?:(?:typealias|struct|class|enum|protocol|let|var|func)[ \t]+)?(?P<module>[\w.]+)",
    re.M,
)


def extract_csharp_imports(text: str) -> list[ExtractedImport]:
    code = strip_c_style_comments(text)
    return find_imports(_CSHARP_USING, code, LineIndex(code), ImportKind.USE, group="module")


def extract_go_imports(text: str) -> list[ExtractedImport]:
    code = strip_c_style_comments(text)
    lines = LineIndex(code)
    results = find_imports(_GO_SINGLE, code, lines, ImportKind.IMPORT, group="module")
    for block in _GO_BLOCK.finditer(code):
        offset = block.start("body")
        for item in _GO_BLOCK_ITEM.finditer(block.group("body")):
            results.append(
                ExtractedImport(item.group("module"), ImportKind.IMPORT, lines.line_of(offset + item.start("module")))
            )
    return by_line(results)


def extract_rust_imports(text: str) -> list[ExtractedImport]:
    code = strip_c_style_comments(text)
    lines = LineIndex(code)
    results = find_imports(
        _RUST_USE, code, lines, ImportKind.USE, group="module",
        is_relative=lambda module: module.split("::")[0] in ("self", "super"),
    )
    results += find_imports(_RUST_EXTERN_CRATE, code, lines, ImportKind.IMPORT, group="module")
    # ``mod name;`` loads name.rs or name/mod.rs next to the declaring file.
    results += find_imports(_RUST_MOD, code, lines, ImportKind.MODULE, group="module", is_relative=lambda _: True)
    return by_line(results)


def extract_swift_imports(text: str) -> list[ExtractedImport]:
    code = strip_c_style_comments(text)
    return find_imports(_SWIFT_IMPORT, code, LineIndex(code), ImportKind.IMPORT, group="module")
