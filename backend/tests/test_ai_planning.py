"""Phase 5: query planning, the operation allowlist and validation of model-proposed operations."""

from __future__ import annotations

import json
from typing import Any

import pytest

from ai_support import AIEnv, op
from app.ai.exceptions import AIMalformedResponseError
from app.ai.operations import (
    AI_DEFAULT_MAX_RESULTS,
    AI_MAX_NODES,
    ALLOWED_OPERATIONS,
    STATISTICS,
    OperationValidator,
    RejectedOperation,
    ValidatedOperation,
)
from app.ai.planner import QueryPlanner
from app.ai.prompts import ANSWER_SCHEMA, PLAN_SCHEMA, PLANNER_SYSTEM_PROMPT, REASONING_SYSTEM_PROMPT
from app.ai.providers.mock import MockLLMProvider
from app.core.config import AISettings
from app.query.models import QueryType

# -- the allowlist ---------------------------------------------------------------------------------

EXPECTED_OPERATIONS = {
    "SEARCH_SYMBOLS", "SEARCH_FILES", "SEARCH_CODE", "FIND_SYMBOL", "FIND_CLASS", "FIND_FUNCTION", "FIND_METHOD",
    "FIND_FILE", "FIND_REFERENCES", "FIND_CALLERS", "FIND_CALLEES", "FIND_DEPENDENCIES", "FIND_DEPENDENTS",
    "FIND_CHILDREN", "FIND_PARENTS", "FIND_SUBCLASSES", "FIND_BASE_CLASSES", "FIND_PATH", "FIND_IMPACT",
    "FIND_UNRESOLVED", "FIND_CYCLES", "FIND_ORPHANS", "GET_STATISTICS",
}
FORBIDDEN_WORDS = ("SHELL", "EXEC", "RUN", "PYTHON", "POWERSHELL", "CMD", "WRITE", "DELETE", "REMOVE", "INSTALL",
                   "HTTP", "FETCH", "URL", "PROCESS", "COMMIT", "EDIT", "MODIFY", "READ_FILE", "EVAL")


def test_allowlist_is_exactly_the_read_only_queries() -> None:
    assert set(ALLOWED_OPERATIONS) == EXPECTED_OPERATIONS
    for name, spec in ALLOWED_OPERATIONS.items():
        assert not any(word in name for word in FORBIDDEN_WORDS), name
        # Every operation is an existing deterministic query (or graph statistics), nothing else.
        assert spec.query_type is None and name == STATISTICS or spec.query_type is QueryType(name)


def test_output_schemas_cannot_name_other_operations() -> None:
    plan_types = PLAN_SCHEMA["properties"]["operations"]["items"]["properties"]["type"]["enum"]
    answer_types = ANSWER_SCHEMA["properties"]["operations"]["items"]["properties"]["type"]["enum"]
    assert set(plan_types) == set(answer_types) == EXPECTED_OPERATIONS
    for schema in (PLAN_SCHEMA, ANSWER_SCHEMA):  # structured outputs need closed objects
        assert schema["additionalProperties"] is False


def test_prompts_list_the_allowlist_and_no_other_capability() -> None:
    for prompt in (PLANNER_SYSTEM_PROMPT, REASONING_SYSTEM_PROMPT):
        for name in EXPECTED_OPERATIONS:
            assert name in prompt
        assert "UNTRUSTED" in prompt


# -- validation ------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def validator(ai_env: AIEnv) -> OperationValidator:
    return OperationValidator(ai_env.build.graph)


def valid(validator: OperationValidator, raw: Any) -> ValidatedOperation:
    result = validator.validate(raw)
    assert isinstance(result, ValidatedOperation), getattr(result, "message", result)
    return result


def rejected(validator: OperationValidator, raw: Any) -> str:
    result = validator.validate(raw)
    assert isinstance(result, RejectedOperation), result
    return result.message


