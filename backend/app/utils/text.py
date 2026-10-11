"""Text helpers: line counting and offset-to-line mapping."""

from __future__ import annotations

from bisect import bisect_right


def count_lines(text: str) -> int:
    """Count lines the way editors do.

    ``\\n``, ``\\r\\n`` and a lone ``\\r`` each end a line. A final line without
    a terminator still counts, and an empty string has zero lines.
    """
    if not text:
        return 0
    newlines = text.count("\n") + text.count("\r") - text.count("\r\n")
    return newlines + (0 if text.endswith(("\n", "\r")) else 1)


def first_line(text: str, limit: int = 256) -> str:
    """Return the first line of ``text`` (used for shebang detection)."""
    head = text[:limit]
    for terminator in ("\n", "\r"):
        index = head.find(terminator)
        if index != -1:
            head = head[:index]
    return head


class ColumnMapper:
    """Converts UTF-8 byte columns (as reported by ``ast`` and tree-sitter) to character columns."""

    def __init__(self, text: str) -> None:
        self._text = text
        self._lines: list[str] | None = None

    def char_column(self, line: int, byte_column: int) -> int:
        if byte_column <= 0:
            return 0
        if self._lines is None:
            self._lines = self._text.split("\n")
        if not 1 <= line <= len(self._lines):
            return byte_column
        source_line = self._lines[line - 1]
        if source_line.isascii():
            return byte_column
        return len(source_line.encode("utf-8", errors="replace")[:byte_column].decode("utf-8", errors="ignore"))


class LineIndex:
    """Maps character offsets in a string to 1-based line numbers."""

    def __init__(self, text: str) -> None:
        self._starts = [0]
        position = text.find("\n")
        while position != -1:
            self._starts.append(position + 1)
            position = text.find("\n", position + 1)

    def line_of(self, offset: int) -> int:
        return bisect_right(self._starts, offset)
