"""Phase 4: the /api/query endpoints, validation, errors, repository isolation and the query lifecycle."""

from __future__ import annotations

import gc
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from query_support import QUERY_REPO

ENVELOPE = {"query", "repository_id", "resolved_target", "resolved_source", "results", "total", "returned",
            "truncated", "limit_reached", "summary", "notes", "execution"}


@pytest.fixture
def repo(make_repo: Callable[..., Path]) -> Path:
    return make_repo(QUERY_REPO)


@pytest.fixture
def built(client: TestClient, repo: Path) -> dict[str, Any]:
    response = client.post("/api/graph", json={"path": str(repo), "include_graph": False})
    assert response.status_code == 200, response.text
    return response.json()


def post(client: TestClient, status: int = 200, **body: Any) -> dict[str, Any]:
    response = client.post("/api/query", json=body)
    assert response.status_code == status, response.text
    return response.json()


def result_names(body: dict[str, Any]) -> list[str]:
    return [item.get("qualified_name") or item.get("name") or item.get("path") for item in body["results"]]


def test_query_by_path(client: TestClient, repo: Path, built: dict[str, Any]) -> None:
    body = post(client, path=str(repo), query={"type": "FIND_SYMBOL", "target": "AuthService"})
    assert set(body) == ENVELOPE
    assert body["repository_id"] == built["repository_id"]
    assert body["query"]["type"] == "FIND_SYMBOL" and body["query"]["target"] == "AuthService"
    assert (body["total"], body["returned"], body["truncated"]) == (1, 1, False)
    (item,) = body["results"]
    assert item["kind"] == "symbol" and item["node_type"] == "class"
    assert (item["match_type"], item["match_score"], item["matched_field"]) == ("exact_qualified_name", 1.0, "qualified_name")
    assert body["execution"]["duration_ms"] >= 0 and body["execution"]["cached"] is False


def test_query_by_repository_id_and_query_type_alias(client: TestClient, built: dict[str, Any]) -> None:
    body = post(client, repository_id=built["repository_id"],
                query={"query_type": "find_callers", "target": "AuthService.authenticate"})
    assert body["query"]["type"] == "FIND_CALLERS" and result_names(body) == ["handle_login"]
    assert body["resolved_target"]["node"]["qualified_name"] == "AuthService.authenticate"
    assert body["results"][0]["source"]["name"] == "handle_login" and body["results"][0]["depth"] == 1
    inside = post(client, query={"type": "FIND_CALLERS", "target": "authenticate", "repository_id": built["repository_id"]})
    assert result_names(inside) == ["handle_login"]


def test_every_query_type_returns_the_envelope(client: TestClient, built: dict[str, Any]) -> None:
    queries = [
        {"type": "FIND_SYMBOL", "target": "authenticate"}, {"type": "FIND_FILE", "target": "auth.py"},
        {"type": "FIND_CLASS"}, {"type": "FIND_FUNCTION", "target": "connect"}, {"type": "FIND_METHOD", "target": "check"},
        {"type": "FIND_REFERENCES", "target": "User"}, {"type": "FIND_CALLERS", "target": "connect"},
        {"type": "FIND_CALLEES", "target": "handle_login"}, {"type": "FIND_DEPENDENCIES", "target": "routes.py"},
        {"type": "FIND_DEPENDENTS", "target": "models.py"}, {"type": "FIND_CHILDREN", "target": "User"},
        {"type": "FIND_PARENTS", "target": "User"}, {"type": "FIND_SUBCLASSES", "target": "User"},
        {"type": "FIND_BASE_CLASSES", "target": "AdminUser"},
        {"type": "FIND_PATH", "source": "main.py", "target": "database.py"}, {"type": "FIND_IMPACT", "target": "User"},
        {"type": "FIND_CYCLES"}, {"type": "FIND_ORPHANS"}, {"type": "FIND_UNRESOLVED"},
        {"type": "SEARCH_CODE", "target": "password"}, {"type": "SEARCH_FILES", "target": "auth"},
        {"type": "SEARCH_SYMBOLS", "target": "auth"},
    ]
    kinds = set()
    for query in queries:
        body = post(client, repository_id=built["repository_id"], query=query)
        assert set(body) == ENVELOPE, query
        assert body["total"] >= body["returned"] == len(body["results"]) > 0, query
        kinds |= {item["kind"] for item in body["results"]}
    assert kinds == {"symbol", "file", "relationship", "path", "impact", "cycle", "orphan", "code"}