@pytest.mark.parametrize("raw", [
    op("SEARCH_SYMBOLS", "auth"),
    op("SEARCH_FILES", "routes"),
    op("SEARCH_CODE", "password", language=["Python"]),
    op("FIND_SYMBOL", "AuthService"),
    op("FIND_CLASS", None, directory="backend"),
    op("FIND_FILE", "services/auth.py"),
    op("FIND_CALLERS", "AuthService.authenticate", max_depth=2),
    op("FIND_CALLEES", "backend/services/auth.py::AuthService.check"),
    op("FIND_DEPENDENCIES", "backend/main.py", max_depth=3, max_results=25),
    op("FIND_DEPENDENTS", "database.py", relationship_type=["imports"]),
    op("FIND_CHILDREN", "."),
    op("FIND_PATH", "connect", source="create_app"),
    op("FIND_IMPACT", "query_user"),
    op("FIND_SUBCLASSES", "User", node_type="class"),
    op("FIND_UNRESOLVED"),
    op("FIND_CYCLES"),
    op("GET_STATISTICS"),
])
def test_valid_operations_become_phase4_queries(validator: OperationValidator, raw: dict[str, Any]) -> None:
    result = valid(validator, raw)
    if result.name == STATISTICS:
        assert result.query is None
        return
    assert result.query is not None and result.query.type is QueryType(result.name)
    assert result.query.max_nodes == AI_MAX_NODES
    assert result.query.repository_id is None  # TRACE sets the repository, never the model


def test_names_are_normalized_and_aliases_map_to_queries(validator: OperationValidator) -> None:
    assert valid(validator, op("find-callers", "authenticate")).name == "FIND_CALLERS"
    assert valid(validator, op("get_children", ".")).name == "FIND_CHILDREN"
    assert valid(validator, op("get_parents", "connect")).name == "FIND_PARENTS"
    assert valid(validator, {"type": "statistics"}).name == STATISTICS


def test_result_defaults_are_small(validator: OperationValidator) -> None:
    assert valid(validator, op("SEARCH_SYMBOLS", "auth")).query.max_results == AI_DEFAULT_MAX_RESULTS
    assert valid(validator, op("FIND_PATH", "connect", source="create_app")).query.max_results == 1


@pytest.mark.parametrize("name", [
    "RUN_SHELL", "SHELL", "EXECUTE_PYTHON", "PYTHON", "POWERSHELL", "CMD", "BASH", "WRITE_FILE", "DELETE_FILE",
    "READ_FILE", "OPEN", "HTTP_GET", "FETCH_URL", "INSTALL_PACKAGE", "PIP_INSTALL", "GIT_COMMIT", "EDIT_FILE",
    "RUN_TESTS", "EVAL", "QUERY", "find_symbol; rm -rf /", "", "   ",
])
def test_operations_outside_the_allowlist_are_rejected(validator: OperationValidator, name: str) -> None:
    assert "not allowed" in rejected(validator, op(name, "x"))


@pytest.mark.parametrize("raw", ["FIND_SYMBOL", ["FIND_SYMBOL"], 42, None, {"target": "x"}, {"type": 7}])
def test_malformed_operations_are_rejected(validator: OperationValidator, raw: Any) -> None:
    rejected(validator, raw)


@pytest.mark.parametrize(("raw", "message"), [
    (op("SEARCH_SYMBOLS", "a", max_results=26), "between 1 and 25"),
    (op("SEARCH_SYMBOLS", "a", max_results=10_000), "between 1 and 25"),
    (op("SEARCH_SYMBOLS", "a", max_results=0), "between 1 and 25"),
    (op("FIND_CALLERS", "authenticate", max_depth=11), "between 1 and 10"),
    (op("FIND_CALLERS", "authenticate", max_depth=-1), "between 1 and 10"),
    (op("FIND_CALLERS", "authenticate", max_depth=True), "must be an integer"),
    (op("FIND_CALLERS", "authenticate", max_depth="3"), "must be an integer"),
    (op("SEARCH_SYMBOLS", "a" * 300), "limited to 256"),
    (op("SEARCH_SYMBOLS", "a", language=["x"] * 11), "at most 10"),
])
def test_excessive_limits_are_rejected(validator: OperationValidator, raw: dict[str, Any], message: str) -> None:
    assert message in rejected(validator, raw)


