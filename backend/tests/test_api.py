from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app

TOP_LEVEL_KEYS = {
    "repository", "languages", "files", "dependencies", "relationships",
    "directories", "statistics", "skipped", "metadata",
    "symbols",  # Phase 2
}


def test_health(client: TestClient) -> None:
    response = client.get("/api/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "TRACE"


def test_analyze_returns_structured_analysis(client: TestClient, sample_repo: Path) -> None:
    response = client.post("/api/analyze", json={"path": str(sample_repo)})

    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == TOP_LEVEL_KEYS

    repository = body["repository"]
    assert repository["name"] == "sample"
    assert repository["path"] == str(sample_repo.resolve())
    # 18 text files; node_modules, .git, __pycache__, the PNG and the binary blob are excluded.
    assert repository["total_files"] == 18
    assert repository["source_files"] == 16  # everything except README.md and requirements.txt
    assert repository["total_lines"] == sum(file["lines"] for file in body["files"])
    assert repository["total_size_bytes"] == sum(file["size_bytes"] for file in body["files"])

    assert body["languages"]["Python"]["files"] == 7
    assert body["languages"]["Java"]["files"] == 2
    assert {"TypeScript", "JavaScript", "C", "CSS"} <= set(body["languages"])
    assert "Markdown" not in body["languages"]  # only source files are counted per language


def test_analyze_file_entries(client: TestClient, sample_repo: Path) -> None:
    body = client.post("/api/analyze", json={"path": str(sample_repo)}).json()
    files = {file["path"]: file for file in body["files"]}

    main = files["backend/app/main.py"]
    assert main == {
        "path": "backend/app/main.py",
        "name": "main.py",
        "extension": ".py",
        "language": "Python",
        "category": "programming",
        "is_source": True,
        "size_bytes": (sample_repo / "backend/app/main.py").stat().st_size,
        "lines": 5,
        "encoding": "utf-8",
        "imports": ["fastapi", "app.api"],
    }
    assert files["README.md"]["is_source"] is False
    assert list(files) == sorted(files)
    assert not any(path.startswith(("node_modules/", ".git/")) for path in files)


def test_analyze_relationships(client: TestClient, sample_repo: Path) -> None:
    body = client.post("/api/analyze", json={"path": str(sample_repo)}).json()
    # Phase 2 adds symbol edges to ``relationships``; the Phase 1 file edges are the ``imports`` ones.
    import_edges = [edge for edge in body["relationships"] if edge["type"] == "imports"]
    edges = {(edge["source"], edge["target"]) for edge in import_edges}

    # main.py -> routes.py -> services/auth.py -> database.py
    assert ("backend/app/main.py", "backend/app/api/routes.py") in edges
    assert ("backend/app/api/routes.py", "backend/app/services/auth.py") in edges
    assert ("backend/app/services/auth.py", "backend/app/database.py") in edges
    assert ("backend/app/api/routes.py", "backend/app/database.py") in edges
    assert ("frontend/src/index.ts", "frontend/src/app.tsx") in edges
    assert ("frontend/src/app.tsx", "frontend/src/utils/helpers.js") in edges
    assert ("frontend/styles/main.css", "frontend/styles/theme.css") in edges
    assert ("native/main.c", "native/util.h") in edges
    assert ("java/src/main/java/com/acme/App.java", "java/src/main/java/com/acme/service/Greeter.java") in edges
    assert all(edge["source_kind"] == edge["target_kind"] == "file" for edge in import_edges)
    assert body["statistics"]["relationships_by_type"]["imports"] == len(edges)
    assert body["statistics"]["relationship_count"] == len(body["relationships"])

    dependencies = {entry["file"]: entry for entry in body["dependencies"]}
    react = next(imp for imp in dependencies["frontend/src/index.ts"]["imports"] if imp["module"] == "react")
    assert react["resolution"] == "external" and react["resolved_paths"] == []

    most_imported = body["statistics"]["most_imported_files"][0]
    assert most_imported == {"path": "backend/app/database.py", "imported_by": 2, "imports": 0}


def test_analyze_directories_statistics_and_skipped(client: TestClient, sample_repo: Path) -> None:
    body = client.post("/api/analyze", json={"path": str(sample_repo)}).json()

    directories = {entry["path"]: entry for entry in body["directories"]}
    assert directories["."]["depth"] == 0
    assert directories["."]["file_count"] == 1  # README.md
    assert directories["."]["total_file_count"] == body["repository"]["total_files"]
    assert directories["backend/app"]["file_count"] == 3
    assert directories["backend/app"]["total_file_count"] == 7

    skipped = {entry["path"]: entry for entry in body["skipped"]}
    assert skipped["node_modules"]["reason"] == "ignored_directory"
    assert skipped[".git"]["reason"] == "ignored_directory"
    assert skipped["assets/logo.png"]["reason"] == "binary"
    assert skipped["data/blob.dat"]["reason"] == "binary"

    statistics = body["statistics"]
    assert statistics["largest_files"][0]["size_bytes"] >= statistics["largest_files"][-1]["size_bytes"]
    assert statistics["skipped_by_reason"]["ignored_directory"] == 3
    assert statistics["imports"]["total"] == sum(len(entry["imports"]) for entry in body["dependencies"])

    metadata = body["metadata"]
    assert metadata["schema_version"] == "2.0"  # Phase 2: relationships also hold symbol edges
    assert metadata["truncated"] is False


def test_analyze_with_extra_exclusions(client: TestClient, sample_repo: Path) -> None:
    body = client.post("/api/analyze", json={"path": str(sample_repo), "exclude": ["java", "*.md"]}).json()
    paths = {file["path"] for file in body["files"]}

    assert not any(path.startswith("java/") or path.endswith(".md") for path in paths)
    assert "backend/app/main.py" in paths


def test_relative_path_is_rejected(client: TestClient) -> None:
    response = client.post("/api/analyze", json={"path": "relative/repo"})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_path"


def test_nonexistent_path_returns_404(client: TestClient, tmp_path: Path) -> None:
    response = client.post("/api/analyze", json={"path": str(tmp_path / "does-not-exist")})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "path_not_found"


def test_file_path_is_rejected(client: TestClient, tmp_path: Path) -> None:
    file = tmp_path / "file.txt"
    file.write_text("x")
    response = client.post("/api/analyze", json={"path": str(file)})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "not_a_directory"


def test_path_traversal_is_rejected(client: TestClient, sample_repo: Path) -> None:
    response = client.post("/api/analyze", json={"path": f"{sample_repo}/../sample"})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_path"


def test_request_validation_errors(client: TestClient) -> None:
    for payload in ({}, {"path": ""}, {"path": "C:/x", "command": "rm -rf /"}, {"path": 42}):
        response = client.post("/api/analyze", json=payload)
        assert response.status_code == 422, payload
        assert response.json()["error"]["code"] == "validation_error"


def test_paths_outside_allowed_roots_are_forbidden(tmp_path: Path, sample_repo: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    settings = Settings(log_level="WARNING", allowed_hosts=("testserver",), allowed_roots=(allowed,))

    with TestClient(create_app(settings)) as client:
        response = client.post("/api/analyze", json={"path": str(sample_repo)})

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "path_not_allowed"


def test_untrusted_host_header_is_rejected(client: TestClient) -> None:
    response = client.get("/api/health", headers={"Host": "evil.example.com"})
    assert response.status_code == 400


def test_unknown_route_uses_error_envelope(client: TestClient) -> None:
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_openapi_documentation(client: TestClient) -> None:
    assert client.get("/docs").status_code == 200
    schema = client.get("/openapi.json").json()

    assert schema["info"]["title"].startswith("TRACE")
    assert "post" in schema["paths"]["/api/analyze"]
    assert "get" in schema["paths"]["/api/health"]
    assert {"AnalysisResult", "AnalyzeRequest", "FileInfo", "Relationship", "ErrorResponse"} <= set(
        schema["components"]["schemas"]
    )


def test_api_exposes_only_read_only_endpoints(client: TestClient) -> None:
    """Guard against accidentally adding command-execution or write endpoints."""
    schema = client.get("/openapi.json").json()
    operations = {(path, method) for path, methods in schema["paths"].items() for method in methods}
    graph_queries = {
        "/api/graph/statistics", "/api/graph/search", "/api/graph/path", "/api/graph/cycles", "/api/graph/orphans",
        "/api/graph/node/{node_id}", "/api/graph/impact/{node_id}", "/api/graph/document",
        *(f"/api/graph/node/{{node_id}}/{query}" for query in (
            "children", "parents", "callers", "callees", "dependencies", "dependents", "subclasses", "base-classes",
        )),
    }
    query_shortcuts = {
        f"/api/query/{name}"
        for name in ("symbol", "file", "search", "callers", "callees", "dependencies", "dependents", "path", "impact")
    }
    # Phase 3: POST /api/graph builds an in-memory graph; every graph query is a GET.
    # Phase 4: POST /api/query reads a stored graph (the body holds the structured query); its shortcuts are GETs.
    # Phase 5: POST /api/ai/ask answers a question (read-only queries only); GET /api/ai/health reports the provider.
    # Phase 6: chat conversations live in TRACE's memory. Their POSTs and DELETE change chat history only,
    # never a repository; messages are answered through the same read-only reasoning engine.
    # Phase 7: GET /api/source reads a bounded, redacted line range of an analyzed file (the source viewer).
    # Workspace graph views: GET /api/graph/document reads a stored graph (nothing is analyzed again).
    conversation = "/api/chat/conversations/{conversation_id}"
    chat = {
        ("/api/chat", "post"), ("/api/chat/conversations", "post"), (conversation, "get"), (conversation, "delete"),
        (conversation + "/messages", "get"), (conversation + "/messages", "post"), (conversation + "/clear", "post"),
    }
    assert operations == {
        ("/api/health", "get"), ("/api/analyze", "post"), ("/api/graph", "post"), ("/api/query", "post"),
        ("/api/ai/ask", "post"), ("/api/ai/health", "get"), *chat, ("/api/source", "get"),
        *((path, "get") for path in graph_queries | query_shortcuts),
    }
