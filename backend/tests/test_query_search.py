"""Phase 4: symbol search, file search, ranking and filters."""

from __future__ import annotations

import pytest

from app.core.exceptions import InvalidFilterError, MissingTargetError
from app.models.enums import NodeType
from app.models.graph import GraphNode
from app.query import QueryEngine
from app.query.ranking import classify, rank_key
from app.services.graph_service import GraphBuild
from query_support import names, run

# -- symbol search ---------------------------------------------------------------------------


def test_exact_name(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_SYMBOL", target="authenticate")
    assert names(response) == ["AuthService.authenticate"]
    item = response.results[0]
    assert (item.match_type, item.match_score, item.matched_field) == ("exact_name", 0.95, "name")
    assert (item.file_path, item.start_line, item.end_line) == ("backend/services/auth.py", 8, 11)
    assert item.node_type is NodeType.METHOD and item.symbol_type == "method" and item.language == "Python"
    assert item.signature == "(self, username, password)"
    assert "name is 'authenticate'" in item.reason and "backend/services/auth.py:8" in item.reason


def test_exact_qualified_name(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_SYMBOL", target="AuthService.authenticate")
    assert names(response) == ["AuthService.authenticate"]
    assert (response.results[0].match_type, response.results[0].match_score) == ("exact_qualified_name", 1.0)


def test_partial_name(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="SEARCH_SYMBOLS", target="auth")
    assert set(names(response)) == {
        "AuthService", "AuthService.authenticate", "AuthService.check", "authenticate_user_backup",
        "authorization", "auth_routes",
    }
    assert response.summary["by_match_type"] == {"prefix": 5, "qualified_name_prefix": 1}


def test_case_insensitive_matching(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_SYMBOL", target="authservice")
    assert names(response) == ["AuthService"]
    assert response.results[0].match_type == "exact_qualified_name_ignore_case"
    strict = run(query_engine, type="FIND_SYMBOL", target="authservice", options={"case_sensitive": True})
    assert strict.total == 0 and "SEARCH_SYMBOLS" in strict.notes[0]


def test_prefix_matching(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="SEARCH_SYMBOLS", target="authen")
    assert names(response) == ["AuthService.authenticate", "authenticate_user_backup"]
    assert {item.match_type for item in response.results} == {"prefix"}


def test_ranking_prefers_exact_over_partial(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="SEARCH_SYMBOLS", target="authenticate")
    assert names(response) == ["AuthService.authenticate", "authenticate_user_backup"]
    assert [item.match_score for item in response.results] == [0.95, 0.7]


def test_ranking_is_ordered_and_case_exact_first(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="SEARCH_SYMBOLS", target="auth")
    scores = [item.match_score for item in response.results]
    assert scores == sorted(scores, reverse=True)
    prefixes = [item.qualified_name for item in response.results if item.match_type == "prefix"]
    # Same score: case-exact matches first, then shorter names.
    assert prefixes == ["auth_routes", "AuthService.authenticate", "authorization", "authenticate_user_backup",
                        "AuthService"]


def test_component_matches(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="SEARCH_SYMBOLS", target="service")
    assert set(names(response)) >= {"AuthService", "BillingService"}
    assert {item.match_type for item in response.results if item.name.endswith("Service")} == {"component"}


def test_no_results(query_engine: QueryEngine) -> None:
    assert run(query_engine, type="SEARCH_SYMBOLS", target="zzzz").total == 0
    response = run(query_engine, type="FIND_SYMBOL", target="authent")
    assert response.total == 0 and response.results == [] and not response.truncated
    assert response.notes == ["No exact match for 'authent'. SEARCH_SYMBOLS also finds partial matches."]


def test_find_class_function_and_method(query_engine: QueryEngine) -> None:
    classes = run(query_engine, type="FIND_CLASS", filters={"directory": "backend"})
    assert names(classes) == ["User", "AdminUser", "SuperAdmin", "AuthService", "BillingService"]  # source order
    assert names(run(query_engine, type="FIND_METHOD", target="save")) == ["User.save", "SuperAdmin.save"]
    assert run(query_engine, type="FIND_FUNCTION", target="authenticate").total == 0  # it is a method
    assert names(run(query_engine, type="FIND_FUNCTION", target="slugify")) == ["slugify", "slugify"]


def test_listing_without_text_is_in_source_order(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_SYMBOL", file_path="backend/models.py")
    assert names(response) == ["User", "User.save", "AdminUser", "SuperAdmin", "SuperAdmin.save"]
    assert all(item.match_type is None and "matches the filters" in item.reason for item in response.results)


def test_search_needs_a_target_or_a_filter(query_engine: QueryEngine) -> None:
    with pytest.raises(MissingTargetError):
        run(query_engine, type="SEARCH_SYMBOLS")
    with pytest.raises(MissingTargetError):
        run(query_engine, type="FIND_FILE")


def test_max_results_truncates(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="SEARCH_SYMBOLS", target="a", max_results=2)
    assert response.returned == 2 and response.total > 2 and response.truncated


# -- ranking rules -------------------------------------------------------------------------------


def _symbol(name: str, qualified_name: str, line: int = 1) -> GraphNode:
    return GraphNode(id=f"symbol_{qualified_name}", node_type=NodeType.FUNCTION, name=name,
                     qualified_name=qualified_name, repository_id="repo_x", file_path="a.py", start_line=line)


@pytest.mark.parametrize(
    ("text", "name", "qualified_name", "expected"),
    [
        ("Outer.Auth.login", "login", "Outer.Auth.login", "exact_qualified_name"),
        ("login", "login", "Outer.Auth.login", "exact_name"),
        ("Auth.login", "login", "Outer.Auth.login", "qualified_name_suffix"),
        ("outer.auth.login", "login", "Outer.Auth.login", "exact_qualified_name_ignore_case"),
        ("LOGIN", "login", "Outer.Auth.login", "exact_name_ignore_case"),
        ("log", "login", "Outer.Auth.login", "prefix"),
        ("Auth", "login", "Outer.Auth.login", "component"),
        ("outer.au", "login", "Outer.Auth.login", "qualified_name_prefix"),
        ("ogi", "login", "Outer.Auth.login", "substring"),
        ("uth.lo", "login", "Outer.Auth.login", "qualified_name_substring"),
        ("nothing", "login", "Outer.Auth.login", None),
    ],
)
def test_match_types(text: str, name: str, qualified_name: str, expected: str | None) -> None:
    match = classify(_symbol(name, qualified_name), text)
    assert (match.match_type if match else None) == expected


def test_exact_only_rejects_partial_matches() -> None:
    node = _symbol("login", "Outer.Auth.login")
    assert classify(node, "log", exact_only=True) is None
    assert classify(node, "Auth.login", exact_only=True).match_type == "qualified_name_suffix"


def test_rank_key_orders_by_score_case_and_length() -> None:
    nodes = [_symbol("authorize", "authorize"), _symbol("Auth", "Auth"), _symbol("auth_x", "auth_x"),
             _symbol("auth", "auth")]
    ranked = sorted(nodes, key=lambda node: rank_key(node, classify(node, "auth")))
    assert [node.name for node in ranked] == ["auth", "Auth", "auth_x", "authorize"]


# -- file search -------------------------------------------------------------------------------


def test_file_exact_path(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_FILE", target="backend/database.py")
    (item,) = response.results
    assert (item.kind, item.path, item.match_type, item.match_score) == ("file", "backend/database.py", "exact_path", 1.0)
    assert item.node_id.startswith("file_") and item.language == "Python" and item.extension == ".py"
    assert (item.line_count, item.symbol_count) == (6, 2) and item.size_bytes > 0


def test_file_name_suffix_and_stem(query_engine: QueryEngine) -> None:
    assert run(query_engine, type="FIND_FILE", target="routes.py").results[0].match_type == "exact_name"
    for text in ("services/auth.py", "services\\auth.py", "./services/auth.py"):
        response = run(query_engine, type="FIND_FILE", target=text)
        assert names(response) == ["backend/services/auth.py"], text
        assert response.results[0].match_type == "path_suffix"
    stem = run(query_engine, type="FIND_FILE", target="database")
    assert names(stem) == ["backend/database.py"] and stem.results[0].match_type == "exact_stem"


def test_partial_file_search(query_engine: QueryEngine) -> None:
    assert names(run(query_engine, type="SEARCH_FILES", target="cycle")) == ["backend/cycle_a.py", "backend/cycle_b.py"]
    by_directory = run(query_engine, type="SEARCH_FILES", target="services")
    assert set(names(by_directory)) == {"backend/services/__init__.py", "backend/services/auth.py",
                                        "backend/services/billing.py"}
    assert {item.match_type for item in by_directory.results} == {"component"}


def test_file_directory_language_and_extension_filters(query_engine: QueryEngine) -> None:
    in_directory = run(query_engine, type="FIND_FILE", filters={"directory": "backend/services"})
    assert names(in_directory) == ["backend/services/__init__.py", "backend/services/auth.py",
                                   "backend/services/billing.py"]
    javascript = run(query_engine, type="FIND_FILE", language="javascript")
    assert names(javascript) == ["frontend/src/helpers.js", "frontend/src/login.js"]
    assert run(query_engine, type="FIND_FILE", target="helpers", language="JavaScript").results[0].path == "frontend/src/helpers.js"
    markdown = run(query_engine, type="SEARCH_FILES", target="notes", filters={"extension": "md"})
    assert names(markdown) == ["docs/notes.md"]


def test_file_queries_reject_symbol_types(query_engine: QueryEngine) -> None:
    with pytest.raises(InvalidFilterError):
        run(query_engine, type="FIND_FILE", target="auth", node_type="class")
    with pytest.raises(InvalidFilterError):
        run(query_engine, type="SEARCH_SYMBOLS", target="auth", node_type="file")


# -- filters -----------------------------------------------------------------------------------


def test_filter_by_symbol_type(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_SYMBOL", filters={"symbol_type": "method"}, max_results=100)
    assert set(names(response)) == {"AuthService.authenticate", "AuthService.check", "BillingService.charge",
                                    "User.save", "SuperAdmin.save"}


def test_filter_by_language(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_SYMBOL", target="slugify", language=["JavaScript"])
    assert [(item.qualified_name, item.file_path) for item in response.results] == [("slugify", "frontend/src/helpers.js")]


def test_filter_by_file(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="SEARCH_SYMBOLS", target="a", file_path="services/auth.py")
    assert {item.file_path for item in response.results} == {"backend/services/auth.py"}
    assert response.execution.index == "file"


def test_filter_by_directory(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_CLASS", filters={"directory": "backend/services"})
    assert names(response) == ["AuthService", "BillingService"]


def test_filters_compose(query_engine: QueryEngine, query_build: GraphBuild) -> None:
    response = run(query_engine, type="FIND_CLASS", language="python",
                   filters={"directory": "backend/services", "name_contains": "auth"})
    assert names(response) == ["AuthService"]
    # The smallest index is scanned, not the whole graph.
    assert response.execution.candidates_examined < query_build.graph.node_count / 3


def test_exclude_directories_and_exact_names(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_FUNCTION", filters={"exclude_directories": ["frontend"], "name": "slugify"})
    assert [item.file_path for item in response.results] == ["backend/helpers.py"]
    qualified = run(query_engine, type="FIND_SYMBOL", filters={"qualified_name": "SuperAdmin.save"})
    assert names(qualified) == ["SuperAdmin.save"] and qualified.execution.index == "qualified_name"


def test_exact_lookups_use_the_name_indexes(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_SYMBOL", target="save")
    assert response.execution.index == "exact_text" and response.execution.candidates_examined == 2


@pytest.mark.parametrize(
    "fields",
    [
        {"type": "FIND_CLASS", "language": "Pyhton"},
        {"type": "FIND_CLASS", "filters": {"directory": "C:/Projects"}},
        {"type": "FIND_CLASS", "filters": {"directory": "backend/../.."}},
        {"type": "FIND_CLASS", "file_path": "\\\\server\\share\\a.py"},
        {"type": "FIND_CLASS", "node_type": "function"},
        {"type": "FIND_CLASS", "filters": {"extension": "a/b"}},
        {"type": "SEARCH_CODE", "target": "x", "node_type": "class"},
        {"type": "FIND_PATH", "source": "main.py", "target": "database.py", "language": "Python"},
        {"type": "FIND_SYMBOL", "target": "x", "relationship_type": "calls"},
    ],
)
def test_invalid_filters(query_engine: QueryEngine, fields: dict[str, object]) -> None:
    with pytest.raises(InvalidFilterError):
        run(query_engine, **fields)


def test_unknown_language_lists_the_repository_languages(query_engine: QueryEngine) -> None:
    with pytest.raises(InvalidFilterError) as error:
        run(query_engine, type="FIND_CLASS", language="Pyhton")
    assert error.value.details == [{"languages_in_repository": ["JavaScript", "Markdown", "Python"]}]
    # A real language that the repository does not use is not an error: there is just nothing.
    assert run(query_engine, type="FIND_CLASS", language="rust").total == 0
