"""C / C++ / Objective-C ``#include`` and ``#import`` extraction."""

from __future__ import annotations

import re

from app.analyzers.imports.base import ExtractedImport
from app.analyzers.imports.comments import strip_c_style_comments
from app.models.enums import ImportKind
from app.utils.text import LineIndex

_INCLUDE = re.compile(
    r"""^[ \t]*\#[ \t]*(?:include|include_next|import)[ \t]*(?P<open>[<"])(?P<header>[^>"\n]+)[>"]""",
    re.M,
)


def extract_c_includes(text: str) -> list[ExtractedImport]:
    code = strip_c_style_comments(text)
    lines = LineIndex(code)
    return [
        ExtractedImport(
            module=match.group("header").strip(),
            kind=ImportKind.INCLUDE,
            line=lines.line_of(match.start()),
            # "local.h" is searched next to the including file first; <system.h> is not.
            is_relative=match.group("open") == '"',
        )
        for match in _INCLUDE.finditer(code)
    ]
