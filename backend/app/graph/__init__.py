"""Phase 3 knowledge graph: build, index, query and serialize a repository graph.

Pipeline: ``AnalysisResult`` (Phase 1/2) -> ``GraphBuilder`` -> ``KnowledgeGraph``
-> ``GraphQueryService``. Nothing in this package reads source files.
"""

from __future__ import annotations

from app.graph.builder import GraphBuilder
from app.graph.knowledge_graph import KnowledgeGraph
from app.graph.query import GraphQueryService
from app.graph.serialization import deserialize, serialize
from app.graph.store import GraphStore

__all__ = ["GraphBuilder", "GraphQueryService", "GraphStore", "KnowledgeGraph", "deserialize", "serialize"]
