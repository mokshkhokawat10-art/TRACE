"""Source excerpts use case (Phase 7): bounded, redacted lines of an analyzed file.

The frontend's source viewer shows the code a citation points at. The file is looked up in the
repository's graph, so only files the analysis discovered can be read (a path that is not a file node
is ``file_not_found``, and ``..`` or absolute paths never name one). Reading goes through the AI
layer's ``SourceReader``: a regular file inside the repository, not a link, within the analysis size
limit. Files that usually hold credentials are withheld, and secrets in the returned lines are
redacted, exactly as in the excerpts a model receives. Nothing is executed or written.
"""

from __future__ import annotations

import posixpath

from app.ai.redaction import Redactor
from app.ai.source import SourceReader, is_sensitive_file
from app.core.config import Settings
from app.core.exceptions import (
    LineOutOfRangeError,
    SourceFileNotFoundError,
    SourceUnavailableError,
    SourceWithheldError,
)
from app.graph import ids
from app.models.enums import NodeType
from app.models.source import SourceExcerpt, SourceLine
from app.services.graph_service import GraphService

MAX_SOURCE_LINES = 400  # lines returned by one request
DEFAULT_SOURCE_LINES = 200  # lines returned when no end_line is given

_UNAVAILABLE = {
    "missing": "The file no longer exists.",
    "unreadable": "The file cannot be read.",
    "link": "The file is now a link; TRACE does not follow links.",
    "not_a_file": "The path is no longer a regular file.",
    "too_large": "The file is larger than TRACE's file size limit.",
    "outside_repository": "The file resolves outside the repository.",
    "binary": "The file is binary.",
    "repository_unreadable": "The repository directory cannot be read.",
    "no_repository_path": "The graph does not record the repository's directory.",
    "invalid_path": "The file path is invalid.",
}


class SourceService:
    def __init__(self, settings: Settings, graph_service: GraphService) -> None:
        self._settings = settings
        self._graphs = graph_service

    def excerpt(self, repository_id: str, file_path: str, start_line: int = 1, end_line: int | None = None) -> SourceExcerpt:
        graph = self._graphs.query(repository_id).graph  # graph_not_found when it is not in memory
        path = _normalize(file_path)
        file = graph.node(ids.file_id(path))
        if file is None or file.node_type is not NodeType.FILE:
            raise SourceFileNotFoundError(f"{file_path!r} is not a file of this repository's analysis.")
        if is_sensitive_file(path):
            raise SourceWithheldError(f"{path} usually holds credentials; TRACE does not return its contents.")
        last = end_line if end_line is not None else start_line + DEFAULT_SOURCE_LINES - 1
        if last < start_line:
            raise LineOutOfRangeError("end_line must not be before start_line.")
        redactor = Redactor()
        snippet = SourceReader(graph, self._settings.max_file_size_bytes, redactor).excerpt(
            path, start_line, last, MAX_SOURCE_LINES)
        if snippet == "line_out_of_range":
            raise LineOutOfRangeError(f"{path} has no line {start_line}.")
        if isinstance(snippet, str):
            message = _UNAVAILABLE.get(snippet, "The file cannot be read now.")
            raise SourceUnavailableError(message, details=[{"reason": snippet}])
        total = file.metadata.get("lines")
        total = total if isinstance(total, int) else None
        texts = list(snippet.lines)
        # A final line break leaves an empty piece after it, which the analysis does not count as a line.
        if total is not None and not snippet.changed_since_analysis:
            while texts and snippet.start_line + len(texts) - 1 > total and texts[-1] == "":
                texts.pop()
            if not texts:
                raise LineOutOfRangeError(f"{path} has no line {start_line}.")
        return SourceExcerpt(
            repository_id=repository_id,
            file_path=path,
            language=file.language,
            start_line=snippet.start_line,
            end_line=snippet.start_line + len(texts) - 1,
            total_lines=total,
            lines=[SourceLine(number=snippet.start_line + offset, text=text) for offset, text in enumerate(texts)],
            truncated=snippet.truncated,
            changed_since_analysis=snippet.changed_since_analysis,
            redactions=redactor.count,
        )


def _normalize(file_path: str) -> str:
    """Repository-relative and forward slashes, as the graph keys files (``.\\app\\x.py`` -> ``app/x.py``)."""
    path = file_path.strip().replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return posixpath.normpath(path) if path else path
