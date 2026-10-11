"""JavaScript / TypeScript import extraction (also used for Vue and Svelte files).

Recognised forms:
* ``import x from "m"``, ``import {a, b} from "m"``, ``import * as ns from "m"``, ``import "m"``
* ``import type {T} from "m"``
* ``export ... from "m"`` (re-exports)
* ``require("m")`` and ``import("m")``, only with a literal specifier
"""

from __future__ import annotations

import re

from app.analyzers.imports.base import ExtractedImport, by_line, find_imports
from app.analyzers.imports.comments import strip_c_style_comments
from app.models.enums import ImportKind
from app.utils.text import LineIndex

_STATIC_IMPORT = re.compile(
    r"""^[ \t]*import\s+(?:type\s+)?(?:[\w$*{}\s,]+?\s+from\s+)?(['"])(?P<spec>[^'"\n]+)\1""",
    re.M,
)
_RE_EXPORT = re.compile(
    r"""^[ \t]*export\s+(?:type\s+)?(?:\*(?:\s+as\s+[\w$]+)?|\{[^}]*\})\s*from\s*(['"])(?P<spec>[^'"\n]+)\1""",
    re.M,
)
_REQUIRE = re.compile(r"""(?<![\w$.])require\s*\(\s*(['"`])(?P<spec>[^'"`\n]+)\1\s*\)""")
_DYNAMIC_IMPORT = re.compile(r"""(?<![\w$.])import\s*\(\s*(['"`])(?P<spec>[^'"`\n]+)\1\s*\)""")


def is_relative_specifier(spec: str) -> bool:
    return spec.startswith(("./", "../")) or spec in (".", "..")


def extract_javascript_imports(text: str) -> list[ExtractedImport]:
    code = strip_c_style_comments(text)
    lines = LineIndex(code)
    results: list[ExtractedImport] = []
    for pattern, kind in (
        (_STATIC_IMPORT, ImportKind.IMPORT),
        (_RE_EXPORT, ImportKind.RE_EXPORT),
        (_REQUIRE, ImportKind.REQUIRE),
        (_DYNAMIC_IMPORT, ImportKind.DYNAMIC_IMPORT),
    ):
        results.extend(
            item
            for item in find_imports(pattern, code, lines, kind, group="spec", is_relative=is_relative_specifier)
            if "${" not in item.module  # template literals with substitutions are not static
        )
    return by_line(results)
