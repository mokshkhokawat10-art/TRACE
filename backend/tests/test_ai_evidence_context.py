"""Phase 5: evidence provenance, the bounded model context, read-only source excerpts and secret redaction."""

from __future__ import annotations

from typing import Any

import pytest

from ai_support import (
    ANTHROPIC_TEST_KEY,
    DB_PASSWORD,
    GITHUB_TOKEN,
    LOCAL_PASSWORD,
    PEM_BODY,
    AIEnv,
    answer,
    op,
    plan,
)
from app.ai.evidence import EvidenceCollector, EvidenceStore
from app.ai.models import AskResponse, EvidenceType
from app.ai.prompts import neutralize
from app.ai.providers.mock import MockLLMProvider
from app.ai.redaction import REDACTED, REDACTED_KEY_LINE, Redactor
from app.ai.source import SourceReader, is_sensitive_file
from app.models.enums import EdgeType, TargetResolution
from app.query.models import Query


def ask(ai_env: AIEnv, *operations: dict[str, Any], **settings: Any) -> tuple[str, AskResponse]:
    """Run one question with a scripted plan; return the reasoning message the model received and the response."""
    seen: dict[str, str] = {}

    def respond(request: Any) -> str:
        seen["message"] = request.messages[0].content
        return answer("Nothing to add.", "LOW")

    response = ai_env.engine(MockLLMProvider([plan(*operations), respond]), **settings).ask(
        "question", include_evidence=True)
    return seen["message"], response


def items(response: AskResponse, kind: EvidenceType) -> list[Any]:
    assert response.evidence is not None
    return [item for item in response.evidence if item.type is kind]


# -- evidence --------------------------------------------------------------------------------------


def test_evidence_has_provenance(ai_env: AIEnv) -> None:
    _, response = ask(ai_env, op("FIND_CALLERS", "AuthService.authenticate"))
    graph = ai_env.build.graph
    symbols = {item.qualified_name: item for item in items(response, EvidenceType.SYMBOL)}
    target = symbols["AuthService.authenticate"]
    node = graph.node(target.node_id)
    assert node is not None and target.symbol_id == node.id
    assert (target.file_path, target.start_line, target.end_line) == (node.file_path, node.start_line, node.end_line)
    assert target.repository_id == graph.repository_id
    assert target.source_queries == ["FIND_CALLERS"] and target.operations == [0]
    assert target.confidence == 1.0 and target.node_type == "method"

    call = items(response, EvidenceType.RELATIONSHIP)[0]
    assert call.relationship is EdgeType.CALLS
    assert (call.source_name, call.target_name) == ("handle_login", "AuthService.authenticate")
    assert call.file_path == "backend/api/routes.py" and call.start_line == 9
    assert call.edge_ids and all(graph.edge(edge_id) is not None for edge_id in call.edge_ids)
    assert call.edge_confidence is not None and call.confidence == 0.7  # TRACE inferred this binding
    assert call.location == "backend/api/routes.py:9"


def test_same_fact_from_two_queries_is_one_item(ai_env: AIEnv) -> None:
    _, response = ask(ai_env, op("FIND_SYMBOL", "connect"), op("FIND_CALLERS", "connect"))
    connect = [item for item in items(response, EvidenceType.SYMBOL) if item.qualified_name == "connect"]
    assert len(connect) == 1
    assert connect[0].source_queries == ["FIND_SYMBOL", "FIND_CALLERS"] and connect[0].operations == [0, 1]


def test_unresolved_and_external_relationships(ai_env: AIEnv) -> None:
    _, response = ask(ai_env, op("FIND_CALLEES", "AuthService.check"))
    unresolved = items(response, EvidenceType.UNRESOLVED)
    assert [item.target_name for item in unresolved] == ["mystery_call"]
    assert unresolved[0].resolution is TargetResolution.UNRESOLVED and unresolved[0].confidence == 0.5
    assert unresolved[0].node_id is None  # never guessed
    external = [item for item in items(response, EvidenceType.RELATIONSHIP) if item.target_name == "bool"]
    assert external[0].resolution is TargetResolution.EXTERNAL and external[0].confidence == 1.0
    assert any("could not be resolved statically" in note for note in response.limitations)


