"""SEARCH_CODE: static text search in the files TRACE analyzed.

This is the only part of the query engine that reads files, and it only reads text. Nothing is
executed, imported, compiled or parsed. Each file:

* comes from the graph (files the analysis discovered), never from a path in the request;
* is checked again before it is read, because the disk may have changed since the analysis: it
  must still be a regular file, not a link, inside the repository after resolving links, and no
  larger than the analysis size limit;
* is opened read-only with ``read_file_head`` and decoded the way the analysis decodes it.

Code search is never cached, because files can change after the graph was built. Results say
when a file's size no longer matches the graph (``changed_since_analysis``).
"""

from __future__ import annotations

import os
import re
import stat
from bisect import bisect_right
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from app.core.exceptions import PathNotFoundError
from app.models.graph import GraphNode
from app.query import limits
from app.query.models import CodeLine, CodeMatch, LimitName
from app.utils.encoding import decode_text, looks_binary
from app.utils.fs import NotARegularFileError, is_link_stat, read_file_head

_LINE_BREAK = re.compile(r"\r\n|\r|\n")  # the same line breaks the analysis counts


@dataclass(frozen=True)
class TextQuery:
    text: str
    exact: bool  # one phrase, rather than every word somewhere on the line
    case_sensitive: bool
    whole_word: bool
    context_lines: int

    @property
    def terms(self) -> list[str]:
        return [self.text] if self.exact else list(dict.fromkeys(self.text.split())) or [self.text]

    def patterns(self) -> list[re.Pattern[str]]:
        flags = 0 if self.case_sensitive else re.IGNORECASE
        wrap = (lambda term: rf"(?<!\w){term}(?!\w)") if self.whole_word else (lambda term: term)
        # The longest term first: it is the most selective one to scan for.
        return [re.compile(wrap(re.escape(term)), flags) for term in sorted(self.terms, key=len, reverse=True)]


@dataclass
class CodeSearchOutcome:
    matches: list[CodeMatch] = field(default_factory=list)
    total: int = 0  # matching lines found
    files_scanned: int = 0
    bytes_scanned: int = 0
    files_with_matches: int = 0
    changed_files: int = 0
    skipped: Counter[str] = field(default_factory=Counter)
    limit_reached: LimitName | None = None


class SkippedFile(Exception):
    """An analyzed file that must not, or cannot, be read now. ``reason`` names the skip counter."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def repository_root(repository_path: str) -> tuple[Path, str]:
    """The repository directory and its resolved, case-normalized real path (for containment checks)."""
    root = Path(repository_path)
    try:
        return root, os.path.normcase(os.path.realpath(root, strict=True))
    except OSError:
        raise PathNotFoundError(f"The repository directory is no longer readable: {repository_path}") from None


def read_analyzed_file(root: Path, root_real: str, file: GraphNode, max_file_size: int) -> bytes:
    """Read an analyzed file after checking it again; at most ``max_file_size + 1`` bytes.

    Raises ``SkippedFile`` when the file must not be read: an invalid path, missing, a link, not a
    regular file, too large, outside the repository after resolving links, or unreadable.
    """
    relative = file.qualified_name
    parts = relative.split("/")
    if relative.startswith("/") or ".." in parts or ":" in parts[0]:
        raise SkippedFile("invalid_path")  # never produced by the scanner; refuse it anyway
    path = root.joinpath(*parts)
    try:
        path_stat = os.lstat(path)
    except FileNotFoundError:
        raise SkippedFile("missing") from None
    except OSError:
        raise SkippedFile("unreadable") from None
    if is_link_stat(path_stat):
        raise SkippedFile("link")
    if not stat.S_ISREG(path_stat.st_mode):
        raise SkippedFile("not_a_file")
    if path_stat.st_size > max_file_size:
        raise SkippedFile("too_large")
    if not _inside(os.path.normcase(os.path.realpath(path)), root_real):  # a parent directory became a link
        raise SkippedFile("outside_repository")
    try:
        return read_file_head(path, max_file_size + 1)
    except (NotARegularFileError, OSError):
        raise SkippedFile("unreadable") from None


class CodeSearcher:
    def __init__(self, max_file_size_bytes: int) -> None:
        self._max_file_size = max_file_size_bytes

    def search(self, repository_path: str, files: Sequence[GraphNode], query: TextQuery, max_results: int) -> CodeSearchOutcome:
        root, root_real = repository_root(repository_path)
        patterns = query.patterns()
        outcome = CodeSearchOutcome()
        for file in files:
            if outcome.files_scanned >= limits.CODE_SEARCH_MAX_FILES:
                outcome.limit_reached = "max_files"
                break
            size = file.metadata.get("size_bytes") or 0
            if outcome.bytes_scanned + size > limits.CODE_SEARCH_MAX_BYTES:
                outcome.limit_reached = "max_bytes"
                break
            read = self._read(root, root_real, file, outcome)
            if read is None:
                continue
            text, changed = read
            found = _search_text(text, patterns, query, file, changed, max_results - len(outcome.matches))
            if found.lines:
                outcome.files_with_matches += 1
                outcome.total += found.lines
                outcome.matches.extend(found.matches)
        return outcome

    def _read(self, root: Path, root_real: str, file: GraphNode, outcome: CodeSearchOutcome) -> tuple[str, bool] | None:
        """The file's text and whether its size changed since the analysis, or None if it must not be read."""
        try:
            data = read_analyzed_file(root, root_real, file, self._max_file_size)
        except SkippedFile as skipped:
            outcome.skipped[skipped.reason] += 1
            return None
        outcome.files_scanned += 1
        outcome.bytes_scanned += len(data)
        if len(data) > self._max_file_size:
            outcome.skipped["too_large"] += 1
            return None
        if looks_binary(data):
            outcome.skipped["binary"] += 1
            return None
        changed = len(data) != file.metadata.get("size_bytes")
        outcome.changed_files += changed
        return decode_text(data).text, changed


