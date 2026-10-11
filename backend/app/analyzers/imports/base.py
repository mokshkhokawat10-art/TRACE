"""Shared types and helpers for import extractors."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from app.models.enums import ImportKind
from app.utils.text import LineIndex


@dataclass(frozen=True)
class ExtractedImport:
    """An import as written in the source, before any resolution."""

    module: str
    kind: ImportKind
    line: int
    names: tuple[str, ...] = ()
    is_relative: bool = False


Extractor = Callable[[str], list[ExtractedImport]]


def find_imports(
    pattern: re.Pattern[str],
    text: str,
    lines: LineIndex,
    kind: ImportKind,
    *,
    group: str | int = 1,
    is_relative: Callable[[str], bool] = lambda _: False,
) -> list[ExtractedImport]:
    """Turn every match of ``pattern`` into an ``ExtractedImport`` built from ``group``.

    The reported line is where the match (the statement) starts, which matters for
    imports that span several lines.
    """
    results: list[ExtractedImport] = []
    for match in pattern.finditer(text):
        module = match.group(group).strip()
        if module:
            results.append(
                ExtractedImport(module, kind, lines.line_of(match.start()), is_relative=is_relative(module))
            )
    return results


def by_line(imports: list[ExtractedImport]) -> list[ExtractedImport]:
    """Order imports by position. The sort is stable, so same-line imports keep their order."""
    return sorted(imports, key=lambda item: item.line)
