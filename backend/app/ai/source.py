"""Bounded, read-only source excerpts for the model.

The AI layer's only file access. It reads files the analysis discovered (looked up in the graph,
never a path from the model or the request) through ``code_search.read_analyzed_file``, which
re-checks each file first: still a regular file, not a link, inside the repository after
resolving links, and within the analysis size limit. Nothing is executed, imported or written.

An excerpt is a bounded line range of one file: at most ``max_lines`` lines, redacted as one block
(a private key that begins above the excerpt is still recognized), then each cut to 300 characters.
Files that usually hold credentials (``.env``, keys, certificates, ``.npmrc`` ...) are never read.
"""

from __future__ import annotations

import fnmatch
import posixpath
import re
from dataclasses import dataclass

from app.ai.redaction import Redactor, inside_private_key
from app.core.exceptions import PathNotFoundError
from app.graph import ids
from app.graph.knowledge_graph import KnowledgeGraph
from app.models.enums import NodeType
from app.query import limits as query_limits
from app.query.code_search import SkippedFile, read_analyzed_file, repository_root
from app.utils.encoding import decode_text, looks_binary

_LINE_BREAK = re.compile(r"\r\n|\r|\n")  # the line breaks the analysis counts

SENSITIVE_FILE_PATTERNS = (
    ".env", ".env.*", "*.env", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore", "*.crt", "*.cer",
    "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", ".npmrc", ".pypirc", ".netrc", ".git-credentials",
    ".htpasswd", "credentials", "credentials.*", "secrets", "secrets.*", "*.secret", "*.secrets",
)


def is_sensitive_file(path: str | None) -> bool:
    """Files that usually hold credentials. TRACE never sends their contents to a model."""
    if not path:
        return False
    name = posixpath.basename(path).lower()
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in SENSITIVE_FILE_PATTERNS)


@dataclass(frozen=True)
class Snippet:
    file_path: str
    start_line: int
    end_line: int
    lines: list[str]  # redacted, cut to MAX_LINE_CHARS
    truncated: bool  # the requested range was longer than max_lines
    changed_since_analysis: bool  # the file's size differs from the analysis: lines may have moved


class SourceReader:
    """Reads excerpts of one repository's analyzed files. Each file is read at most once."""

    def __init__(self, graph: KnowledgeGraph, max_file_size_bytes: int, redactor: Redactor) -> None:
        self._graph = graph
        self._max_file_size = max_file_size_bytes
        self._redactor = redactor
        self._files: dict[str, tuple[list[str], bool] | str] = {}  # path -> (lines, changed) or skip reason

    def excerpt(self, file_path: str, start_line: int, end_line: int, max_lines: int) -> Snippet | str:
        """Lines ``start_line``..``end_line`` (1-based, inclusive), or the reason they cannot be read."""
        if is_sensitive_file(file_path):
            return "sensitive_file"
        loaded = self._load(file_path)
        if isinstance(loaded, str):
            return loaded
        lines, changed = loaded
        if start_line < 1 or start_line > len(lines):
            return "line_out_of_range"
        last = min(end_line, len(lines))
        shown_last = min(last, start_line + max_lines - 1)
        redacted = self._redactor.redact_lines(lines[start_line - 1:shown_last],
                                               in_private_key=inside_private_key(lines, start_line - 1))
        return Snippet(file_path, start_line, shown_last, [_cut(line) for line in redacted], shown_last < last, changed)

    def _load(self, file_path: str) -> tuple[list[str], bool] | str:
        if file_path in self._files:
            return self._files[file_path]
        self._files[file_path] = result = self._read(file_path)
        return result

    def _read(self, file_path: str) -> tuple[list[str], bool] | str:
        file = self._graph.node(ids.file_id(file_path))
        if file is None or file.node_type is not NodeType.FILE:
            return "not_analyzed"
        repository_path = self._graph.repository.metadata.get("path")
        if not repository_path:
            return "no_repository_path"
        try:
            root, root_real = repository_root(repository_path)
            data = read_analyzed_file(root, root_real, file, self._max_file_size)
        except SkippedFile as skipped:
            return skipped.reason
        except PathNotFoundError:  # the repository directory itself is gone
            return "repository_unreadable"
        if len(data) > self._max_file_size:
            return "too_large"
        if looks_binary(data):
            return "binary"
        changed = len(data) != file.metadata.get("size_bytes")
        return _LINE_BREAK.split(decode_text(data).text), changed


def _cut(line: str) -> str:
    limit = query_limits.MAX_LINE_CHARS
    return line if len(line) <= limit else line[:limit] + "…"