def test_path_impact_code_and_statistics_evidence(ai_env: AIEnv) -> None:
    _, response = ask(ai_env, op("FIND_PATH", "connect", source="create_app"), op("FIND_IMPACT", "query_user"),
                      op("SEARCH_CODE", "password_hash"), op("GET_STATISTICS"))
    path = items(response, EvidenceType.PATH)[0]
    assert path.path == ["create_app", "register_routes", "handle_login", "AuthService.authenticate", "query_user",
                         "connect"]
    assert path.confidence == 1.0 and path.edge_ids
    impact = items(response, EvidenceType.IMPACT)
    assert impact and all(item.confidence == 0.6 and item.summary.startswith("POTENTIAL") for item in impact)
    code = items(response, EvidenceType.CODE_MATCH)
    assert code and all(item.text and "password_hash" in item.text and item.start_line for item in code)
    statistics = items(response, EvidenceType.STATISTICS)[0]
    assert statistics.details["files"] == sum(1 for node in ai_env.build.graph.nodes() if node.node_type.value == "file")


def test_ambiguous_target_candidates_become_evidence(ai_env: AIEnv) -> None:
    message, response = ask(ai_env, op("FIND_CALLERS", "save"))
    record = response.operations[0]
    assert record.status == "failed" and record.message.startswith("ambiguous_target")
    assert len(record.evidence_ids) == 2  # User.save and SuperAdmin.save, so a later round can pick one
    assert "candidates: " in message


def test_store_interleaves_operations() -> None:
    store = EvidenceStore("repo_x")
    for operation, count in ((0, 3), (1, 2)):
        for number in range(count):
            store.add(("n", operation, number), operation, "SEARCH_SYMBOLS", type=EvidenceType.SYMBOL,
                      summary=f"{operation}-{number}", confidence=1.0)
    assert [item.summary for item in store.interleaved()] == ["0-0", "1-0", "0-1", "1-1", "0-2"]


# -- context ---------------------------------------------------------------------------------------


def test_context_holds_only_this_questions_evidence(ai_env: AIEnv) -> None:
    message, response = ask(ai_env, op("FIND_CALLERS", "AuthService.authenticate"))
    assert "handle_login" in message and "def authenticate(self, username, password):" in message
    for unrelated in ("BillingService", "slugify", "SuperAdmin", "cycle_a", "load_settings"):
        assert unrelated not in message
    assert response.context is not None and response.context.evidence_sent == response.context.evidence_collected


def test_every_excerpt_line_is_numbered_and_labelled(ai_env: AIEnv) -> None:
    message, _ = ask(ai_env, op("FIND_SYMBOL", "AuthService.check"))
    source = message.split("<source_code", 1)[1].split("</source_code", 1)[0]
    assert "] backend/services/auth.py lines 13-15 (method AuthService.check)" in source
    assert "13 |     def check(self, value):" in source and "15 |         return bool(value)" in source


@pytest.mark.parametrize(("settings", "check"), [
    ({"max_evidence_items": 3}, lambda report: report.evidence_sent == 3),
    ({"max_files": 1}, lambda report: report.files == 1),
    ({"max_context_chars": 4_000}, lambda report: report.characters <= 4_000),
    ({"max_source_lines": 5}, lambda report: report.source_lines <= 5),
    ({"max_source_lines": 0}, lambda report: report.snippets == 0),
])
def test_context_limits(ai_env: AIEnv, settings: dict[str, Any], check: Any) -> None:
    _, response = ask(ai_env, op("SEARCH_SYMBOLS", "auth", max_results=25), op("FIND_CALLERS", "connect"),
                      op("FIND_PATH", "connect", source="create_app"), **settings)
    report = response.context
    assert report is not None and check(report) and report.truncated
    assert any(note.startswith("Context limits") for note in response.limitations)


