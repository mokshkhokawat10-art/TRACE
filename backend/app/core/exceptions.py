"""Domain exceptions.

Each exception has a stable machine-readable ``code`` and an HTTP status, so the
API layer can turn any of them into a consistent error response without
knowing about individual exception types.
"""

from __future__ import annotations

from typing import Any


class TraceError(Exception):
    """Base class for all expected TRACE errors.

    ``details`` is optional structured context for the client, such as the candidates
    of an ambiguous query target. It must never contain file contents.
    """

    code: str = "trace_error"
    status_code: int = 500

    def __init__(self, message: str, details: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


class InvalidPathError(TraceError):
    code = "invalid_path"
    status_code = 400


class PathNotFoundError(TraceError):
    code = "path_not_found"
    status_code = 404


class NotADirectoryPathError(TraceError):
    code = "not_a_directory"
    status_code = 400


class PathAccessDeniedError(TraceError):
    code = "permission_denied"
    status_code = 403


class PathNotAllowedError(TraceError):
    code = "path_not_allowed"
    status_code = 403


class GraphNotFoundError(TraceError):
    code = "graph_not_found"
    status_code = 404


class NodeNotFoundError(TraceError):
    code = "node_not_found"
    status_code = 404


class InvalidGraphError(TraceError):
    """A serialized graph is malformed or internally inconsistent."""

    code = "invalid_graph"
    status_code = 400


class InvalidQueryError(TraceError):
    """A graph query has invalid arguments, such as a traversal limit out of range."""

    code = "invalid_query"
    status_code = 400


# -- Phase 4 query engine ------------------------------------------------------------------


class MissingTargetError(InvalidQueryError):
    """The query type needs a target (or source) that was not given."""

    code = "missing_target"


class InvalidFilterError(InvalidQueryError):
    """A filter or option does not apply to the query type, or has an invalid value."""

    code = "invalid_filter"


class InvalidTargetError(InvalidQueryError):
    """The target exists but is the wrong kind of node for the query (e.g. subclasses of a function)."""

    code = "invalid_target"


class AmbiguousTargetError(InvalidQueryError):
    """The target names several nodes equally well. ``details`` lists the candidates."""

    code = "ambiguous_target"


class TargetNotFoundError(NodeNotFoundError):
    """No node matches the target. ``details`` lists close partial matches, if any."""

    code = "target_not_found"


# -- Phase 7 source excerpts ---------------------------------------------------------------


class SourceFileNotFoundError(NodeNotFoundError):
    """The path is not a file of the repository's analysis."""

    code = "file_not_found"


class SourceWithheldError(TraceError):
    """The file usually holds credentials (``.env``, keys...): TRACE never returns its contents."""

    code = "source_withheld"
    status_code = 403


class SourceUnavailableError(TraceError):
    """The analyzed file cannot be read now (gone, moved, binary, too large, a link...)."""

    code = "source_unavailable"
    status_code = 422


class LineOutOfRangeError(InvalidQueryError):
    code = "line_out_of_range"
