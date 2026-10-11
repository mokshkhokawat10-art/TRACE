"""Phase 3: graph -> serialize -> deserialize is lossless and validated."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from app.core.exceptions import InvalidGraphError
from app.graph import deserialize, serialize
from app.graph.knowledge_graph import KnowledgeGraph
from app.graph.query import GraphQueryService
from app.models.enums import CycleKind, NodeType
from app.services.graph_service import GraphService
from graph_support import GRAPH_REPO, by_qualified_name


@pytest.fixture
def graph(make_repo: Callable[..., Path], graph_service: GraphService) -> KnowledgeGraph:
    return graph_service.build(str(make_repo(GRAPH_REPO))).graph


@pytest.fixture
def document(graph: KnowledgeGraph) -> dict[str, Any]:
    return serialize(graph)


def test_serialize_is_json(document: dict[str, Any], graph: KnowledgeGraph) -> None:
    assert set(document) == {"format_version", "repository_id", "nodes", "edges"}
    assert len(document["nodes"]) == graph.node_count and len(document["edges"]) == graph.edge_count
    assert json.loads(json.dumps(document)) == document


def test_serialize_preserves_everything(document: dict[str, Any], graph: KnowledgeGraph) -> None:
    node = next(n for n in document["nodes"] if n["qualified_name"] == "AuthService.authenticate")
    assert node["node_type"] == "method" and node["file_path"] == "app/services/auth.py"
    assert (node["start_line"], node["end_line"], node["start_column"]) == (8, 11, 4)
    assert node["metadata"]["parameters"][1]["name"] == "username"
    unresolved = next(e for e in document["edges"] if e["metadata"].get("target_name") == "external_function")
    assert unresolved["target_id"] is None and unresolved["resolved"] is False
    assert unresolved["resolution"] == "unresolved"


def test_round_trip_is_equivalent(document: dict[str, Any], graph: KnowledgeGraph) -> None:
    restored = deserialize(json.loads(json.dumps(document)))
    assert restored == graph
    assert serialize(restored) == document


def test_round_trip_keeps_indexes_and_queries(document: dict[str, Any], graph: KnowledgeGraph) -> None:
    restored = deserialize(document)
    before, after = GraphQueryService(graph), GraphQueryService(restored)
    auth = by_qualified_name(restored, "AuthService")
    assert after.get_children(auth.id) == before.get_children(auth.id)
    assert restored.nodes_of_type(NodeType.CLASS) == graph.nodes_of_type(NodeType.CLASS)
    assert after.get_statistics() == before.get_statistics()
    assert after.find_cycles(CycleKind.FILES) == before.find_cycles(CycleKind.FILES)


def test_graphs_differ_when_content_differs(document: dict[str, Any], graph: KnowledgeGraph) -> None:
    changed = copy.deepcopy(document)
    changed["nodes"][-1]["metadata"]["extra"] = 1
    assert deserialize(changed) != graph


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda d: d.pop("nodes"), "validation error"),
        (lambda d: d["nodes"].append(dict(d["nodes"][1])), "Duplicate node"),
        (lambda d: d["edges"][0].update(target_id="missing"), "unknown node"),
        (lambda d: d["nodes"][1].update(repository_id="repo_other"), "belongs to repository"),
        (lambda d: d.update(format_version="99"), "Unsupported graph format"),
        (lambda d: d["edges"][0].update(relationship_type="teleports"), "validation error"),
    ],
)
def test_invalid_documents_are_rejected(document: dict[str, Any], mutate: Callable[[dict], Any], message: str) -> None:
    broken = copy.deepcopy(document)
    mutate(broken)
    with pytest.raises(InvalidGraphError, match=message):
        deserialize(broken)
