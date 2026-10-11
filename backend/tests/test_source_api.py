"""Phase 7: GET /api/source, the read-only source excerpts behind the frontend's source viewer."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.services.source_service import MAX_SOURCE_LINES

TOKEN = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"

SOURCE_REPO = {
    "app/__init__.py": "",
    "app/auth.py": (
        "import hashlib\n"
        "\n"
        "\n"
        "class AuthService:\n"
        "    def authenticate(self, user):\n"
        "        return hashlib.sha256(user.encode()).hexdigest()\n"
    ),
    "app/settings.py": f'GITHUB_TOKEN = "{TOKEN}"\nDEBUG = True\n',
    "app/long.py": "".join(f"value_{index} = {index}\n" for index in range(1, 1001)),
    "secrets.json": '{"password": "hunter2"}\n',
}


@pytest.fixture
def repository_id(client: TestClient, make_repo: Callable[..., Path]) -> str:
    response = client.post("/api/graph", json={"path": str(make_repo(SOURCE_REPO)), "include_graph": False})
    assert response.status_code == 200, response.text
    return response.json()["repository_id"]


def get_source(client: TestClient, repository_id: str, **params: Any) -> Any:
    return client.get("/api/source", params={"repository_id": repository_id, **params})


def test_returns_numbered_lines_of_an_analyzed_file(client: TestClient, repository_id: str) -> None:
    response = get_source(client, repository_id, file_path="app/auth.py", start_line=4, end_line=5)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["file_path"] == "app/auth.py" and body["language"] == "Python"
    assert (body["start_line"], body["end_line"], body["total_lines"]) == (4, 5, 6)
    assert body["lines"] == [{"number": 4, "text": "class AuthService:"},
                             {"number": 5, "text": "    def authenticate(self, user):"}]
    assert body["truncated"] is False and body["changed_since_analysis"] is False and body["redactions"] == 0


def test_end_line_past_the_file_stops_at_its_last_line(client: TestClient, repository_id: str) -> None:
    body = get_source(client, repository_id, file_path="./app\\auth.py", start_line=5, end_line=99).json()
    assert body["file_path"] == "app/auth.py" and body["start_line"] == 5 and body["end_line"] == 6


def test_secrets_are_redacted(client: TestClient, repository_id: str) -> None:
    body = get_source(client, repository_id, file_path="app/settings.py").json()
    assert TOKEN not in str(body) and "[REDACTED]" in body["lines"][0]["text"] and body["redactions"] == 1


def test_lines_are_bounded(client: TestClient, repository_id: str) -> None:
    body = get_source(client, repository_id, file_path="app/long.py", start_line=1, end_line=1000).json()
    assert len(body["lines"]) == MAX_SOURCE_LINES and body["truncated"] is True
    assert body["end_line"] == MAX_SOURCE_LINES
    default = get_source(client, repository_id, file_path="app/long.py", start_line=901).json()
    assert (default["start_line"], default["end_line"]) == (901, 1000)


@pytest.mark.parametrize("file_path", [
    "app/missing.py", "../outside.py", "app/../../outside.py", "C:/Windows/win.ini", "/etc/passwd", "app",
])
def test_only_files_of_the_analysis_can_be_read(client: TestClient, repository_id: str, file_path: str) -> None:
    response = get_source(client, repository_id, file_path=file_path)
    assert response.status_code == 404 and response.json()["error"]["code"] == "file_not_found"


def test_credential_files_are_withheld(client: TestClient, repository_id: str) -> None:
    response = get_source(client, repository_id, file_path="secrets.json")
    assert response.status_code == 403 and response.json()["error"]["code"] == "source_withheld"
    assert "hunter2" not in response.text


def test_errors(client: TestClient, repository_id: str, make_repo: Callable[..., Path]) -> None:
    unknown = get_source(client, "repo_0000000000000000", file_path="app/auth.py")
    assert unknown.status_code == 404 and unknown.json()["error"]["code"] == "graph_not_found"
    out_of_range = get_source(client, repository_id, file_path="app/auth.py", start_line=50)
    assert out_of_range.status_code == 400 and out_of_range.json()["error"]["code"] == "line_out_of_range"
    after_last_line_break = get_source(client, repository_id, file_path="app/auth.py", start_line=7)
    assert after_last_line_break.status_code == 400
    backwards = get_source(client, repository_id, file_path="app/auth.py", start_line=5, end_line=2)
    assert backwards.status_code == 400 and backwards.json()["error"]["code"] == "line_out_of_range"
    invalid = get_source(client, repository_id, file_path="app/auth.py", start_line=0)
    assert invalid.status_code == 422 and invalid.json()["error"]["code"] == "validation_error"
    assert client.get("/api/source", params={"file_path": "app/auth.py"}).status_code == 422


def test_a_file_removed_after_the_analysis_is_unavailable(client: TestClient, make_repo: Callable[..., Path]) -> None:
    root = make_repo({"app/gone.py": "x = 1\n"}, name="gone")
    repository_id = client.post("/api/graph", json={"path": str(root), "include_graph": False}).json()["repository_id"]
    (root / "app" / "gone.py").unlink()
    response = get_source(client, repository_id, file_path="app/gone.py")
    assert response.status_code == 422 and response.json()["error"]["code"] == "source_unavailable"
    assert response.json()["error"]["details"] == [{"reason": "missing"}]


def test_source_never_writes(client: TestClient, make_repo: Callable[..., Path]) -> None:
    root = make_repo(SOURCE_REPO, name="unchanged")
    before = {path: path.stat().st_mtime_ns for path in root.rglob("*")}
    repository_id = client.post("/api/graph", json={"path": str(root), "include_graph": False}).json()["repository_id"]
    assert get_source(client, repository_id, file_path="app/auth.py").status_code == 200
    assert {path: path.stat().st_mtime_ns for path in root.rglob("*")} == before