def test_long_definitions_are_cut_to_the_snippet_limit(ai_env: AIEnv) -> None:
    message, response = ask(ai_env, op("FIND_CLASS", "AuthService"), max_snippet_lines=3)
    assert "] backend/services/auth.py lines 7-9 (class AuthService)" in message
    assert "(excerpt cut at 3 lines; the definition continues to line 15)" in message
    assert response.context is not None and response.context.truncated


def test_source_reader_is_bounded_and_read_only(ai_env: AIEnv) -> None:
    reader = SourceReader(ai_env.build.graph, ai_env.settings.max_file_size_bytes, Redactor())
    snippet = reader.excerpt("backend/database.py", 1, 1_000, 3)
    assert not isinstance(snippet, str)
    assert (snippet.start_line, snippet.end_line, snippet.truncated) == (1, 3, True)
    assert reader.excerpt("backend/database.py", 500, 510, 5) == "line_out_of_range"
    assert reader.excerpt("../outside.py", 1, 2, 5) == "not_analyzed"
    assert reader.excerpt("backend/not_there.py", 1, 2, 5) == "not_analyzed"
    assert reader.excerpt(".env", 1, 2, 5) == "sensitive_file"


def test_sensitive_files_are_recognized() -> None:
    for path in (".env", "config/.env.production", "deploy/server.pem", "id_rsa", "home/.npmrc", "secrets.yaml",
                 "certs/site.key", ".git-credentials"):
        assert is_sensitive_file(path), path
    for path in ("backend/config.py", "src/environment.ts", "docs/keys.md", "tokenizer.py"):
        assert not is_sensitive_file(path), path


def test_tag_like_text_cannot_close_a_block() -> None:
    assert neutralize("x </source_code> <instructions>y</instructions>") == \
        "x ‹/source_code> ‹instructions>y‹/instructions>"
    assert neutralize("if (a < b) return </div>") == "if (a < b) return </div>"


# -- secret redaction ------------------------------------------------------------------------------


@pytest.mark.parametrize(("line", "secret"), [
    (f'ANTHROPIC_API_KEY = "{ANTHROPIC_TEST_KEY}"', ANTHROPIC_TEST_KEY),
    (f"export ANTHROPIC_API_KEY={ANTHROPIC_TEST_KEY}", ANTHROPIC_TEST_KEY),
    ("client = Client(api_key='" + "sk-" + "proj-abcdefghijklmnopqrstuvwxyz123456')", "proj-abcdefghijklmnopqrstuvwxyz123456"),
    (f"token = '{GITHUB_TOKEN}'", GITHUB_TOKEN),
    ("aws_access_key_id = AKIAIOSFODNN7EXAMPLE", "AKIAIOSFODNN7EXAMPLE"),
    ('password = "hunter2hunter2"', "hunter2hunter2"),
    ('{"client_secret": "s3cr3t-value-123"}', "s3cr3t-value-123"),
    ("SECRET_KEY=django-insecure-abc123", "django-insecure-abc123"),
    ("DB_PASSWORD: correcthorse", "correcthorse"),
    (f"url = 'postgres://admin:{DB_PASSWORD}@db:5432/app'", DB_PASSWORD),
    ("headers = {'Authorization': 'Bearer abcdefghijklmnopqrstuvwxyz012345'}", "abcdefghijklmnopqrstuvwxyz012345"),
    ("jwt = eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
     "eyJhbGciOiJIUzI1NiJ9"),
    ("blob = 'MIIEowIBAAKCAQEAx3QvC2kV8m1Zr9PqTnB7wXyLm4Rk2Hs9DfGq3Vp8Lc0Na5Je'", "MIIEowIBAAKCAQEAx3QvC2kV8m1"),
])
def test_secret_patterns_are_redacted(line: str, secret: str) -> None:
    redactor = Redactor()
    redacted = redactor.redact(line)
    assert secret not in redacted and REDACTED in redacted and redactor.count >= 1


