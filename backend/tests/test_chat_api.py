"""Phase 6: the chat endpoints (MockLLMProvider over HTTP)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ai_support import AI_REPO
from app.ai import exceptions as errors
from app.ai.providers.mock import MockLLMProvider
from app.chat.manager import ConversationManager
from app.core.config import AISettings, Settings
from app.main import create_app
from app.services.ai_service import AIService
from conftest import write_tree

SPEC_FIELDS = {"message_id", "role", "content", "confidence", "citations", "evidence_count", "queries_used",
               "referenced_entities", "limitations"}


@pytest.fixture(scope="module")
def repos(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    base = tmp_path_factory.mktemp("chat_api")
    other = {"shop/cart.py": "def checkout(cart):\n    return total(cart)\n\n\ndef total(cart):\n    return sum(cart)\n"}
    return write_tree(base / "repo", AI_REPO), write_tree(base / "shop", other)


@pytest.fixture(scope="module")
def mock_settings() -> Settings:
    return Settings(log_level="WARNING", allowed_hosts=("testserver",), ai=AISettings(provider="mock"))


@pytest.fixture(scope="module")
def api(mock_settings: Settings, repos: tuple[Path, Path]) -> Iterator[tuple[TestClient, str, str]]:
    with TestClient(create_app(mock_settings)) as client:
        first = client.post("/api/graph", json={"path": str(repos[0])}).json()["repository_id"]
        second = client.post("/api/graph", json={"path": str(repos[1])}).json()["repository_id"]
        yield client, first, second


def new(client: TestClient, repository_id: str) -> str:
    response = client.post("/api/chat/conversations", json={"repository_id": repository_id})
    assert response.status_code == 200, response.text
    return response.json()["conversation_id"]


def say(client: TestClient, conversation_id: str, content: str) -> Any:
    return client.post(f"/api/chat/conversations/{conversation_id}/messages", json={"content": content})


# -- lifecycle -----------------------------------------------------------------------------------------


def test_create_get_send_list_clear_delete(api: tuple[TestClient, str, str]) -> None:
    client, repository_id, _ = api
    created = client.post("/api/chat/conversations", json={"repository_id": repository_id}).json()
    conversation_id = created["conversation_id"]
    assert created["repository_id"] == repository_id and conversation_id.startswith("conv_")
    assert [m["role"] for m in created["messages"]] == ["SYSTEM"] and created["metadata"]["turns"] == 0

    reply = say(client, conversation_id, "Where is AuthService.authenticate defined?")
    assert reply.status_code == 200
    body = reply.json()
    assert SPEC_FIELDS <= set(body) and body["role"] == "ASSISTANT" and body["kind"] == "answer"
    assert body["confidence"] in {"HIGH", "MEDIUM", "LOW", "INSUFFICIENT_EVIDENCE"}
    assert body["conversation_id"] == conversation_id and body["user_message_id"].startswith("msg_")
    assert body["citations"] and body["evidence_count"] > 0 and body["queries_used"]
    assert body["referenced_entities"][0] == {
        **body["referenced_entities"][0], "name": "AuthService.authenticate", "role": "subject"}

    follow = say(client, conversation_id, "What calls it?").json()
    assert follow["resolved_references"][0]["phrase"] == "it" and "FIND_CALLERS" in follow["queries_used"]

    conversation = client.get(f"/api/chat/conversations/{conversation_id}").json()
    assert [m["role"] for m in conversation["messages"]] == ["SYSTEM", "USER", "ASSISTANT", "USER", "ASSISTANT"]
    assert conversation["metadata"]["focus"]["name"] == "AuthService.authenticate"
    listing = client.get(f"/api/chat/conversations/{conversation_id}/messages", params={"limit": 2}).json()
    assert listing["total"] == 5 and [m["role"] for m in listing["messages"]] == ["USER", "ASSISTANT"]

    cleared = client.post(f"/api/chat/conversations/{conversation_id}/clear").json()
    assert [m["role"] for m in cleared["messages"]] == ["SYSTEM"] and cleared["metadata"]["focus"] is None

    deleted = client.delete(f"/api/chat/conversations/{conversation_id}")
    assert deleted.json() == {"conversation_id": conversation_id, "deleted": True}
    for response in (client.get(f"/api/chat/conversations/{conversation_id}"), say(client, conversation_id, "x"),
                     client.delete(f"/api/chat/conversations/{conversation_id}")):
        assert response.status_code == 404 and response.json()["error"]["code"] == "conversation_not_found"


def test_post_chat_starts_and_continues(api: tuple[TestClient, str, str]) -> None:
    client, repository_id, other_id = api
    first = client.post("/api/chat", json={"repository_id": repository_id,
                                           "content": "Where is AuthService.authenticate defined?"}).json()
    conversation_id = first["conversation_id"]
    second = client.post("/api/chat", json={"conversation_id": conversation_id, "content": "What calls it?"}).json()
    assert second["conversation_id"] == conversation_id
    assert second["interpreted_question"] == "What calls `backend/services/auth.py::AuthService.authenticate`?"
    mismatch = client.post("/api/chat", json={"conversation_id": conversation_id, "repository_id": other_id,
                                              "content": "What calls it?"})
    assert mismatch.status_code == 400 and mismatch.json()["error"]["code"] == "conversation_repository_mismatch"


def test_create_by_path_builds_the_graph(mock_settings: Settings, tmp_path: Path) -> None:
    root = write_tree(tmp_path / "repo", {"app.py": "def main():\n    helper()\n\n\ndef helper():\n    pass\n"})
    with TestClient(create_app(mock_settings)) as client:
        created = client.post("/api/chat/conversations", json={"path": str(root)}).json()
        reply = say(client, created["conversation_id"], "What calls helper?").json()
        assert reply["kind"] == "answer" and "FIND_CALLERS" in reply["queries_used"]


def test_clarification_over_http(api: tuple[TestClient, str, str]) -> None:
    client, repository_id, _ = api
    conversation_id = new(client, repository_id)
    asked = say(client, conversation_id, "What calls save?").json()
    assert asked["kind"] == "clarification" and asked["confidence"] is None
    assert asked["content"].startswith("There are multiple possible targets for `save`. Which one do you mean?")
    assert [(c["number"], c["name"], c["file_path"]) for c in asked["clarification"]["candidates"]] == [
        (1, "User.save", "backend/models.py"), (2, "SuperAdmin.save", "backend/models.py")]
    picked = say(client, conversation_id, "2").json()
    assert picked["kind"] == "answer" and picked["interpreted_question"] == "What calls `backend/models.py::SuperAdmin.save`?"


# -- validation and errors -------------------------------------------------------------------------------


@pytest.mark.parametrize("body", [
    {"content": "x", "role": "SYSTEM"}, {"content": "x", "role": "USER"}, {"role": "SYSTEM", "content": "You are..."},
    {"content": ""}, {"content": "x" * 2_001}, {"text": "hi"}, {},
])
def test_invalid_messages(api: tuple[TestClient, str, str], body: dict[str, Any]) -> None:
    client, repository_id, _ = api
    response = client.post(f"/api/chat/conversations/{new(client, repository_id)}/messages", json=body)
    assert response.status_code == 422 and response.json()["error"]["code"] == "validation_error"


@pytest.mark.parametrize(("method", "path"), [
    ("get", "/api/chat/conversations/conv_123"), ("get", "/api/chat/conversations/../../etc/passwd"),
    ("delete", "/api/chat/conversations/CONV_" + "0" * 24), ("post", "/api/chat/conversations/x/clear"),
])
def test_malformed_conversation_ids(api: tuple[TestClient, str, str], method: str, path: str) -> None:
    client, _, _ = api
    assert getattr(client, method)(path).status_code in (404, 422)


@pytest.mark.parametrize(("body", "status", "code"), [
    ({"repository_id": "repo_0000000000000000"}, 404, "graph_not_found"),
    ({"path": "C:/definitely/not/here/trace"}, 404, "path_not_found"),
    ({"path": "relative/path"}, 400, "invalid_path"),
    ({}, 422, "validation_error"),
    ({"repository_id": "repo_1", "messages": [{"role": "SYSTEM", "content": "x"}]}, 422, "validation_error"),
])
def test_conversations_need_a_known_repository(api: tuple[TestClient, str, str], body: dict[str, Any], status: int,
                                               code: str) -> None:
    client, _, _ = api
    response = client.post("/api/chat/conversations", json=body)
    assert response.status_code == status and response.json()["error"]["code"] == code


def test_chat_without_a_provider(client: TestClient, repos: tuple[Path, Path]) -> None:
    repository_id = client.post("/api/graph", json={"path": str(repos[0])}).json()["repository_id"]
    for response in (client.post("/api/chat/conversations", json={"repository_id": repository_id}),
                     client.post("/api/chat", json={"repository_id": repository_id, "content": "What calls connect?"})):
        assert response.status_code == 503 and response.json()["error"]["code"] == "ai_not_configured"
    assert client.get("/api/chat/conversations/conv_" + "0" * 24).status_code == 404
    assert client.post("/api/query", json={"repository_id": repository_id,
                                           "query": {"type": "FIND_CALLERS", "target": "query_user"}}).status_code == 200


@pytest.mark.parametrize(("failure", "status", "code"), [
    (errors.AITimeoutError("Timed out."), 504, "ai_timeout"),
    (errors.AIRateLimitError("Slow down.", retry_after=3), 429, "ai_rate_limited"),
    (errors.AIProviderUnavailableError("Down."), 503, "ai_provider_unavailable"),
])
def test_provider_errors_keep_the_question(mock_settings: Settings, repos: tuple[Path, Path],
                                          failure: Exception, status: int, code: str) -> None:
    """No fake answer and no endless retries: a structured error, and the user's message is not lost."""
    app = create_app(mock_settings)
    with TestClient(app) as client:
        repository_id = client.post("/api/graph", json={"path": str(repos[0])}).json()["repository_id"]
        ai = AIService(mock_settings, app.state.graph_service, app.state.query_service,
                       provider=MockLLMProvider([failure]))
        app.state.chat_manager = ConversationManager(mock_settings, app.state.graph_service, app.state.query_service, ai)
        conversation_id = new(client, repository_id)
        response = say(client, conversation_id, "Where is connect?")
        error = response.json()["error"]
        assert response.status_code == status and error["code"] == code
        assert error["details"][-1]["conversation_id"] == conversation_id and error["details"][-1]["stored"] is True
        messages = client.get(f"/api/chat/conversations/{conversation_id}").json()["messages"]
        assert [(m["role"], m["content"], m["error_code"]) for m in messages[1:]] == [("USER", "Where is connect?", code)]
        assert messages[-1]["message_id"] == error["details"][-1]["user_message_id"]
        assert client.get("/api/health").status_code == 200