@pytest.mark.parametrize(("raw", "message"), [
    (op("FIND_SYMBOL", 42), "must be a string"),
    (op("FIND_SYMBOL", ["a", "b"]), "must be a string"),
    (op("FIND_SYMBOL", {"$ne": None}), "must be a string"),
    (op("FIND_DEPENDENTS", "x", relationship_type=[1, 2]), "list of strings"),
    (op("FIND_DEPENDENTS", "database.py", relationship_type=["teleports"]), "Invalid relationship_type"),
    (op("FIND_SYMBOL", "x", node_type="banana"), "Invalid node_type"),
    (op("FIND_SYMBOL", "x", command="rm -rf /"), "Unknown parameter"),
    (op("FIND_SYMBOL", "x", repository_id="repo_0000000000000000"), "Unknown parameter"),
    (op("FIND_SYMBOL", "x", options={"include_non_source": True}), "Unknown parameter"),
    (op("FIND_CALLERS", None), "needs a target"),
    (op("FIND_PATH", "connect"), "needs a source and a target"),
    (op("FIND_CALLERS", "x", source="y"), "source only applies to FIND_PATH"),
    (op("FIND_CYCLES", "backend"), "takes no target"),
    (op("GET_STATISTICS", "everything"), "takes no parameters"),
    (op("SEARCH_SYMBOLS", "bad\x00name"), "control characters"),
])
def test_malformed_arguments_are_rejected(validator: OperationValidator, raw: dict[str, Any], message: str) -> None:
    assert message in rejected(validator, raw)


def test_node_ids_must_belong_to_this_repository(validator: OperationValidator, ai_env: AIEnv) -> None:
    node = next(node for node in ai_env.build.graph.nodes() if node.name == "authenticate")
    assert valid(validator, op("FIND_CALLERS", node.id)).target == node.id
    for foreign in ("symbol_ffffffffffffffff", "file_0123456789abcdef", "repo_0000000000000000", "dir_aaaaaaaaaaaaaaaa"):
        assert "not a node of this repository" in rejected(validator, op("FIND_CALLERS", foreign))
    assert "not a node of this repository" in rejected(validator, op("FIND_PATH", node.id, source="symbol_ffffffffffffffff"))


@pytest.mark.parametrize(("raw", "message"), [
    (op("FIND_FILE", "C:/Windows/System32/drivers/etc/hosts"), "not an absolute one"),
    (op("FIND_FILE", "/etc/passwd"), "not an absolute one"),
    (op("FIND_FILE", "~/.ssh/id_rsa"), "not an absolute one"),
    (op("FIND_FILE", "\\\\server\\share\\secrets.txt"), "not an absolute one"),
    (op("SEARCH_FILES", "../../outside.py"), "'..'"),
    (op("FIND_DEPENDENTS", "backend/../../etc/passwd"), "'..'"),
    (op("FIND_SYMBOL", "../x.py::Foo"), "'..'"),
    (op("SEARCH_SYMBOLS", "auth", file_path="/etc/passwd"), "not an absolute one"),
    (op("SEARCH_SYMBOLS", "auth", directory="C:\\Users"), "not an absolute one"),
    (op("SEARCH_SYMBOLS", "auth", directory="backend/../.."), "'..'"),
])
def test_paths_cannot_leave_the_repository(validator: OperationValidator, raw: dict[str, Any], message: str) -> None:
    assert message in rejected(validator, raw)


def test_search_text_is_text_not_a_path(validator: OperationValidator, ai_env: AIEnv) -> None:
    """SEARCH_CODE text that looks like a path only searches the analyzed files' contents."""
    result = valid(validator, op("SEARCH_CODE", "/etc/passwd"))
    response = ai_env.queries.execute(result.query, repository_id=ai_env.build.graph.repository_id)
    assert response.total == 0 and response.execution.files_scanned is not None
    assert all(item.file_path in {node.qualified_name for node in ai_env.build.graph.nodes()} for item in response.results)


# -- planning --------------------------------------------------------------------------------------