def _inside(path: str, root: str) -> bool:
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:  # Windows: different drives
        return False


@dataclass
class _FileMatches:
    lines: int = 0
    matches: list[CodeMatch] = field(default_factory=list)


def _search_text(
    text: str, patterns: list[re.Pattern[str]], query: TextQuery, file: GraphNode, changed: bool, room: int
) -> _FileMatches:
    found = _FileMatches()
    primary, others = patterns[0], patterns[1:]
    first = primary.search(text)
    if first is None:
        return found
    starts = [0] + [match.end() for match in _LINE_BREAK.finditer(text)]
    lines: list[str] | None = None
    candidate_lines = dict.fromkeys(bisect_right(starts, match.start()) - 1 for match in primary.finditer(text, first.start()))
    for index in candidate_lines:
        if lines is None:
            lines = _LINE_BREAK.split(text)
        line = lines[index]
        occurrences = [match for pattern in patterns for match in pattern.finditer(line)]
        if any(pattern.search(line) is None for pattern in others):
            continue
        found.lines += 1
        if len(found.matches) >= room:
            continue
        column = min(match.start() for match in occurrences)
        context = query.context_lines
        found.matches.append(CodeMatch(
            file_id=file.id,
            file_path=file.qualified_name,
            language=file.language,
            line=index + 1,
            column=column,
            line_text=_cut(line, column),
            match_count=len(primary.findall(line)) if query.exact or len(patterns) == 1 else len(occurrences),
            context_before=[CodeLine(line=number + 1, text=_cut(lines[number], 0))
                            for number in range(max(0, index - context), index)],
            context_after=[CodeLine(line=number + 1, text=_cut(lines[number], 0))
                           for number in range(index + 1, min(len(lines), index + 1 + context))],
            changed_since_analysis=changed,
            match_type="phrase" if query.exact or len(patterns) == 1 else "all_terms",
            reason=f"{file.qualified_name}:{index + 1}: {_cut(line.strip(), 0)[:120]}",
        ))
    return found


def _cut(line: str, column: int) -> str:
    """At most MAX_LINE_CHARS characters, keeping the match in view."""
    if len(line) <= limits.MAX_LINE_CHARS:
        return line
    start = max(0, min(column - limits.MAX_LINE_CHARS // 3, len(line) - limits.MAX_LINE_CHARS))
    cut = line[start:start + limits.MAX_LINE_CHARS]
    return ("…" if start else "") + cut + ("…" if start + limits.MAX_LINE_CHARS < len(line) else "")
