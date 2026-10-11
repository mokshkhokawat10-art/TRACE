"""Java, Kotlin and Scala ``import`` extraction.

Wildcard imports keep a trailing ``.*`` (Scala's ``._`` is normalised to it)
so resolvers can tell them apart from class imports.
"""

from __future__ import annotations

import re

from app.analyzers.imports.base import ExtractedImport
from app.analyzers.imports.comments import strip_c_style_comments
from app.models.enums import ImportKind
from app.utils.text import LineIndex

_JAVA = re.compile(r"^[ \t]*import[ \t]+(?:static[ \t]+)?(?P<module>\w+(?:\.\w+)*(?:\.\*)?)[ \t]*;", re.M)
_KOTLIN = re.compile(r"^[ \t]*import[ \t]+(?P<module>[\w`]+(?:\.[\w`]+)*(?:\.\*)?)", re.M)
_SCALA = re.compile(
    r"^[ \t]*import[ \t]+(?P<module>\w+(?:\.\w+)*?)(?:\.(?P<selector>\{[^}\n]*\}|_|\*))?"
    r"(?:[ \t]+as\b|[ \t]*(?:$|;))",
    re.M,
)


def _extract(pattern: re.Pattern[str], text: str) -> list[ExtractedImport]:
    code = strip_c_style_comments(text)
    lines = LineIndex(code)
    results: list[ExtractedImport] = []
    for match in pattern.finditer(code):
        module = match.group("module").replace("`", "")
        names: tuple[str, ...] = ()
        selector = match.groupdict().get("selector")
        if selector in ("_", "*"):
            module += ".*"
        elif selector:
            names = tuple(
                part.split("=>")[0].strip()
                for part in selector.strip("{}").split(",")
                if part.strip() and part.split("=>")[0].strip() != "_"
            )
        results.append(ExtractedImport(module, ImportKind.IMPORT, lines.line_of(match.start()), names))
    return results


def extract_java_imports(text: str) -> list[ExtractedImport]:
    return _extract(_JAVA, text)


def extract_kotlin_imports(text: str) -> list[ExtractedImport]:
    return _extract(_KOTLIN, text)


def extract_scala_imports(text: str) -> list[ExtractedImport]:
    return _extract(_SCALA, text)
