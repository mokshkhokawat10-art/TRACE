"""Phase 3: graph indexes and the read-only query engine."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from app.core.exceptions import InvalidQueryError, NodeNotFoundError
from app.graph.query import GraphQueryService
from app.models.enums import CycleKind, EdgeType, NodeType
from app.services.graph_service import GraphBuild, GraphService
from graph_support import GRAPH_REPO, by_qualified_name, synthetic_graph


@pytest.fixture
def built(make_repo: Callable[..., Path], graph_service: GraphService) -> GraphBuild:
    return graph_service.build(str(make_repo(GRAPH_REPO)))


def node_id(built: GraphBuild, qualified_name: str) -> str:
    return by_qualified_name(built.graph, qualified_name).id


def names(result) -> list[str | None]:
    return [neighbor.node.qualified_name if neighbor.node else neighbor.edge.metadata.get("target_name")
            for neighbor in result.results]


# -- indexes and lookups ----------------------------------------------------------------


def test_lookup_by_id(built: GraphBuild) -> None:
    auth = by_qualified_name(built.graph, "AuthService")
    assert built.query.find_node(auth.id) == auth
    assert built.query.find_node("symbol_missing") is None


def test_lookup_by_file(built: GraphBuild) -> None:
    found = built.query.get_file_symbols("app/services/auth.py")
    assert [node.qualified_name for node in found.nodes] == [
        "AuthService", "AuthService.authenticate", "AuthService.validate", "unused_helper",
    ]
    assert built.graph.nodes_in_file("app/services/auth.py")[0].node_type is NodeType.FILE
    assert built.query.get_file_symbols("nope.py").total == 0


def test_lookup_by_name_and_qualified_name(built: GraphBuild) -> None:
    assert [n.qualified_name for n in built.query.find_symbol("authenticate").nodes] == ["AuthService.authenticate"]
    assert built.query.find_qualified_symbol("AuthService.validate").total == 1
    assert built.query.find_symbol("auth.py").total == 0  # files are not symbols


def test_lookup_by_type(built: GraphBuild) -> None:
    classes = built.query.search(node_type=NodeType.CLASS)
    assert {node.name for node in classes.nodes} == {"AuthService", "User", "AdminUser"}
    methods = built.query.search(node_type=NodeType.METHOD, file_path="app/models.py")
    assert [node.qualified_name for node in methods.nodes] == ["User.save"]


def test_search_requires_a_filter_and_respects_max_results(built: GraphBuild) -> None:
    with pytest.raises(InvalidQueryError):
        built.query.search()
    result = built.query.search(node_type=NodeType.FUNCTION, max_results=2)
    assert len(result.nodes) == 2 and result.truncated and result.total > 2


# -- neighbors ---------------------------------------------------------------------------


def test_children_and_parents(built: GraphBuild) -> None:
    auth = node_id(built, "AuthService")
    assert names(built.query.get_children(auth)) == ["AuthService.authenticate", "AuthService.validate"]
    assert names(built.query.get_parents(auth)) == ["app/services/auth.py"]
    assert names(built.query.get_parents(node_id(built, "app/services/auth.py"))) == ["app/services"]
    assert built.query.get_parents(built.graph.repository_id).total == 0


def test_callers_and_callees(built: GraphBuild) -> None:
    authenticate = node_id(built, "AuthService.authenticate")
    assert names(built.query.find_callers(authenticate)) == ["handle_login"]
    callees = built.query.find_callees(authenticate)
    assert set(names(callees)) == {"AuthService.validate", "database_query", "hashlib.sha256",
                                   "hashlib.sha256(username.encode()).hexdigest", "username.encode"}
    unresolved = next(n for n in callees.results if n.edge.metadata.get("target_name") == "username.encode")
    assert unresolved.node is None and not unresolved.edge.resolved


def test_module_level_callers_are_files(built: GraphBuild) -> None:
    callers = built.query.find_callers(node_id(built, "create_app"))
    assert names(callers) == ["app/main.py"]


def test_dependencies_and_dependents(built: GraphBuild) -> None:
    auth_file = node_id(built, "app/services/auth.py")
    dependencies = built.query.find_dependencies(auth_file)
    assert {"app/database.py", "app/models.py", "hashlib"} <= set(names(dependencies))
    dependents = built.query.find_dependents(auth_file)
    assert set(names(dependents)) == {"app/routes.py"}
    assert {n.edge.relationship_type for n in dependents.results} == {EdgeType.IMPORTS, EdgeType.DEPENDS_ON}

    query_function = node_id(built, "database_query")
    assert names(built.query.find_dependents(query_function)) == ["AuthService.authenticate"]


def test_subclasses_and_base_classes(built: GraphBuild) -> None:
    user = node_id(built, "User")
    assert names(built.query.find_subclasses(user)) == ["AdminUser"]
    assert names(built.query.find_base_classes(node_id(built, "AdminUser"))) == ["User"]


def test_outgoing_and_incoming_filters(built: GraphBuild) -> None:
    routes = node_id(built, "app/routes.py")
    everything = built.query.get_outgoing(routes)
    only_defines = built.query.get_outgoing(routes, {EdgeType.DEFINES})
    assert only_defines.total < everything.total
    assert set(names(only_defines)) == {"register_routes", "handle_login", "logout", "HANDLERS"}
    assert built.query.get_incoming(routes, {EdgeType.CONTAINS}).total == 1


def test_neighbor_results_are_bounded(built: GraphBuild) -> None:
    result = built.query.get_children(built.graph.repository_id, max_results=1)
    assert len(result.results) == 1 and result.truncated and result.total == 2  # app/ and README.md


def test_unknown_nodes_raise(built: GraphBuild) -> None:
    with pytest.raises(NodeNotFoundError):
        built.query.find_callers("symbol_does_not_exist")


# -- path finding ------------------------------------------------------------------------


def test_direct_path(built: GraphBuild) -> None:
    path = built.query.find_path(node_id(built, "AuthService.authenticate"), node_id(built, "database_query"))
    assert path.found and path.length == 1
    assert path.description == "AuthService.authenticate -calls-> database_query"


def test_multi_hop_call_path(built: GraphBuild) -> None:
    path = built.query.find_path(node_id(built, "app/main.py"), node_id(built, "database_query"),
                                 relationship_types=[EdgeType.CALLS])
    assert path.found and path.length == 5
    assert [node.qualified_name for node in path.nodes] == [
        "app/main.py", "create_app", "register_routes", "handle_login", "AuthService.authenticate", "database_query",
    ]
    assert all(edge.relationship_type is EdgeType.CALLS for edge in path.edges)
    assert [edge.source_id for edge in path.edges] == [node.id for node in path.nodes[:-1]]


def test_shortest_path_uses_any_relationship_by_default(built: GraphBuild) -> None:
    path = built.query.find_path(node_id(built, "app/main.py"), node_id(built, "database_query"))
    assert path.found and path.length == 4  # shorter than the 5-call chain, through file relationships


def test_dependency_path_between_files(built: GraphBuild) -> None:
    path = built.query.find_dependency_path(node_id(built, "app/main.py"), node_id(built, "app/database.py"))
    assert path.found and [node.qualified_name for node in path.nodes] == [
        "app/main.py", "app/routes.py", "app/services/auth.py", "app/database.py",
    ]
    assert {edge.relationship_type for edge in path.edges} <= {EdgeType.IMPORTS, EdgeType.DEPENDS_ON}


def test_no_path(built: GraphBuild) -> None:
    path = built.query.find_path(node_id(built, "database_query"), node_id(built, "create_app"))
    assert not path.found and path.limit_reached is None and path.nodes == [] and path.edges == []


def test_path_to_itself(built: GraphBuild) -> None:
    create_app = node_id(built, "create_app")
    path = built.query.find_path(create_app, create_app)
    assert path.found and path.length == 0 and [node.id for node in path.nodes] == [create_app]


def test_path_through_cycles_terminates() -> None:
    query = GraphQueryService(synthetic_graph([("a", "b"), ("b", "c"), ("c", "a"), ("c", "d")]))
    assert query.find_path("a", "d").length == 3
    assert not query.find_path("d", "a").found  # d has no outgoing edges


def test_path_max_depth() -> None:
    chain = [(f"n{i}", f"n{i + 1}") for i in range(10)]
    query = GraphQueryService(synthetic_graph(chain))
    assert query.find_path("n0", "n10", max_depth=10).found
    limited = query.find_path("n0", "n10", max_depth=9)
    assert not limited.found and limited.limit_reached == "max_depth"


def test_path_max_nodes() -> None:
    star = [("hub", f"leaf{i}") for i in range(50)] + [("leaf49", "goal")]
    query = GraphQueryService(synthetic_graph(star))
    limited = query.find_path("hub", "goal", max_nodes=10)
    assert not limited.found and limited.limit_reached == "max_nodes" and limited.explored_nodes <= 10
    assert query.find_path("hub", "goal", max_nodes=100).found


def test_path_limits_are_validated(built: GraphBuild) -> None:
    a = node_id(built, "create_app")
    for kwargs in ({"max_depth": 0}, {"max_depth": 51}, {"max_nodes": 0}, {"max_nodes": True}):
        with pytest.raises(InvalidQueryError):
            built.query.find_path(a, a, **kwargs)


# -- impact ------------------------------------------------------------------------------


def test_direct_impact(built: GraphBuild) -> None:
    impact = built.query.get_impact(node_id(built, "database_query"), max_depth=1)
    assert [item.node.qualified_name for item in impact.potential_impact] == ["AuthService.authenticate"]
    assert impact.potential_impact[0].relationship_type is EdgeType.CALLS
    assert impact.limit_reached == "max_depth"  # handle_login lies one level further
    assert "not a guarantee" in impact.note


def test_multi_level_impact(built: GraphBuild) -> None:
    impact = built.query.get_impact(node_id(built, "database_query"), max_depth=10)
    by_name = {item.node.qualified_name: item for item in impact.potential_impact}
    assert [by_name[name].depth for name in ("AuthService.authenticate", "handle_login", "register_routes",
                                            "create_app", "app/main.py")] == [1, 2, 3, 4, 5]
    path = by_name["create_app"].path
    assert [built.graph.node(node).qualified_name for node in path] == [
        "create_app", "register_routes", "handle_login", "AuthService.authenticate", "database_query",
    ]
    assert impact.limit_reached is None and impact.by_depth[1] == 1


def test_impact_of_a_class_includes_callers_of_its_members() -> None:
    # Service contains run; client calls only Service.run, never Service itself.
    query = GraphQueryService(synthetic_graph([
        ("Service", "run", EdgeType.CONTAINS), ("client", "run"), ("app", "client"), ("factory", "Service"),
    ]))
    impact = query.get_impact("Service")
    assert {item.node.id: item.depth for item in impact.potential_impact} == {"factory": 1, "client": 1, "app": 2}
    assert impact.included_members == 1
    assert next(item for item in impact.potential_impact if item.node.id == "client").path == ["client", "run"]
    without = query.get_impact("Service", include_members=False)
    assert {item.node.id for item in without.potential_impact} == {"factory"}


def test_impact_of_a_file_covers_importers(built: GraphBuild) -> None:
    impact = built.query.get_impact(node_id(built, "app/database.py"), max_depth=1)
    found = {item.node.qualified_name: item.relationship_type for item in impact.potential_impact}
    assert found["app/services/auth.py"] in (EdgeType.IMPORTS, EdgeType.DEPENDS_ON)
    assert "AuthService.authenticate" in found  # calls database_query, defined in the file


def test_impact_traversal_limits() -> None:
    fan_in = [(f"caller{i}", "target") for i in range(30)] + [(f"outer{i}", f"caller{i}") for i in range(30)]
    query = GraphQueryService(synthetic_graph(fan_in))
    bounded = query.get_impact("target", max_nodes=10)
    assert bounded.total_affected == 9 and bounded.limit_reached == "max_nodes"
    truncated = query.get_impact("target", max_results=5)
    assert truncated.total_affected == 60 and len(truncated.potential_impact) == 5 and truncated.truncated
    with pytest.raises(InvalidQueryError):
        query.get_impact("target", max_results=0)


def test_impact_in_cycles_terminates() -> None:
    query = GraphQueryService(synthetic_graph([("a", "b"), ("b", "c"), ("c", "a")]))
    impact = query.get_impact("a", max_depth=50)
    assert {item.node.id for item in impact.potential_impact} == {"b", "c"}


# -- cycles ------------------------------------------------------------------------------


def test_no_cycles() -> None:
    query = GraphQueryService(synthetic_graph([("a", "b"), ("b", "c"), ("a", "c")]))
    assert query.find_cycles(CycleKind.CALLS).total == 0


def test_simple_cycle(built: GraphBuild) -> None:
    report = built.query.find_cycles(CycleKind.IMPORTS)
    assert report.total == 1
    group = report.groups[0]
    assert {node.file_path for node in group.nodes} == {"app/cycle_a.py", "app/cycle_b.py"}
    assert group.description == "app/cycle_a.py -imports-> app/cycle_b.py -imports-> app/cycle_a.py"
    assert group.cycle[0] == group.cycle[-1]
    calls = built.query.find_cycles(CycleKind.CALLS)
    assert [g.description for g in calls.groups] == ["ping -calls-> pong -calls-> ping"]


def test_multiple_cycles_and_recursion() -> None:
    edges = [("x", "y"), ("y", "x"), ("p", "q"), ("q", "r"), ("r", "p"), ("r", "s"), ("f", "f")]
    report = GraphQueryService(synthetic_graph(edges)).find_cycles(CycleKind.CALLS)
    groups = {tuple(sorted(node.id for node in group.nodes)): group for group in report.groups}
    assert set(groups) == {("x", "y"), ("p", "q", "r"), ("f",)}
    assert groups[("p", "q", "r")].cycle == ["p", "q", "r", "p"]
    assert groups[("f",)].cycle == ["f", "f"]  # recursion is a one-node cycle
    assert [group.size for group in report.groups] == [3, 2, 1]


def test_large_cycle_does_not_recurse() -> None:
    ring = [(f"n{i}", f"n{(i + 1) % 5000}") for i in range(5000)]
    report = GraphQueryService(synthetic_graph(ring)).find_cycles(CycleKind.CALLS)
    assert report.total == 1 and report.groups[0].size == 5000 and len(report.groups[0].cycle) == 5001


def test_graph_works_normally_with_cycles(built: GraphBuild) -> None:
    ping = node_id(built, "ping")
    assert names(built.query.find_callees(ping)) == ["pong"]
    assert built.query.find_path(ping, node_id(built, "pong")).length == 1


# -- potential orphans -------------------------------------------------------------------


def test_potential_orphans(built: GraphBuild) -> None:
    report = built.query.find_potential_orphans()
    found = {item.node.qualified_name for item in report.potentially_orphaned}
    assert found == {"unused_helper", "User.save", "AdminUser", "lonely", "app/tools/orphan_tool.py"}
    assert "not proof of dead code" in report.note
    assert report.excluded["decorated"] == 1  # ``handler``
    assert report.excluded["entry_point_or_package"] >= 1  # main.py and __init__.py files


def test_orphans_never_include_used_symbols(built: GraphBuild) -> None:
    found = {item.node.qualified_name for item in built.query.find_potential_orphans().potentially_orphaned}
    # called, inherited from, registered as a value, decorator, or mutually recursive
    assert not found & {"create_app", "User", "logout", "cached", "ping", "pong", "database_query"}


def test_orphan_exclusions() -> None:
    query = GraphQueryService(synthetic_graph([], extra_nodes=["__init__", "test_login", "main", "helper"]))
    found = {item.node.id for item in query.find_potential_orphans().potentially_orphaned}
    assert found == {"helper"}


# -- statistics --------------------------------------------------------------------------


def test_statistics(built: GraphBuild) -> None:
    stats = built.query.get_statistics()
    graph = built.graph
    assert stats.total_nodes == graph.node_count == sum(stats.nodes_by_type.values())
    assert stats.total_edges == graph.edge_count == sum(stats.edges_by_type.values())
    assert stats.files == len(GRAPH_REPO) and stats.directories == 3
    assert stats.symbols == stats.total_nodes - stats.files - stats.directories - 1
    assert stats.resolved_edges + stats.unresolved_edges + stats.external_edges == stats.total_edges
    assert stats.unresolved_edges >= 2 and stats.external_edges >= 2
    assert stats.cycles_by_kind == {"imports": 1, "files": 1, "calls": 1, "symbols": 1}
    assert stats.cycle_count == 2
    assert stats.potentially_orphaned == 5
    # The cycle pair and the main call chain are separate code clusters; orphan_tool.py is a third.
    assert stats.connected_components >= 3 and stats.largest_component > 10


def test_statistics_are_cached(built: GraphBuild) -> None:
    assert built.query.get_statistics() is built.query.get_statistics()
