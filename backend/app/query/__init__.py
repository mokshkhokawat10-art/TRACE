"""Phase 4 query engine: deterministic, structured questions over a repository's knowledge graph.

    Repository Analyzer -> Code Intelligence -> Knowledge Graph -> Query Engine -> AI reasoning (app.ai)

No language model is involved: a ``Query`` names its type, target and filters explicitly, and
every answer comes from the graph (or, for SEARCH_CODE, from reading the analyzed files' text).
"""

from __future__ import annotations

from app.query.cache import GraphQueryState
from app.query.engine import QueryEngine
from app.query.models import Query, QueryRequest, QueryResponse, QueryType

__all__ = ["GraphQueryState", "Query", "QueryEngine", "QueryRequest", "QueryResponse", "QueryType"]
