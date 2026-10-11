"""Phase 5: POST /api/ai/ask and GET /api/ai/health, offline mode and error handling."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ai_support import AI_REPO, op, plan
from app.ai import exceptions as errors
from app.ai.providers.mock import MockLLMProvider
from app.core.config import AISettings, Settings
from app.core.exceptions import GraphNotFoundError
from app.graph import ids
from app.main import create_app
from app.services.ai_service import AIService
from conftest import write_tree

SPEC_FIELDS = {"answer", "confidence", "citations", "evidence_count", "queries_used", "limitations"}
CONFIDENCE = {"HIGH", "MEDIUM", "LOW", "INSUFFICIENT_EVIDENCE"}


@pytest.fixture(scope="module")
def repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return write_tree(tmp_path_factory.mktemp("api") / "repo", AI_REPO)


@pytest.fixture(scope="module")
def mock_settings() -> Settings:
    return Settings(log_level="WARNING", allowed_hosts=("testserver",), ai=AISettings(provider="mock"))


@pytest.fixture(scope="module")
def ai_client(mock_settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(mock_settings)) as client:
        yield client


def client_with(settings: Settings, provider: Any) -> TestClient:
    app = create_app(settings)
    app.state.ai_service = AIService(settings, app.state.graph_service, app.state.query_service, provider=provider)
    return TestClient(app, raise_server_exceptions=False)


def ask(client: TestClient, repo: Path, question: str, **fields: Any) -> Any:
    return client.post("/api/ai/ask", json={"path": str(repo), "question": question, **fields})


# -- offline / no provider -------------------------------------------------------------------------


def test_health_without_a_provider(client: TestClient) -> None:
    response = client.get("/api/ai/health")
    assert response.status_code == 200
    body = response.json()
    assert body["available"] is False and body["configured"] is False
    assert "provider" not in body and "model" not in body


def test_ask_without_a_provider_is_ai_not_configured(client: TestClient, repo: Path) -> None:
    response = ask(client, repo, "What calls connect?")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "ai_not_configured"
    # Nothing was analyzed for it.
    with pytest.raises(GraphNotFoundError):
        client.app.state.graph_service.query(ids.repository_id(str(repo.resolve())))


def test_non_ai_endpoints_work_without_a_provider(client: TestClient, repo: Path) -> None:
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.post("/api/analyze", json={"path": str(repo)}).status_code == 200
    built = client.post("/api/graph", json={"path": str(repo)})
    assert built.status_code == 200
    query = client.post("/api/query", json={"repository_id": built.json()["repository_id"],
                                           "query": {"type": "FIND_CALLERS", "target": "query_user"}})
    assert query.status_code == 200 and query.json()["total"] == 1


# -- health ----------------------------------------------------------------------------------------


def test_health_with_the_mock_provider(ai_client: TestClient) -> None:
    body = ai_client.get("/api/ai/health").json()
    assert body["available"] is True and body["configured"] is True
    assert body["provider"] == "mock" and body["model"] == "trace-mock-1" and body["prompt_version"]
    assert ai_client.get("/api/ai/health", params={"live": True}).json()["checked_live"] is True
    assert ai_client.get("/api/health").json()["status"] == "ok"


# -- ask (heuristic mock: plans and answers offline) ----------------------------------------------


def _check_citations(body: dict[str, Any], repo: Path) -> None:
    """Every citation points at a real file and real lines, and comes from returned evidence ids."""
    for citation in body["citations"]:
        assert citation["evidence_id"].startswith("E")
        if citation["file"] is None:
            continue
        path = repo / citation["file"]
        assert path.is_file(), citation
        lines = path.read_text(encoding="utf-8").splitlines()
        if citation["start_line"] is not None:
            assert 1 <= citation["start_line"] <= (citation["end_line"] or citation["start_line"]) <= len(lines) + 1


@pytest.mark.parametrize(("question", "queries"), [
    ("Where is AuthService implemented?", {"SEARCH_SYMBOLS", "SEARCH_CODE"}),
    ("What calls query_user?", {"FIND_SYMBOL", "FIND_CALLERS"}),
    ("How does create_app reach connect?", {"SEARCH_SYMBOLS", "FIND_PATH"}),
    ("What could break if query_user changes?", {"FIND_SYMBOL", "FIND_IMPACT", "FIND_DEPENDENTS"}),
    ("What depends on connect?", {"FIND_SYMBOL", "FIND_DEPENDENTS"}),
])
def test_questions_end_to_end(ai_client: TestClient, repo: Path, question: str, queries: set[str]) -> None:
    response = ask(ai_client, repo, question)
    assert response.status_code == 200, response.text
    body = response.json()
    assert SPEC_FIELDS <= set(body)
    assert body["confidence"] in CONFIDENCE
    assert set(body["queries_used"]) == queries
    assert body["evidence_count"] > 0 and body["citations"]
    assert body["verification"]["unverified_mentions"] == [] and body["verification"]["invalid_citations"] == []
    assert body["usage"]["provider"] == "mock" and body["usage"]["llm_calls"] == 2
    _check_citations(body, repo)


def test_path_answer_cites_the_path(ai_client: TestClient, repo: Path) -> None:
    body = ask(ai_client, repo, "How does create_app reach connect?").json()
    assert "create_app -calls-> register_routes" in body["answer"]
    assert any(citation["evidence_type"] == "path" for citation in body["citations"])


def test_question_without_evidence(ai_client: TestClient, repo: Path) -> None:
    body = ask(ai_client, repo, "how are you?").json()
    assert body["confidence"] == "INSUFFICIENT_EVIDENCE" and body["citations"] == [] and body["rounds"] == 0


def test_unknown_symbol_is_insufficient_evidence(ai_client: TestClient, repo: Path) -> None:
    body = ask(ai_client, repo, "What calls `PaymentGateway.charge`?").json()
    assert body["confidence"] == "INSUFFICIENT_EVIDENCE" and body["evidence_count"] == 0
    statuses = {record["type"]: (record["status"], record["total"]) for record in body["operations"]}
    assert statuses["FIND_SYMBOL"] == ("executed", 0)  # a lookup that finds nothing
    assert statuses["FIND_CALLERS"] == ("failed", None)  # target_not_found
    assert any("found nothing to run on" in note for note in body["limitations"])


def test_evidence_is_returned_on_request(ai_client: TestClient, repo: Path) -> None:
    plain = ask(ai_client, repo, "What calls query_user?").json()
    detailed = ask(ai_client, repo, "What calls query_user?", include_evidence=True).json()
    assert plain["evidence"] is None
    assert len(detailed["evidence"]) == detailed["evidence_count"]
    assert all(item["source_queries"] and item["repository_id"] == detailed["repository_id"]
               for item in detailed["evidence"])


def test_graph_is_built_once_and_reused(mock_settings: Settings, tmp_path: Path) -> None:
    root = write_tree(tmp_path / "repo", AI_REPO)
    with TestClient(create_app(mock_settings)) as client:
        graphs = client.app.state.graph_service
        repository_id = ids.repository_id(str(root.resolve()))
        assert ask(client, root, "What calls connect?").status_code == 200
        first = graphs.query(repository_id)
        assert ask(client, root, "What calls connect?").status_code == 200
        assert graphs.query(repository_id) is first
        assert ask(client, root, "What calls connect?", refresh_graph=True).status_code == 200
        assert graphs.query(repository_id) is not first


def test_ask_by_repository_id(ai_client: TestClient, repo: Path) -> None:
    repository_id = ai_client.post("/api/graph", json={"path": str(repo)}).json()["repository_id"]
    response = ai_client.post("/api/ai/ask", json={"repository_id": repository_id, "question": "What calls connect?"})
    assert response.status_code == 200 and response.json()["repository_id"] == repository_id
    missing = ai_client.post("/api/ai/ask", json={"repository_id": "repo_0000000000000000", "question": "x"})
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "graph_not_found"
    mismatch = ask(ai_client, repo, "x", repository_id="repo_0000000000000000")
    assert mismatch.status_code == 400 and mismatch.json()["error"]["code"] == "invalid_query"


@pytest.mark.parametrize("body", [
    {"path": "C:/x"},
    {"path": "C:/x", "question": ""},
    {"path": "C:/x", "question": "   "},
    {"path": "C:/x", "question": "x" * 2_001},
    {"path": "C:/x", "question": "bad\x00question"},
    {"question": "What calls connect?"},
    {"repository_id": "repo_0000000000000000", "question": "x", "refresh_graph": True},
    {"path": "C:/x", "question": "x", "tools": ["shell"]},
    {"path": "C:/x", "question": "x", "model": "gpt-4"},
])
def test_invalid_requests(ai_client: TestClient, body: dict[str, Any]) -> None:
    response = ai_client.post("/api/ai/ask", json=body)
    assert response.status_code == 422 and response.json()["error"]["code"] == "validation_error"


@pytest.mark.parametrize(("path", "status", "code"), [
    ("relative/path", 400, "invalid_path"),
    ("C:/definitely/not/here/trace", 404, "path_not_found"),
])
def test_invalid_paths(ai_client: TestClient, path: str, status: int, code: str) -> None:
    response = ai_client.post("/api/ai/ask", json={"path": path, "question": "x"})
    assert response.status_code == status and response.json()["error"]["code"] == code


# -- provider failures -----------------------------------------------------------------------------


@pytest.mark.parametrize(("failure", "status", "code"), [
    (errors.AITimeoutError("The AI provider did not respond in time."), 504, "ai_timeout"),
    (errors.AIRateLimitError("Rate limited.", retry_after=12), 429, "ai_rate_limited"),
    (errors.AIAuthenticationError("Rejected credentials."), 502, "ai_authentication_failed"),
    (errors.AICredentialsMissingError("No credentials."), 503, "ai_credentials_missing"),
    (errors.AIProviderUnavailableError("Unavailable."), 503, "ai_provider_unavailable"),
    (errors.AIRefusalError("Declined."), 422, "ai_refused"),
    (errors.AIContextTooLargeError("Too large."), 413, "ai_context_too_large"),
    (errors.AIProviderError("Unknown model."), 502, "ai_provider_error"),
])
def test_provider_errors_are_structured(mock_settings: Settings, repo: Path, failure: Exception, status: int,
                                        code: str) -> None:
    with client_with(mock_settings, MockLLMProvider([failure])) as client:
        response = ask(client, repo, "What calls connect?")
        assert response.status_code == status
        error = response.json()["error"]
        assert error["code"] == code and error["message"] == failure.message
        if code == "ai_rate_limited":
            assert error["details"] == [{"retry_after_seconds": 12}]
        assert client.get("/api/health").status_code == 200  # the server keeps serving


def test_malformed_model_output_and_invalid_plans(mock_settings: Settings, repo: Path) -> None:
    with client_with(mock_settings, MockLLMProvider(["I think it is in auth.py"])) as client:
        response = ask(client, repo, "What calls connect?")
        assert response.status_code == 502 and response.json()["error"]["code"] == "ai_malformed_response"
    with client_with(mock_settings, MockLLMProvider([plan(op("RUN_SHELL", "whoami"))])) as client:
        response = ask(client, repo, "What calls connect?")
        assert response.status_code == 502
        error = response.json()["error"]
        assert error["code"] == "ai_invalid_plan" and error["details"][0]["type"] == "RUN_SHELL"


def test_unexpected_provider_crash_does_not_take_the_server_down(mock_settings: Settings, repo: Path) -> None:
    def crash(request: Any) -> str:
        raise RuntimeError("boom")

    with client_with(mock_settings, MockLLMProvider(crash)) as client:
        response = ask(client, repo, "What calls connect?")
        assert response.status_code == 500 and response.json()["error"]["code"] == "internal_error"
        assert "boom" not in response.text
        assert client.get("/api/health").status_code == 200


def test_misconfigured_provider_only_affects_ai(settings: Settings, repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A provider that cannot be created (e.g. its SDK is missing) leaves every other endpoint working."""
    from app.ai import providers

    def unavailable(_: AISettings) -> Any:
        raise errors.AINotConfiguredError("TRACE_AI_PROVIDER is 'anthropic' but the 'anthropic' package is not installed.")

    monkeypatch.setitem(providers.PROVIDERS, "anthropic", unavailable)
    configured = settings.model_copy(update={"ai": AISettings(provider="anthropic")})
    with TestClient(create_app(configured)) as client:
        health = client.get("/api/ai/health").json()
        assert health["available"] is False and health["configured"] is True and "not installed" in health["reason"]
        assert ask(client, repo, "x").json()["error"]["code"] == "ai_not_configured"
        assert client.post("/api/analyze", json={"path": str(repo)}).status_code == 200


def test_openapi_documents_the_ai_contract(ai_client: TestClient) -> None:
    schema = ai_client.get("/openapi.json").json()
    assert set(schema["components"]["schemas"]["AnswerConfidence"]["enum"]) == CONFIDENCE
    assert set(schema["components"]["schemas"]["ClaimStatus"]["enum"]) == {"CONFIRMED", "INFERRED", "UNKNOWN"}
    ask_operation = schema["paths"]["/api/ai/ask"]["post"]
    assert {"413", "429", "502", "503", "504"} <= set(ask_operation["responses"])