@pytest.mark.parametrize(
    ("query", "status", "code"),
    [
        ({"type": "FIND_EVERYTHING", "target": "x"}, 422, "validation_error"),
        ({"target": "x"}, 422, "validation_error"),
        ({"type": "FIND_CALLERS"}, 400, "missing_target"),
        ({"type": "FIND_PATH", "target": "database.py"}, 400, "missing_target"),
        ({"type": "FIND_CALLERS", "target": "x", "max_depth": 51}, 422, "validation_error"),
        ({"type": "FIND_CALLERS", "target": "x", "max_results": 1001}, 422, "validation_error"),
        ({"type": "FIND_CALLERS", "target": "x", "max_nodes": 0}, 422, "validation_error"),
        ({"type": "FIND_CALLERS", "target": "x", "unknown": 1}, 422, "validation_error"),
        ({"type": "FIND_CALLERS", "target": "x" * 1025}, 422, "validation_error"),
        ({"type": "FIND_CALLERS", "target": "bad\u0000id"}, 422, "validation_error"),
        ({"type": "FIND_CALLERS", "target": "symbol_0123456789abcdef"}, 404, "node_not_found"),
        ({"type": "FIND_CALLERS", "target": "nothing_like_this"}, 404, "target_not_found"),
        ({"type": "FIND_CALLERS", "target": "save"}, 400, "ambiguous_target"),
        ({"type": "FIND_SUBCLASSES", "target": "connect"}, 400, "invalid_target"),
        ({"type": "FIND_CLASS", "language": "Klingon"}, 400, "invalid_filter"),
        ({"type": "FIND_CLASS", "filters": {"directory": "../outside"}}, 400, "invalid_filter"),
        ({"type": "FIND_CYCLES", "target": "x"}, 400, "invalid_query"),
    ],
)
def test_query_errors(client: TestClient, built: dict[str, Any], query: dict[str, Any], status: int, code: str) -> None:
    body = post(client, status, repository_id=built["repository_id"], query=query)
    assert body["error"]["code"] == code
    assert "Traceback" not in str(body) and "File \"" not in str(body)  # no stack traces


def test_ambiguity_and_suggestions_are_in_details(client: TestClient, built: dict[str, Any]) -> None:
    ambiguous = post(client, 400, repository_id=built["repository_id"], query={"type": "FIND_CALLERS", "target": "save"})
    assert [entry["qualified_name"] for entry in ambiguous["error"]["details"]] == ["User.save", "SuperAdmin.save"]
    missing = post(client, 404, repository_id=built["repository_id"], query={"type": "FIND_CALLERS", "target": "authentic"})
    assert missing["error"]["details"][0]["qualified_name"] == "AuthService.authenticate"


def test_malformed_requests(client: TestClient, built: dict[str, Any]) -> None:
    response = client.post("/api/query", content=b"{not json", headers={"Content-Type": "application/json"})
    assert response.status_code == 422 and response.json()["error"]["code"] == "validation_error"
    assert client.post("/api/query", json={"repository_id": built["repository_id"]}).status_code == 422
    assert client.post("/api/query", json=["FIND_SYMBOL"]).status_code == 422


def test_repository_errors(client: TestClient, repo: Path, built: dict[str, Any], make_repo: Callable[..., Path]) -> None:
    query = {"type": "FIND_SYMBOL", "target": "x"}
    assert post(client, 400, query=query)["error"]["code"] == "invalid_query"  # no repository given
    assert post(client, 404, repository_id="repo_unknown", query=query)["error"]["code"] == "graph_not_found"
    assert post(client, 400, path="relative/path", query=query)["error"]["code"] == "invalid_path"
    assert post(client, 404, path=str(repo / "missing"), query=query)["error"]["code"] == "path_not_found"
    never_built = make_repo({"x.py": ""}, name="never_built")
    error = post(client, 404, path=str(never_built), query=query)["error"]
    assert error["code"] == "graph_not_found" and "POST /api/graph" in error["message"]
    conflict = post(client, 400, path=str(never_built), repository_id=built["repository_id"], query=query)
    assert conflict["error"]["code"] == "invalid_query"


