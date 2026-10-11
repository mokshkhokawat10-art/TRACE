"""Query engine endpoints (Phase 4).

``POST /api/query`` is the canonical endpoint: it takes any structured ``Query``. The ``GET``
endpoints are shortcuts for the most common questions. Every route only builds a ``Query`` and
hands it to ``QueryService``, so there is exactly one implementation of each query. All of them
read the stored graph; none analyzes, builds, writes or executes anything.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from fastapi import Query as Param
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from app.api.dependencies import get_query_service
from app.api.errors import QUERY_ERROR_RESPONSES
from app.models.enums import EdgeType, NodeType
from app.query import limits
from app.query.models import Query, QueryRequest, QueryResponse, QueryType
from app.services.query_service import QueryService

router = APIRouter(prefix="/query", tags=["query"])

RepositoryId = Annotated[str | None, Param(max_length=limits.MAX_REPOSITORY_ID_LENGTH,
                                           description="The repository_id returned by POST /api/graph.")]
RepositoryPath = Annotated[str | None, Param(max_length=4096, description="Alternative to repository_id: the repository's path.")]
Target = Annotated[str, Param(min_length=1, max_length=limits.MAX_TARGET_LENGTH,
                              description="A node id, qualified name, name or repository-relative path.")]
MaxResults = Annotated[int | None, Param(ge=1, le=limits.MAX_RESULTS)]
MaxDepth = Annotated[int | None, Param(ge=1, le=limits.MAX_DEPTH)]
MaxNodes = Annotated[int, Param(ge=1, le=limits.MAX_NODES)]
NodeTypes = Annotated[list[NodeType] | None, Param(description="Only return these node types (repeatable).")]
EdgeTypes = Annotated[list[EdgeType] | None, Param(description="Only follow these relationships (repeatable).")]
Languages = Annotated[list[str] | None, Param(description="Only return nodes in these languages (repeatable).")]
FilePath = Annotated[str | None, Param(max_length=limits.MAX_FILTER_LENGTH, description="Only return nodes in this file.")]
Directory = Annotated[str | None, Param(max_length=limits.MAX_FILTER_LENGTH, description="Only return nodes in this directory.")]


class Repository:
    """Which repository a GET query runs against: ``repository_id`` or ``path``."""

    def __init__(self, repository_id: RepositoryId = None, path: RepositoryPath = None) -> None:
        self.repository_id = repository_id
        self.path = path


class Filters:
    """Result filters shared by the GET shortcuts."""

    def __init__(self, node_type: NodeTypes = None, language: Languages = None, file_path: FilePath = None,
                 directory: Directory = None) -> None:
        self.fields: dict[str, Any] = {"node_type": node_type, "language": language, "file_path": file_path,
                                       "filters": {"directory": directory} if directory else None}


def _run(service: QueryService, repository: Repository, **fields: Any) -> QueryResponse:
    """Build the query (as POST /api/query would) and run it."""
    try:
        query = Query.model_validate({name: value for name, value in fields.items() if value is not None})
    except ValidationError as exc:
        raise RequestValidationError(exc.errors(include_url=False, include_context=False)) from None
    return service.execute(query, path=repository.path, repository_id=repository.repository_id)


Service = Annotated[QueryService, Depends(get_query_service)]
RepositoryParams = Annotated[Repository, Depends()]
FilterParams = Annotated[Filters, Depends()]


@router.post("", response_model=QueryResponse, responses=QUERY_ERROR_RESPONSES, summary="Run a structured query")
def run_query(request: QueryRequest, service: Service) -> QueryResponse:
    """Run one deterministic query against a repository's knowledge graph (no AI, no execution).

    Give the repository by ``path`` or ``repository_id``; its graph must have been built with
    ``POST /api/graph``. The response always has the same envelope: the normalized ``query``, how its
    target was resolved, typed ``results``, ``total``/``returned``/``truncated``, ``limit_reached``,
    a per-type ``summary``, ``notes`` and ``execution``.
    """
    return service.run(request)


@router.get("/symbol", response_model=QueryResponse, responses=QUERY_ERROR_RESPONSES, summary="Find a symbol (exact)")
def find_symbol(service: Service, repository: RepositoryParams, filters: FilterParams,
                target: Annotated[str | None, Param(max_length=limits.MAX_TARGET_LENGTH)] = None,
                max_results: MaxResults = None) -> QueryResponse:
    """FIND_SYMBOL: exact name or qualified name, any case, or a qualified-name suffix."""
    return _run(service, repository, type=QueryType.FIND_SYMBOL, target=target, max_results=max_results, **filters.fields)


@router.get("/file", response_model=QueryResponse, responses=QUERY_ERROR_RESPONSES, summary="Find a file (exact)")
def find_file(service: Service, repository: RepositoryParams, filters: FilterParams,
              target: Annotated[str | None, Param(max_length=limits.MAX_TARGET_LENGTH)] = None,
              max_results: MaxResults = None) -> QueryResponse:
    """FIND_FILE: exact path, path suffix ('services/auth.py'), file name, or file name without extension."""
    return _run(service, repository, type=QueryType.FIND_FILE, target=target, max_results=max_results, **filters.fields)


@router.get("/search", response_model=QueryResponse, responses=QUERY_ERROR_RESPONSES,
            summary="Ranked symbol or file search, or source text search")
def search(
    service: Service, repository: RepositoryParams, filters: FilterParams,
    text: Annotated[str, Param(min_length=1, max_length=limits.MAX_TARGET_LENGTH)],
    scope: Literal["symbols", "files", "code"] = "symbols",
    case_sensitive: bool = False,
    exact: bool = False,
    whole_word: bool = False,
    context_lines: Annotated[int, Param(ge=0, le=limits.MAX_CONTEXT_LINES)] = limits.DEFAULT_CONTEXT_LINES,
    max_results: MaxResults = None,
) -> QueryResponse:
    """SEARCH_SYMBOLS, SEARCH_FILES or SEARCH_CODE, chosen by ``scope``."""
    query_type = {"symbols": QueryType.SEARCH_SYMBOLS, "files": QueryType.SEARCH_FILES, "code": QueryType.SEARCH_CODE}[scope]
    options = {"case_sensitive": case_sensitive, "exact": exact, "whole_word": whole_word, "context_lines": context_lines}
    return _run(service, repository, type=query_type, target=text, max_results=max_results, options=options,
                **filters.fields)


def _relationship_route(query_type: QueryType, summary: str, doc: str) -> None:
    def endpoint(service: Service, repository: RepositoryParams, filters: FilterParams, target: Target,
                 relationship_type: EdgeTypes = None, max_depth: MaxDepth = None, max_results: MaxResults = None,
                 max_nodes: MaxNodes = limits.DEFAULT_MAX_NODES, include_external: bool = True,
                 include_unresolved: bool = True) -> QueryResponse:
        return _run(service, repository, type=query_type, target=target, relationship_type=relationship_type,
                    max_depth=max_depth, max_results=max_results, max_nodes=max_nodes,
                    include_external=include_external, include_unresolved=include_unresolved, **filters.fields)

    endpoint.__doc__ = doc
    endpoint.__name__ = query_type.value.lower()
    path = "/" + query_type.value.removeprefix("FIND_").lower()
    router.add_api_route(path, endpoint, methods=["GET"], response_model=QueryResponse,
                         responses=QUERY_ERROR_RESPONSES, summary=summary)


_relationship_route(QueryType.FIND_CALLERS, "What calls a symbol",
                    "FIND_CALLERS: direct callers by default; max_depth > 1 adds callers of callers.")
_relationship_route(QueryType.FIND_CALLEES, "What a symbol calls",
                    "FIND_CALLEES: includes external and unresolved calls (node null, name as written).")
_relationship_route(QueryType.FIND_DEPENDENCIES, "What a file or symbol depends on",
                    "FIND_DEPENDENCIES: files follow imports and depends_on; symbols follow calls, inheritance, "
                    "references and uses. Default depth 3.")
_relationship_route(QueryType.FIND_DEPENDENTS, "What depends on a file or symbol",
                    "FIND_DEPENDENTS: direct and indirect dependents with their depth and path. Default depth 3.")


@router.get("/path", response_model=QueryResponse, responses=QUERY_ERROR_RESPONSES,
            summary="Shortest relationship path between two nodes")
def path(
    service: Service, repository: RepositoryParams, source: Target, target: Target,
    relationship_type: EdgeTypes = None, max_depth: MaxDepth = None, max_nodes: MaxNodes = limits.DEFAULT_MAX_NODES,
    max_results: MaxResults = None,
) -> QueryResponse:
    """FIND_PATH: the shortest path along edge direction; max_results > 1 adds other paths of the same length."""
    return _run(service, repository, type=QueryType.FIND_PATH, source=source, target=target,
                relationship_type=relationship_type, max_depth=max_depth, max_nodes=max_nodes, max_results=max_results)


@router.get("/impact", response_model=QueryResponse, responses=QUERY_ERROR_RESPONSES,
            summary="Potential impact of changing a node")
def impact(
    service: Service, repository: RepositoryParams, filters: FilterParams, target: Target,
    max_depth: MaxDepth = None, max_nodes: MaxNodes = limits.DEFAULT_MAX_NODES, max_results: MaxResults = None,
    include_members: bool = True,
) -> QueryResponse:
    """FIND_IMPACT: POTENTIAL impact (static dependents, directly or transitively), never a runtime guarantee."""
    return _run(service, repository, type=QueryType.FIND_IMPACT, target=target, max_depth=max_depth,
                max_nodes=max_nodes, max_results=max_results, options={"include_members": include_members},
                **filters.fields)
