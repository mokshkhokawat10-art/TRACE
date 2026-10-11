"""Phase 4: relationship, inheritance, path, impact, cycle, orphan and unresolved queries, and target resolution."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from app.core.exceptions import (
    AmbiguousTargetError,
    InvalidFilterError,
    InvalidQueryError,
    InvalidTargetError,
    MissingTargetError,
    NodeNotFoundError,
    TargetNotFoundError,
)
from app.models.enums import Confidence, EdgeType, NodeType, TargetResolution
from app.query import QueryEngine
from app.query.traversal import traverse
from app.services.graph_service import GraphBuild, GraphService
from graph_support import by_qualified_name, synthetic_graph
from query_support import names, run

# -- callers and callees -------------------------------------------------------------------------


def test_direct_callers(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_CALLERS", target="authenticate")
    assert names(response) == ["handle_login"]
    item = response.results[0]
    assert item.kind == "relationship" and item.direction == "incoming"
    assert (item.relationship, item.relationships, item.depth) == (EdgeType.CALLS, [EdgeType.CALLS], 1)
    assert (item.source.name, item.target.name) == ("handle_login", "AuthService.authenticate")
    assert item.resolved and item.resolution is TargetResolution.INTERNAL and item.confidence is Confidence.INFERRED
    assert (item.location.file_path, item.location.lines) == ("backend/api/routes.py", [9])
    assert [(step.name, step.relationship) for step in item.path] == [
        ("handle_login", EdgeType.CALLS), ("AuthService.authenticate", None)]
    assert item.reason == "handle_login -calls-> AuthService.authenticate at backend/api/routes.py:9"
    assert response.resolved_target.node.qualified_name == "AuthService.authenticate"
    assert response.resolved_target.match_type == "exact_name"
    # handle_login has callers of its own, beyond the default depth of 1.
    assert response.limit_reached == "max_depth" and response.summary["by_depth"] == {"1": 1}


def test_transitive_callers_have_depth_and_path(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_CALLERS", target="connect", max_depth=10)
    assert [(name, item.depth) for name, item in zip(names(response), response.results)] == [
        ("query_user", 1), ("AuthService.authenticate", 2), ("handle_login", 3), ("register_routes", 4),
        ("create_app", 5), ("backend/main.py", 6),
    ]
    assert response.limit_reached is None
    deepest = response.results[-1]
    assert [step.name for step in deepest.path] == [
        "backend/main.py", "create_app", "register_routes", "handle_login", "AuthService.authenticate", "query_user",
        "connect",
    ]
    assert "depth 6" in deepest.reason


def test_callees_include_external_and_unresolved(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_CALLEES", target="AuthService.authenticate")
    assert names(response) == ["query_user", "AuthService.check", "hashlib.sha256",
                               "hashlib.sha256(password.encode()).hexdigest", "password.encode"]
    unresolved = response.results[-1]
    assert unresolved.node is None and not unresolved.resolved
    assert unresolved.resolution is TargetResolution.UNRESOLVED and unresolved.target.node_id is None
    assert "could not be resolved statically" in unresolved.reason
    external = response.results[2]
    assert external.resolution is TargetResolution.EXTERNAL and external.target.name == "hashlib.sha256"
    assert response.summary["by_resolution"] == {"external": 2, "internal": 2, "unresolved": 1}
    assert any("could not be resolved statically" in note for note in response.notes)


def test_resolved_only_callees(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_CALLEES", target="AuthService.authenticate",
                   include_external=False, include_unresolved=False)
    assert names(response) == ["query_user", "AuthService.check"]
    assert all(item.resolved for item in response.results)
    only_unresolved = run(query_engine, type="FIND_CALLEES", target="AuthService.check", include_external=False)
    assert names(only_unresolved) == ["mystery_call"]


def test_recursion_is_reported_once(make_repo: Callable[..., Path], graph_service: GraphService) -> None:
    root = make_repo({"loop.py": "def countdown(n):\n    return countdown(n - 1) if n else 0\n"})
    engine = QueryEngine(graph_service.build(str(root)).query)
    response = run(engine, type="FIND_CALLERS", target="countdown", max_depth=5)
    assert names(response) == ["countdown"] and response.results[0].depth == 1


def test_calls_from_non_python_code_are_explained(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_CALLERS", target="login")
    assert response.total == 0
    assert any("Python only" in note and "JavaScript" in note for note in response.notes)


# -- dependencies and dependents -----------------------------------------------------------------


def test_file_dependents_direct_and_indirect(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_DEPENDENTS", target="database.py")
    assert [(name, item.depth) for name, item in zip(names(response), response.results)] == [
        ("backend/services/auth.py", 1), ("backend/api/routes.py", 2), ("backend/main.py", 3)]
    direct = response.results[0]
    # imports and depends_on link the same two files: one result, both relationships.
    assert direct.relationships == [EdgeType.IMPORTS, EdgeType.DEPENDS_ON] and direct.relationship is EdgeType.IMPORTS
    assert direct.location.lines == [3]
    assert response.results[2].path[0].name == "backend/main.py" and response.results[2].path[-1].name == "backend/database.py"
    assert response.summary["relationship_types"] == ["imports", "depends_on"]


def test_dependents_depth_limit(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_DEPENDENTS", target="database.py", max_depth=1)
    assert names(response) == ["backend/services/auth.py"] and response.limit_reached == "max_depth"


def test_multi_hop_dependencies_with_external_modules(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_DEPENDENCIES", target="backend/main.py", relationship_type="imports")
    assert [(name, item.depth) for name, item in zip(names(response), response.results)] == [
        ("backend/api/routes.py", 1), ("backend/services/auth.py", 2), ("backend/database.py", 3),
        ("backend/models.py", 3), ("hashlib", 3),
    ]
    assert response.results[-1].resolution is TargetResolution.EXTERNAL
    internal_only = run(query_engine, type="FIND_DEPENDENCIES", target="backend/main.py", relationship_type="imports",
                        include_external=False)
    assert "hashlib" not in names(internal_only)


def test_symbol_dependencies_follow_code_relationships(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_DEPENDENCIES", target="authorization")
    assert names(response) == ["User"] and response.results[0].relationship is EdgeType.REFERENCES
    dependents = run(query_engine, type="FIND_DEPENDENTS", target="query_user", max_depth=2)
    assert names(dependents) == ["AuthService.authenticate", "handle_login"]


def test_relationship_type_must_fit_the_query(query_engine: QueryEngine) -> None:
    with pytest.raises(InvalidFilterError):
        run(query_engine, type="FIND_CALLERS", target="authenticate", relationship_type="imports")
    with pytest.raises(InvalidFilterError):
        run(query_engine, type="FIND_DEPENDENTS", target="database.py", relationship_type="contains")


def test_result_filters_apply_to_reached_nodes(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_CALLERS", target="connect", max_depth=10, node_type="function")
    assert names(response) == ["query_user", "handle_login", "register_routes", "create_app"]
    # Filtering by node properties drops external and unresolved targets: they are not nodes.
    callees = run(query_engine, type="FIND_CALLEES", target="AuthService.authenticate", language="Python")
    assert names(callees) == ["query_user", "AuthService.check"]


# -- inheritance, hierarchy and references ----------------------------------------------------------


def test_subclasses_nested_hierarchy(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_SUBCLASSES", target="User")
    assert [(name, item.depth) for name, item in zip(names(response), response.results)] == [
        ("AdminUser", 1), ("SuperAdmin", 2)]
    assert response.results[1].reason.endswith("(depth 2: SuperAdmin -inherits-> AdminUser -inherits-> User)")
    assert response.limit_reached is None


def test_base_classes(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_BASE_CLASSES", target="SuperAdmin")
    assert [(name, item.depth) for name, item in zip(names(response), response.results)] == [("AdminUser", 1), ("User", 2)]
    direct = run(query_engine, type="FIND_BASE_CLASSES", target="SuperAdmin", max_depth=1)
    assert names(direct) == ["AdminUser"] and direct.limit_reached == "max_depth"


def test_inheritance_cycles_terminate() -> None:
    graph = synthetic_graph([("a", "b"), ("b", "c"), ("c", "a")], relationship=EdgeType.INHERITS)
    traversal = traverse(graph, "a", direction="outgoing", types={EdgeType.INHERITS}, max_depth=50, max_nodes=100)
    assert [(hop.node_id, hop.depth) for hop in traversal.hops] == [("b", 1), ("c", 2)]
    assert traversal.limit_reached is None


def test_children_and_parents(query_engine: QueryEngine) -> None:
    assert names(run(query_engine, type="FIND_CHILDREN", target="AuthService")) == [
        "AuthService.authenticate", "AuthService.check"]
    assert names(run(query_engine, type="FIND_CHILDREN", target="backend/database.py")) == ["query_user", "connect"]
    root = run(query_engine, type="FIND_CHILDREN", target=".")
    assert set(names(root)) == {"backend", "docs", "frontend"}
    parents = run(query_engine, type="FIND_PARENTS", target="SuperAdmin.save", max_depth=3)
    assert names(parents) == ["SuperAdmin", "backend/models.py", "backend"]
    assert [item.relationship for item in parents.results] == [EdgeType.CONTAINS, EdgeType.DEFINES, EdgeType.CONTAINS]


def test_references(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_REFERENCES", target="User")
    assert [(name, item.relationship) for name, item in zip(names(response), response.results)] == [
        ("AdminUser", EdgeType.INHERITS), ("authorization", EdgeType.REFERENCES)]


# -- target resolution ---------------------------------------------------------------------------------


def test_target_by_node_id_and_in_file(query_engine: QueryEngine, query_build: GraphBuild) -> None:
    save = by_qualified_name(query_build.graph, "SuperAdmin.save")
    by_id = run(query_engine, type="FIND_PARENTS", target=save.id)
    assert names(by_id) == ["SuperAdmin"] and by_id.resolved_target.match_type == "node_id"
    in_file = run(query_engine, type="FIND_PARENTS", target="backend/models.py::SuperAdmin.save")
    assert in_file.resolved_target.node.node_id == save.id
    assert in_file.resolved_target.reason.endswith("in backend/models.py")


def test_ambiguous_target_lists_candidates(query_engine: QueryEngine) -> None:
    with pytest.raises(AmbiguousTargetError) as error:
        run(query_engine, type="FIND_CALLERS", target="save")
    assert [entry["qualified_name"] for entry in error.value.details] == ["User.save", "SuperAdmin.save"]
    assert all(entry["node_id"].startswith("symbol_") for entry in error.value.details)
    with pytest.raises(AmbiguousTargetError):
        run(query_engine, type="FIND_DEPENDENTS", target="helpers")  # backend/helpers.py and frontend/src/helpers.js


def test_unknown_target_suggests_close_matches(query_engine: QueryEngine) -> None:
    with pytest.raises(TargetNotFoundError) as error:
        run(query_engine, type="FIND_CALLERS", target="authentic")
    assert error.value.status_code == 404
    assert [entry["qualified_name"] for entry in error.value.details][:2] == [
        "AuthService.authenticate", "authenticate_user_backup"]


def test_target_of_the_wrong_kind(query_engine: QueryEngine) -> None:
    with pytest.raises(InvalidTargetError, match="is a method; FIND_SUBCLASSES needs a class"):
        run(query_engine, type="FIND_SUBCLASSES", target="AuthService.authenticate")


def test_unknown_node_id(query_engine: QueryEngine) -> None:
    with pytest.raises(NodeNotFoundError) as error:
        run(query_engine, type="FIND_CALLERS", target="symbol_0123456789abcdef")
    assert error.value.code == "node_not_found"


def test_targets_are_required_or_rejected(query_engine: QueryEngine) -> None:
    with pytest.raises(MissingTargetError):
        run(query_engine, type="FIND_CALLERS")
    with pytest.raises(MissingTargetError):
        run(query_engine, type="FIND_PATH", target="database.py")
    with pytest.raises(InvalidQueryError):
        run(query_engine, type="FIND_CYCLES", target="x")
    with pytest.raises(InvalidQueryError):
        run(query_engine, type="FIND_CALLERS", target="connect", source="query_user")


# -- paths ---------------------------------------------------------------------------------------------


def test_direct_path(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_PATH", source="cycle_a.py", target="cycle_b.py", relationship_type="imports")
    (item,) = response.results
    assert item.kind == "path" and item.found and item.depth == 1
    assert [(step.name, step.relationship) for step in item.path] == [
        ("backend/cycle_a.py", EdgeType.IMPORTS), ("backend/cycle_b.py", None)]
    assert response.resolved_source.node.qualified_name == "backend/cycle_a.py"


def test_multi_hop_path(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_PATH", source="create_app", target="connect", relationship_type="calls")
    (item,) = response.results
    assert item.depth == 5 and len(item.edge_ids) == 5 and item.relationships == [EdgeType.CALLS] * 5
    assert item.description == ("create_app -calls-> register_routes -calls-> handle_login -calls-> "
                                "AuthService.authenticate -calls-> query_user -calls-> connect")
    imports = run(query_engine, type="FIND_PATH", source="main.py", target="database.py", relationship_type="imports")
    assert imports.results[0].description == (
        "backend/main.py -imports-> backend/api/routes.py -imports-> backend/services/auth.py "
        "-imports-> backend/database.py")


def test_no_path(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_PATH", source="connect", target="create_app")
    assert response.results == [] and response.total == 0 and response.limit_reached is None
    assert response.summary["found"] is False and "exists over these relationships" in response.notes[0]


def test_paths_through_cycles(query_engine: QueryEngine) -> None:
    back = run(query_engine, type="FIND_PATH", source="cycle_b.py", target="cycle_a.py", relationship_type="imports")
    assert back.results[0].depth == 1
    same = run(query_engine, type="FIND_PATH", source="cycle_a.py", target="cycle_a.py")
    assert same.results[0].depth == 0 and [step.name for step in same.results[0].path] == ["backend/cycle_a.py"]


def test_path_traversal_limits(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_PATH", source="create_app", target="connect", relationship_type="calls",
                   max_depth=2)
    assert response.total == 0 and response.limit_reached == "max_depth"
    assert "a longer path may exist" in response.notes[0]
    tiny = run(query_engine, type="FIND_PATH", source="create_app", target="connect", max_nodes=2)
    assert tiny.total == 0 and tiny.limit_reached == "max_nodes"


def test_several_shortest_paths(make_repo: Callable[..., Path], graph_service: GraphService) -> None:
    root = make_repo({
        "pkg/__init__.py": "",
        "pkg/a.py": "from pkg import b\nfrom pkg import c\n",
        "pkg/b.py": "from pkg import d\n",
        "pkg/c.py": "from pkg import d\n",
        "pkg/d.py": "",
    })
    engine = QueryEngine(graph_service.build(str(root)).query)
    one = run(engine, type="FIND_PATH", source="pkg/a.py", target="pkg/d.py", relationship_type="imports")
    assert one.total == 1 and one.returned == 1
    both = run(engine, type="FIND_PATH", source="pkg/a.py", target="pkg/d.py", relationship_type="imports", max_results=5)
    assert [item.description for item in both.results] == [
        "pkg/a.py -imports-> pkg/b.py -imports-> pkg/d.py", "pkg/a.py -imports-> pkg/c.py -imports-> pkg/d.py"]
    assert both.total == 2 and not both.truncated


# -- impact ---------------------------------------------------------------------------------------------


def test_direct_and_indirect_impact(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_IMPACT", target="query_user")
    assert [(item.node.qualified_name, item.depth) for item in response.results] == [
        ("AuthService.authenticate", 1), ("handle_login", 2), ("register_routes", 3), ("create_app", 4),
        ("backend/main.py", 5)]
    assert all(item.kind == "impact" and item.impact == "potential" for item in response.results)
    assert response.notes[0].startswith("POTENTIAL IMPACT:") and "not a guarantee" in response.notes[0]
    summary = response.summary
    assert summary["label"] == "POTENTIAL IMPACT"
    assert summary["affected_files"] == ["backend/api/routes.py", "backend/main.py", "backend/services/auth.py"]
    assert (summary["affected_symbol_count"], summary["by_depth"]) == (4, {"1": 1, "2": 1, "3": 1, "4": 1, "5": 1})
    deepest = response.results[-1]
    assert [step.name for step in deepest.path][0] == "backend/main.py" and deepest.path[-1].name == "query_user"


def test_impact_through_members(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_IMPACT", target="backend/database.py", max_depth=1)
    through = {item.node.qualified_name: item.through.qualified_name if item.through else None for item in response.results}
    assert through == {"backend/services/auth.py": None, "AuthService.authenticate": "query_user"}
    assert response.summary["included_members"] == 2


def test_impact_limits_and_filters(query_engine: QueryEngine) -> None:
    limited = run(query_engine, type="FIND_IMPACT", target="query_user", max_depth=2)
    assert [item.depth for item in limited.results] == [1, 2] and limited.limit_reached == "max_depth"
    truncated = run(query_engine, type="FIND_IMPACT", target="query_user", max_results=2)
    assert (truncated.total, truncated.returned, truncated.truncated) == (5, 2, True)
    files_only = run(query_engine, type="FIND_IMPACT", target="query_user", node_type="file")
    assert [item.node.qualified_name for item in files_only.results] == ["backend/main.py"]


# -- cycles, orphans, unresolved -------------------------------------------------------------------------


def test_cycles(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_CYCLES")
    (item,) = response.results
    assert item.kind == "cycle" and item.size == 2 and item.cycle_kind.value == "files"
    assert item.description == "backend/cycle_a.py -imports-> backend/cycle_b.py -imports-> backend/cycle_a.py"
    assert [step.name for step in item.cycle] == ["backend/cycle_a.py", "backend/cycle_b.py", "backend/cycle_a.py"]
    assert run(query_engine, type="FIND_CYCLES", filters={"directory": "frontend"}).total == 0
    calls = run(query_engine, type="FIND_CYCLES", options={"cycle_kind": "calls"})
    assert [item.description for item in calls.results] == ["ping -calls-> pong -calls-> ping"]


def test_orphans(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_ORPHANS", max_results=100)
    assert {"auth_routes", "authorization", "BillingService", "backend/helpers.py"} <= set(names(response))
    assert all(item.status == "potentially_orphaned" for item in response.results)
    assert "not proof of dead code" in response.notes[0]
    classes = run(query_engine, type="FIND_ORPHANS", node_type="class")
    assert names(classes) == ["SuperAdmin", "BillingService"]


def test_unresolved_relationships(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_UNRESOLVED")
    assert names(response) == ["text.lower", "password.encode", "mystery_call"]
    item = response.results[2]
    assert (item.node.qualified_name, item.location.file_path, item.location.lines) == (
        "AuthService.check", "backend/services/auth.py", [14])
    assert item.resolution is TargetResolution.UNRESOLVED and item.depth is None
    assert names(run(query_engine, type="FIND_UNRESOLVED", target="mystery")) == ["mystery_call"]
    assert names(run(query_engine, type="FIND_UNRESOLVED", filters={"directory": "backend/services"})) == [
        "password.encode", "mystery_call"]
    assert response.summary["by_target_name"] == {"text.lower": 1, "password.encode": 1, "mystery_call": 1}


def test_query_results_have_node_types(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="FIND_CHILDREN", target="backend/models.py")
    assert {item.node.node_type for item in response.results} == {NodeType.CLASS}


def test_reason_cites_a_line_of_the_main_relationship(make_repo: Callable[..., Path], graph_service: GraphService) -> None:
    root = make_repo({"models.py": "class Result:\n    pass\n\n\ndef make() -> Result:\n    x = 1\n    return Result()\n"})
    engine = QueryEngine(graph_service.build(str(root)).query)
    (item,) = run(engine, type="FIND_DEPENDENTS", target="Result", max_depth=1).results
    assert item.relationships == [EdgeType.CALLS, EdgeType.REFERENCES]
    assert item.location.lines == [5, 7]  # the annotation and the call
    assert item.reason == "make -calls-> Result at models.py:7"