def test_get_endpoints_match_post(client: TestClient, built: dict[str, Any]) -> None:
    repository_id = built["repository_id"]
    cases = [
        ("symbol", {"target": "AuthService"}, {"type": "FIND_SYMBOL", "target": "AuthService"}),
        ("file", {"target": "services/auth.py"}, {"type": "FIND_FILE", "target": "services/auth.py"}),
        ("search", {"text": "auth"}, {"type": "SEARCH_SYMBOLS", "target": "auth"}),
        ("search", {"text": "cycle", "scope": "files"}, {"type": "SEARCH_FILES", "target": "cycle"}),
        ("search", {"text": "mystery_call", "scope": "code", "context_lines": 0},
         {"type": "SEARCH_CODE", "target": "mystery_call", "options": {"context_lines": 0}}),
        ("callers", {"target": "connect", "max_depth": 3}, {"type": "FIND_CALLERS", "target": "connect", "max_depth": 3}),
        ("callees", {"target": "authenticate", "include_external": "false"},
         {"type": "FIND_CALLEES", "target": "authenticate", "include_external": False}),
        ("dependencies", {"target": "routes.py", "relationship_type": "imports"},
         {"type": "FIND_DEPENDENCIES", "target": "routes.py", "relationship_type": ["imports"]}),
        ("dependents", {"target": "database.py", "node_type": "file"},
         {"type": "FIND_DEPENDENTS", "target": "database.py", "node_type": ["file"]}),
        ("path", {"source": "create_app", "target": "connect", "relationship_type": "calls"},
         {"type": "FIND_PATH", "source": "create_app", "target": "connect", "relationship_type": "calls"}),
        ("impact", {"target": "query_user", "max_depth": 2}, {"type": "FIND_IMPACT", "target": "query_user", "max_depth": 2}),
    ]
    for endpoint, params, query in cases:
        response = client.get(f"/api/query/{endpoint}", params={"repository_id": repository_id, **params})
        assert response.status_code == 200, (endpoint, response.text)
        via_get = response.json()
        via_post = post(client, repository_id=repository_id, query=query)
        assert via_get["results"] == via_post["results"], endpoint
        assert via_get["query"] == via_post["query"], endpoint


def test_get_endpoints_validate(client: TestClient, built: dict[str, Any], repo: Path) -> None:
    repository_id = built["repository_id"]
    assert client.get("/api/query/callers", params={"repository_id": repository_id}).status_code == 422  # no target
    assert client.get("/api/query/callers", params={"repository_id": repository_id, "target": "x",
                                                    "max_depth": 99}).status_code == 422
    control = client.get("/api/query/callers", params={"repository_id": repository_id, "target": "a\u0001b"})
    assert control.status_code == 422 and control.json()["error"]["code"] == "validation_error"
    assert client.get("/api/query/search", params={"repository_id": repository_id, "text": "x",
                                                   "scope": "everything"}).status_code == 422
    by_path = client.get("/api/query/callers", params={"path": str(repo), "target": "authenticate"})
    assert by_path.status_code == 200 and by_path.json()["total"] == 1


def test_repositories_are_isolated(client: TestClient, make_repo: Callable[..., Path]) -> None:
    first = client.post("/api/graph", json={"path": str(make_repo(QUERY_REPO, name="first")), "include_graph": False}).json()
    second_root = make_repo({"solo.py": "def solo():\n    return connect()\n"}, name="second")
    second = client.post("/api/graph", json={"path": str(second_root), "include_graph": False}).json()
    assert first["repository_id"] != second["repository_id"]

    connect = post(client, repository_id=first["repository_id"], query={"type": "FIND_SYMBOL", "target": "connect"})
    node_id = connect["results"][0]["node_id"]
    # The other repository's node id, name and files are unknown here.
    assert post(client, 404, repository_id=second["repository_id"],
                query={"type": "FIND_CALLERS", "target": node_id})["error"]["code"] == "node_not_found"
    assert post(client, repository_id=second["repository_id"], query={"type": "FIND_SYMBOL", "target": "connect"})["total"] == 0
    code = post(client, repository_id=second["repository_id"], query={"type": "SEARCH_CODE", "target": "password"})
    assert code["total"] == 0 and code["summary"]["files_considered"] == 1
    mixed = post(client, 400, repository_id=second["repository_id"],
                 query={"type": "FIND_SYMBOL", "target": "solo", "repository_id": first["repository_id"]})
    assert mixed["error"]["code"] == "invalid_query"