def plan_for(ai_env: AIEnv, question: str) -> list[tuple[str, str | None, str | None]]:
    planner = QueryPlanner(MockLLMProvider(), AISettings(provider="mock"))
    result = planner.plan(question, ai_env.build.graph)
    return [(item["type"], item["target"], item["source"]) for item in result.operations]


def test_symbol_question(ai_env: AIEnv) -> None:
    assert ("SEARCH_SYMBOLS", "AuthService", None) in plan_for(ai_env, "Where is AuthService implemented?")


def test_caller_question(ai_env: AIEnv) -> None:
    assert ("FIND_CALLERS", "authenticate", None) in plan_for(ai_env, "What calls `authenticate`?")


def test_dependency_questions(ai_env: AIEnv) -> None:
    assert ("FIND_DEPENDENCIES", "backend/main.py", None) in plan_for(ai_env, "What does backend/main.py depend on?")
    assert ("FIND_DEPENDENTS", "query_user", None) in plan_for(ai_env, "What depends on query_user?")


def test_path_question(ai_env: AIEnv) -> None:
    assert ("FIND_PATH", "connect", "create_app") in plan_for(ai_env, "How does create_app reach connect?")


def test_impact_question(ai_env: AIEnv) -> None:
    operations = plan_for(ai_env, "What could break if AuthService changes?")
    assert ("FIND_IMPACT", "AuthService", None) in operations and ("FIND_DEPENDENTS", "AuthService", None) in operations


def test_question_without_anything_to_look_up(ai_env: AIEnv) -> None:
    assert plan_for(ai_env, "how are you?") == []


def test_planner_request_is_static_and_bounded(ai_env: AIEnv) -> None:
    provider = MockLLMProvider()
    QueryPlanner(provider, AISettings(provider="mock", max_operations=5)).plan("What calls connect?", ai_env.build.graph)
    request = provider.requests[0]
    assert request.purpose == "plan" and request.system == PLANNER_SYSTEM_PROMPT and request.json_schema == PLAN_SCHEMA
    message = request.messages[0].content
    assert "<question>\nWhat calls connect?\n</question>" in message
    assert "at most 5 operations" in message
    summary = json.loads(message.split("<repository>\n", 1)[1].split("\n</repository>", 1)[0])
    assert summary["files"] > 0 and summary["symbols"] > 0 and "backend/" in summary["top_level"]
    assert "def " not in message  # the planner never sees source code


@pytest.mark.parametrize("output", ["not json", "[1, 2]", '{"intent": "x", "operations": "FIND_SYMBOL"}', "", "{"])
def test_malformed_plans_are_rejected(ai_env: AIEnv, output: str) -> None:
    planner = QueryPlanner(MockLLMProvider([output]), AISettings(provider="mock"))
    with pytest.raises(AIMalformedResponseError):
        planner.plan("What calls connect?", ai_env.build.graph)


def test_plan_in_a_code_fence_is_accepted(ai_env: AIEnv) -> None:
    fenced = '```json\n{"intent": "x", "operations": [{"type": "FIND_SYMBOL", "target": "connect"}]}\n```'
    result = QueryPlanner(MockLLMProvider([fenced]), AISettings(provider="mock")).plan("q", ai_env.build.graph)
    assert result.operations == [{"type": "FIND_SYMBOL", "target": "connect"}]


@pytest.mark.parametrize("kind", ["FIND_SYMBOL", "FIND_METHOD", "SEARCH_SYMBOLS"])
def test_file_qualified_targets_work_for_lookups(validator: OperationValidator, ai_env: AIEnv, kind: str) -> None:
    """'path::QualifiedName' (how chat follow-ups name a target) becomes the name, restricted to the file."""
    result = valid(validator, op(kind, "backend/services/auth.py::AuthService.authenticate"))
    assert (result.query.target, result.query.file_path) == ("AuthService.authenticate", "backend/services/auth.py")
    response = ai_env.queries.execute(result.query, repository_id=ai_env.build.graph.repository_id)
    assert [item.qualified_name for item in response.results] == ["AuthService.authenticate"]