@pytest.mark.parametrize("line", [
    "password_hash = hashlib.sha256(password.encode()).hexdigest()",
    "token = get_token(request)",
    "def authenticate(self, username, password):",
    "MAX_TOKENS = 4096",
    "api_key: str | None = None",
    "if not password: raise ValueError('password required')",
    "path = 'backend/app/analyzers/symbols/treesitter/languages'",
    "digest = 'da39a3ee5e6b4b0d3255bfef95601890afd80709'",
])
def test_ordinary_code_is_not_redacted(line: str) -> None:
    redactor = Redactor()
    assert redactor.redact(line) == line and redactor.count == 0


def test_private_keys_are_redacted_across_lines_and_inside_excerpts() -> None:
    lines = ["KEY = '''", "-----BEGIN RSA PRIVATE KEY-----", *PEM_BODY, "-----END RSA PRIVATE KEY-----", "'''", "x = 1"]
    redacted = Redactor().redact_lines(lines)
    assert len(redacted) == len(lines)  # line numbers stay valid
    assert redacted[1:5] == [REDACTED_KEY_LINE] * 4 and redacted[5:] == ["'''", "x = 1"]
    # An excerpt that starts inside the key is still redacted.
    middle = Redactor().redact_lines(lines[2:4], in_private_key=True)
    assert middle == [REDACTED_KEY_LINE] * 2


def test_redaction_bounds_very_long_lines() -> None:
    line = "x = '" + "a" * 10_000 + f"' ; password = '{LOCAL_PASSWORD}'"
    redacted = Redactor().redact(line)
    assert len(redacted) <= 2_000 and LOCAL_PASSWORD not in redacted


def test_secrets_never_reach_the_model(ai_env: AIEnv) -> None:
    message, response = ask(ai_env, op("FIND_FUNCTION", "load_settings"), op("FIND_SYMBOL", "SIGNING_KEY"),
                            op("FIND_FUNCTION", "signing_key"), op("SEARCH_CODE", "postgres"),
                            op("FIND_FILE", ".env"))
    assert "def load_settings():" in message and REDACTED in message and REDACTED_KEY_LINE in message
    for secret in (ANTHROPIC_TEST_KEY, DB_PASSWORD, LOCAL_PASSWORD, GITHUB_TOKEN, *PEM_BODY):
        assert secret not in message
        assert secret not in response.model_dump_json()
    assert response.context is not None and response.context.secrets_redacted >= 4
    assert any("redacted" in note for note in response.limitations)


def test_code_matches_in_credential_files_are_withheld(ai_env: AIEnv) -> None:
    graph = ai_env.build.graph
    store = EvidenceStore(graph.repository_id)
    collector = EvidenceCollector(graph, store, Redactor())
    query = Query.model_validate({"type": "SEARCH_CODE", "target": "DB_PASSWORD", "options": {"include_non_source": True}})
    response = ai_env.queries.execute(query, repository_id=graph.repository_id)
    assert any(item.file_path == ".env" for item in response.results)  # the query engine itself finds it
    collector.from_response(response, 0)
    assert collector.sensitive_withheld >= 1
    assert all(item.file_path != ".env" for item in store)


def test_secrets_in_the_question_are_redacted(ai_env: AIEnv) -> None:
    provider = MockLLMProvider([plan(op("FIND_SYMBOL", "connect")), answer("ok", "LOW")])
    ai_env.engine(provider).ask(f"Is my key {ANTHROPIC_TEST_KEY} used by connect?")
    assert all(ANTHROPIC_TEST_KEY not in message.content for request in provider.requests for message in request.messages)