def test_identical_queries_are_cached(client: TestClient, built: dict[str, Any]) -> None:
    query = {"type": "FIND_DEPENDENTS", "target": "database.py"}
    first = post(client, repository_id=built["repository_id"], query=query)
    second = post(client, repository_id=built["repository_id"], query=query)
    assert (first["execution"]["cached"], second["execution"]["cached"]) == (False, True)
    assert first["results"] == second["results"]
    # Every parameter is part of the cache key.
    other = post(client, repository_id=built["repository_id"], query={**query, "max_depth": 1})
    assert other["execution"]["cached"] is False and other["total"] == 1


def test_rebuilt_graphs_are_queried_fresh(client: TestClient, repo: Path, built: dict[str, Any]) -> None:
    query = {"type": "FIND_SYMBOL", "target": "brand_new"}
    assert post(client, repository_id=built["repository_id"], query=query)["total"] == 0
    (repo / "backend" / "extra.py").write_text("def brand_new():\n    return 1\n", encoding="utf-8")
    rebuilt = client.post("/api/graph", json={"path": str(repo), "include_graph": False}).json()
    assert rebuilt["repository_id"] == built["repository_id"]
    fresh = post(client, repository_id=built["repository_id"], query=query)
    assert fresh["total"] == 1 and fresh["execution"]["cached"] is False


@pytest.fixture
def single_graph_client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings.model_copy(update={"max_graphs": 1}))) as test_client:
        yield test_client


def test_dropped_graphs_take_their_query_state(single_graph_client: TestClient, make_repo: Callable[..., Path]) -> None:
    client = single_graph_client
    service = client.app.state.query_service
    first = client.post("/api/graph", json={"path": str(make_repo({"a.py": "def a():\n    return 1\n"}, name="a")),
                                            "include_graph": False}).json()
    post(client, repository_id=first["repository_id"], query={"type": "FIND_SYMBOL", "target": "a"})
    assert service.cached_graphs() == 1
    client.post("/api/graph", json={"path": str(make_repo({"b.py": ""}, name="b")), "include_graph": False})
    gc.collect()
    assert service.cached_graphs() == 0  # the dropped graph's index and cache went with it
    error = post(client, 404, repository_id=first["repository_id"], query={"type": "FIND_SYMBOL", "target": "a"})
    assert error["error"]["code"] == "graph_not_found"


def test_openapi_documents_the_query_contract(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    components = schema["components"]["schemas"]
    assert {"Query", "QueryRequest", "QueryResponse", "QueryFilters", "QueryOptions", "SymbolResult", "FileResult",
            "RelationshipResult", "FoundPath", "ImpactedNode", "CycleResult", "OrphanResult", "CodeMatch"} <= set(components)
    # Phase 3's schema names are unchanged: no Phase 4 model shares a name with them.
    assert {"PathResult", "ImpactResult", "NeighborResult", "GraphStatistics"} <= set(components)
    assert not any("__" in name for name in components)
    assert set(components["QueryType"]["enum"]) >= {"FIND_SYMBOL", "FIND_CALLERS", "FIND_PATH", "SEARCH_CODE"}
    assert "post" in schema["paths"]["/api/query"]


def test_cache_is_least_recently_used() -> None:
    from app.query.cache import QueryCache

    cache = QueryCache(capacity=2)
    first, second, third = (object() for _ in range(3))
    cache.put("a", first)  # type: ignore[arg-type]
    cache.put("b", second)  # type: ignore[arg-type]
    assert cache.get("a") is first  # "a" is now the most recently used
    cache.put("c", third)  # type: ignore[arg-type]
    assert (cache.get("a"), cache.get("b"), cache.get("c"), len(cache)) == (first, None, third, 2)


def test_equivalent_queries_share_one_cache_entry(client: TestClient, built: dict[str, Any]) -> None:
    repository_id = built["repository_id"]
    first = post(client, repository_id=repository_id,
                 query={"type": "FIND_CLASS", "language": "python", "filters": {"directory": "./backend/"}})
    second = post(client, repository_id=repository_id,
                  query={"type": "find_class", "language": ["Python"], "filters": {"directory": "backend"}})
    assert first["execution"]["cached"] is False and second["execution"]["cached"] is True
    assert first["query"] == second["query"] and second["query"]["filters"]["directory"] == "backend"