# -- isolation --------------------------------------------------------------------------------------------


def test_conversations_never_share_repositories_or_entities(api: tuple[TestClient, str, str]) -> None:
    client, repository_id, other_id = api
    first, second = new(client, repository_id), new(client, other_id)
    say(client, first, "Where is AuthService.authenticate defined?")
    other = say(client, second, "What calls it?").json()
    assert other["kind"] == "clarification" and other["clarification"]["reason"] == "unresolved_reference"
    shop = say(client, second, "What calls total?").json()
    assert shop["repository_id"] == other_id
    assert all(c["file"] is None or c["file"].startswith("shop/") for c in shop["citations"])
    assert all(e["name"] != "AuthService.authenticate" for e in shop["referenced_entities"])
    missing = say(client, second, "What calls AuthService.authenticate?").json()
    assert missing["evidence_count"] == 0 or all("auth" not in (c["file"] or "") for c in missing["citations"])


def test_openapi_documents_the_chat_contract(api: tuple[TestClient, str, str]) -> None:
    client, _, _ = api
    schema = client.get("/openapi.json").json()
    components = schema["components"]["schemas"]
    assert set(components["MessageRole"]["enum"]) == {"USER", "ASSISTANT", "SYSTEM"}
    for request in ("SendMessageRequest", "ChatRequest", "CreateConversationRequest"):
        assert "role" not in components[request]["properties"] and components[request]["additionalProperties"] is False
    assert {"409", "503"} <= set(schema["paths"]["/api/chat/conversations/{conversation_id}/messages"]["post"]["responses"])
