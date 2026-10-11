"""Phase 3: the /api/graph endpoints."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from graph_support import GRAPH_REPO


@pytest.fixture
def repo(make_repo: Callable[..., Path]) -> Path:
    return make_repo(GRAPH_REPO)


@pytest.fixture
def graph(client: TestClient, repo: Path) -> dict[str, Any]:
    response = client.post("/api/graph", json={"path": str(repo)})
    assert response.status_code == 200, response.text
    return response.json()


def find(client: TestClient, repository_id: str, **params: Any) -> list[dict[str, Any]]:
    response = client.get("/api/graph/search", params={"repository_id": repository_id, **params})
    assert response.status_code == 200, response.text
    return response.json()["nodes"]


def node_id(client: TestClient, repository_id: str, qualified_name: str) -> str:
    (node,) = find(client, repository_id, qualified_name=qualified_name)
    return node["id"]


def test_build_graph(graph: dict[str, Any]) -> None:
    assert set(graph) == {"repository_id", "graph", "statistics", "metadata"}
    assert graph["repository_id"].startswith("repo_")
    assert set(graph["graph"]) == {"format_version", "repository_id", "nodes", "edges"}
    assert graph["statistics"]["total_nodes"] == len(graph["graph"]["nodes"])
    assert graph["statistics"]["total_edges"] == len(graph["graph"]["edges"])
    assert graph["metadata"]["truncated"] is False and graph["metadata"]["build_ms"] >= 0
    edge = next(e for e in graph["graph"]["edges"] if e["metadata"].get("target_name") == "external_function")
    assert edge["target_id"] is None and edge["resolved"] is False and edge["relationship_type"] == "calls"


def test_build_without_graph_body(client: TestClient, repo: Path) -> None:
    body = client.post("/api/graph", json={"path": str(repo), "include_graph": False}).json()
    assert body["graph"] is None and body["statistics"]["total_nodes"] > 0
    assert client.get("/api/graph/statistics", params={"repository_id": body["repository_id"]}).status_code == 200


def test_build_is_deterministic(client: TestClient, repo: Path) -> None:
    first = client.post("/api/graph", json={"path": str(repo)}).json()
    second = client.post("/api/graph", json={"path": str(repo)}).json()
    assert first["repository_id"] == second["repository_id"]
    assert first["graph"] == second["graph"]


def test_statistics_endpoint(client: TestClient, graph: dict[str, Any]) -> None:
    response = client.get("/api/graph/statistics", params={"repository_id": graph["repository_id"]})
    assert response.status_code == 200
    assert response.json() == graph["statistics"]


def test_node_endpoint(client: TestClient, graph: dict[str, Any]) -> None:
    repository_id = graph["repository_id"]
    identifier = node_id(client, repository_id, "AuthService.authenticate")
    body = client.get(f"/api/graph/node/{identifier}", params={"repository_id": repository_id}).json()
    assert body["qualified_name"] == "AuthService.authenticate"
    assert body["file_path"] == "app/services/auth.py" and body["start_line"] == 8


@pytest.mark.parametrize(
    ("query", "qualified_name", "expected"),
    [
        ("children", "AuthService", ["AuthService.authenticate", "AuthService.validate"]),
        ("parents", "AuthService", ["app/services/auth.py"]),
        ("callers", "AuthService.authenticate", ["handle_login"]),
        ("callees", "handle_login", ["AuthService", "AuthService.authenticate"]),
        ("dependents", "database_query", ["AuthService.authenticate"]),
        ("subclasses", "User", ["AdminUser"]),
        ("base-classes", "AdminUser", ["User"]),
    ],
)
def test_neighbor_endpoints(client: TestClient, graph: dict[str, Any], query: str, qualified_name: str,
                            expected: list[str]) -> None:
    repository_id = graph["repository_id"]
    identifier = node_id(client, repository_id, qualified_name)
    response = client.get(f"/api/graph/node/{identifier}/{query}", params={"repository_id": repository_id})
    assert response.status_code == 200, response.text
    body = response.json()
    assert [result["node"]["qualified_name"] for result in body["results"]] == expected
    assert body["node"]["id"] == identifier


def test_dependencies_endpoint_includes_external_modules(client: TestClient, graph: dict[str, Any]) -> None:
    repository_id = graph["repository_id"]
    identifier = node_id(client, repository_id, "app/services/auth.py")
    body = client.get(f"/api/graph/node/{identifier}/dependencies", params={"repository_id": repository_id}).json()
    external = [r["edge"]["metadata"]["target_name"] for r in body["results"] if r["node"] is None]
    assert "hashlib" in external


def test_path_endpoint(client: TestClient, graph: dict[str, Any]) -> None:
    repository_id = graph["repository_id"]
    params = {
        "repository_id": repository_id,
        "source_id": node_id(client, repository_id, "app/main.py"),
        "target_id": node_id(client, repository_id, "database_query"),
        "relationship_types": ["calls"],
    }
    body = client.get("/api/graph/path", params=params).json()
    assert body["found"] and body["length"] == 5
    assert body["description"].startswith("app/main.py -calls-> create_app -calls-> register_routes")
    limited = client.get("/api/graph/path", params={**params, "max_depth": 2}).json()
    assert not limited["found"] and limited["limit_reached"] == "max_depth"


def test_impact_endpoint(client: TestClient, graph: dict[str, Any]) -> None:
    repository_id = graph["repository_id"]
    identifier = node_id(client, repository_id, "database_query")
    body = client.get(f"/api/graph/impact/{identifier}", params={"repository_id": repository_id, "max_depth": 3}).json()
    assert [(item["node"]["qualified_name"], item["depth"]) for item in body["potential_impact"]] == [
        ("AuthService.authenticate", 1), ("handle_login", 2), ("register_routes", 3),
    ]
    assert body["limit_reached"] == "max_depth" and "Potential impact" in body["note"]


def test_cycles_and_orphans_endpoints(client: TestClient, graph: dict[str, Any]) -> None:
    repository_id = graph["repository_id"]
    cycles = client.get("/api/graph/cycles", params={"repository_id": repository_id, "kind": "imports"}).json()
    assert cycles["total"] == 1 and cycles["groups"][0]["size"] == 2
    orphans = client.get("/api/graph/orphans", params={"repository_id": repository_id}).json()
    assert {item["node"]["qualified_name"] for item in orphans["potentially_orphaned"]} == {
        "unused_helper", "User.save", "AdminUser", "lonely", "app/tools/orphan_tool.py",
    }


def test_document_endpoint_returns_the_stored_graph(client: TestClient, graph: dict[str, Any]) -> None:
    response = client.get("/api/graph/document", params={"repository_id": graph["repository_id"]})
    assert response.status_code == 200, response.text
    assert response.json() == graph["graph"]


def test_document_endpoint_filters_node_types(client: TestClient, graph: dict[str, Any]) -> None:
    params = {"repository_id": graph["repository_id"], "node_type": ["file", "class", "function", "method"]}
    document = client.get("/api/graph/document", params=params).json()
    kept = {node["id"] for node in document["nodes"]}
    assert {node["node_type"] for node in document["nodes"]} == {"file", "class", "function", "method"}
    assert kept == {node["id"] for node in graph["graph"]["nodes"]
                    if node["node_type"] in {"file", "class", "function", "method"}}
    assert document["edges"] and all(
        edge["source_id"] in kept and (edge["target_id"] is None or edge["target_id"] in kept)
        for edge in document["edges"])
    # External and unresolved edges of kept nodes stay (their target is outside the graph).
    assert any(edge["target_id"] is None for edge in document["edges"])
    expected = [edge for edge in graph["graph"]["edges"]
                if edge["source_id"] in kept and (edge["target_id"] is None or edge["target_id"] in kept)]
    assert document["edges"] == expected


def test_document_endpoint_errors(client: TestClient, graph: dict[str, Any]) -> None:
    missing = client.get("/api/graph/document", params={"repository_id": "repo_unknown"})
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "graph_not_found"
    invalid = client.get("/api/graph/document", params={"repository_id": graph["repository_id"], "node_type": "table"})
    assert invalid.status_code == 422 and invalid.json()["error"]["code"] == "validation_error"


def test_unknown_repository(client: TestClient) -> None:
    response = client.get("/api/graph/statistics", params={"repository_id": "repo_unknown"})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "graph_not_found"


def test_repository_id_is_required(client: TestClient) -> None:
    response = client.get("/api/graph/statistics")
    assert response.status_code == 422 and response.json()["error"]["code"] == "validation_error"


def test_unknown_node(client: TestClient, graph: dict[str, Any]) -> None:
    response = client.get("/api/graph/node/symbol_missing/callers", params={"repository_id": graph["repository_id"]})
    assert response.status_code == 404 and response.json()["error"]["code"] == "node_not_found"


@pytest.mark.parametrize(
    ("endpoint", "params"),
    [
        ("/api/graph/path", {"max_depth": 0}),
        ("/api/graph/path", {"max_depth": 51}),
        ("/api/graph/path", {"max_nodes": 0}),
        ("/api/graph/path", {"max_nodes": 10_000_000}),
        ("/api/graph/orphans", {"max_results": 0}),
        ("/api/graph/orphans", {"max_results": 1_000_000}),
        ("/api/graph/cycles", {"kind": "everything"}),
    ],
)
def test_limits_are_validated(client: TestClient, graph: dict[str, Any], endpoint: str, params: dict[str, Any]) -> None:
    base = {"repository_id": graph["repository_id"], "source_id": "x", "target_id": "y"}
    response = client.get(endpoint, params={**base, **params})
    assert response.status_code == 422, response.text


def test_search_requires_a_filter(client: TestClient, graph: dict[str, Any]) -> None:
    response = client.get("/api/graph/search", params={"repository_id": graph["repository_id"]})
    assert response.status_code == 400 and response.json()["error"]["code"] == "invalid_query"


def test_invalid_paths_are_rejected(client: TestClient) -> None:
    response = client.post("/api/graph", json={"path": "relative/path"})
    assert response.status_code == 400 and response.json()["error"]["code"] == "invalid_path"
    assert client.post("/api/graph", json={"path": "C:/x", "unexpected": 1}).status_code == 422


def test_repositories_are_isolated(client: TestClient, make_repo: Callable[..., Path]) -> None:
    first = client.post("/api/graph", json={"path": str(make_repo(GRAPH_REPO, name="first"))}).json()
    second = client.post("/api/graph", json={"path": str(make_repo({"other.py": "def solo():\n    return 1\n"}, name="second"))}).json()
    assert first["repository_id"] != second["repository_id"]

    assert find(client, second["repository_id"], name="solo")
    assert not find(client, second["repository_id"], name="create_app")  # first repository's symbol
    identifier = node_id(client, first["repository_id"], "create_app")
    response = client.get(f"/api/graph/node/{identifier}", params={"repository_id": second["repository_id"]})
    assert response.status_code == 404
    nodes = client.get("/api/graph/search", params={"repository_id": second["repository_id"], "node_type": "file"}).json()
    assert [node["repository_id"] for node in nodes["nodes"]] == [second["repository_id"]]


@pytest.fixture
def single_graph_client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings.model_copy(update={"max_graphs": 1}))) as test_client:
        yield test_client


def test_least_recently_used_graph_is_dropped(single_graph_client: TestClient, make_repo: Callable[..., Path]) -> None:
    client = single_graph_client
    first = client.post("/api/graph", json={"path": str(make_repo({"a.py": ""}, name="a")), "include_graph": False}).json()
    second = client.post("/api/graph", json={"path": str(make_repo({"b.py": ""}, name="b")), "include_graph": False}).json()
    assert client.get("/api/graph/statistics", params={"repository_id": first["repository_id"]}).status_code == 404
    assert client.get("/api/graph/statistics", params={"repository_id": second["repository_id"]}).status_code == 200
