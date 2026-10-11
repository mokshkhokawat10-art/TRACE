"""Phase 3: building the knowledge graph from the Phase 1/2 analysis."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from pathlib import Path

import pytest

from app.core.exceptions import InvalidGraphError
from app.graph import ids
from app.graph.knowledge_graph import KnowledgeGraph
from app.graph.store import GraphStore
from app.graph.serialization import serialize
from app.models.enums import EdgeType, NodeType, TargetResolution
from app.models.graph import GraphEdge, GraphNode
from app.services.graph_service import GraphBuild, GraphService
from graph_support import GRAPH_REPO, by_qualified_name


@pytest.fixture
def built(make_repo: Callable[..., Path], graph_service: GraphService) -> GraphBuild:
    return graph_service.build(str(make_repo(GRAPH_REPO)))


def edges_between(graph: KnowledgeGraph, relationship: EdgeType, source: GraphNode) -> dict[str, GraphEdge]:
    """Outgoing edges keyed by target qualified name, or ``<resolution>:<target_name>``."""
    found: dict[str, GraphEdge] = {}
    for edge in graph.outgoing(source.id, {relationship}):
        target = graph.node(edge.target_id) if edge.target_id else None
        key = target.qualified_name if target else f"{edge.resolution.value}:{edge.metadata['target_name']}"
        found[key] = edge
    return found


def test_repository_node(built: GraphBuild) -> None:
    graph = built.graph
    repository = graph.repository
    assert repository.node_type is NodeType.REPOSITORY
    assert repository.id == graph.repository_id == ids.repository_id(repository.metadata["path"])
    assert repository.name == "repo"
    assert repository.metadata["total_files"] == len(GRAPH_REPO)
    assert graph.nodes_of_type(NodeType.REPOSITORY) == (repository,)


def test_directory_nodes_and_containment(built: GraphBuild) -> None:
    graph = built.graph
    directories = {node.qualified_name for node in graph.nodes_of_type(NodeType.DIRECTORY)}
    assert directories == {"app", "app/services", "app/tools"}

    app_dir = by_qualified_name(graph, "app")
    assert [edge.source_id for edge in graph.incoming(app_dir.id, {EdgeType.CONTAINS})] == [graph.repository_id]
    children = {graph.node(edge.target_id).qualified_name for edge in graph.outgoing(app_dir.id, {EdgeType.CONTAINS})}
    assert {"app/services", "app/tools", "app/main.py", "app/models.py"} <= children
    readme = by_qualified_name(graph, "README.md")
    assert graph.incoming(readme.id, {EdgeType.CONTAINS})[0].source_id == graph.repository_id  # root-level file


def test_file_nodes(built: GraphBuild) -> None:
    graph = built.graph
    files = graph.nodes_of_type(NodeType.FILE)
    assert {node.file_path for node in files} == set(GRAPH_REPO)
    auth = by_qualified_name(graph, "app/services/auth.py")
    assert auth.id == ids.file_id("app/services/auth.py")
    assert auth.language == "Python" and auth.name == "auth.py"
    assert auth.metadata["is_source"] is True and auth.metadata["symbol_count"] == 4
    assert by_qualified_name(graph, "README.md").metadata["is_source"] is False


def test_symbol_nodes_keep_phase2_identity(built: GraphBuild, make_repo: Callable[..., Path], service) -> None:
    graph = built.graph
    analysis = service.analyze(str(make_repo(GRAPH_REPO, name="again")))
    symbol = next(s for s in analysis.symbols if s.qualified_name == "AuthService.authenticate")
    node = graph.node(symbol.id)  # Phase 2 ids are reused; they depend only on the relative path

    assert node is not None and node.node_type is NodeType.METHOD
    assert (node.name, node.language, node.file_path) == ("authenticate", "Python", "app/services/auth.py")
    assert (node.start_line, node.end_line, node.start_column) == (8, 11, 4)
    assert node.metadata["parent_id"] == by_qualified_name(graph, "AuthService").id
    assert node.metadata["symbol_type"] == "method"
    assert [p["name"] for p in node.metadata["parameters"]] == ["self", "username", "password"]
    assert node.metadata["metrics"]["parameter_count"] == 2


def test_symbol_types_map_to_node_types(built: GraphBuild) -> None:
    graph = built.graph
    assert by_qualified_name(graph, "AuthService").node_type is NodeType.CLASS
    assert by_qualified_name(graph, "create_app").node_type is NodeType.FUNCTION
    handlers = by_qualified_name(graph, "HANDLERS")
    assert handlers.node_type is NodeType.VARIABLE and handlers.metadata["symbol_type"] == "constant"


def test_hierarchy_edges(built: GraphBuild) -> None:
    graph = built.graph
    auth_file = by_qualified_name(graph, "app/services/auth.py")
    auth_class = by_qualified_name(graph, "AuthService")

    defines = edges_between(graph, EdgeType.DEFINES, auth_file)
    assert set(defines) == {"AuthService", "unused_helper"}  # top-level symbols only
    assert set(edges_between(graph, EdgeType.CONTAINS, auth_class)) == {"AuthService.authenticate", "AuthService.validate"}
    assert graph.count_of_edges(EdgeType.PARENT_OF) == 0  # nesting is recorded once, as ``contains``


def test_import_edges(built: GraphBuild) -> None:
    graph = built.graph
    imports = edges_between(graph, EdgeType.IMPORTS, by_qualified_name(graph, "app/services/auth.py"))

    assert imports["app/database.py"].resolved and imports["app/database.py"].metadata["specifiers"] == ["app.database"]
    assert imports["app/database.py"].metadata["lines"] == [3]
    external = imports["external:hashlib"]
    assert external.target_id is None and not external.resolved and external.resolution is TargetResolution.EXTERNAL


def test_import_edges_match_phase1(built: GraphBuild, make_repo: Callable[..., Path], service) -> None:
    analysis = service.analyze(str(make_repo(GRAPH_REPO, name="phase1")))
    phase1 = {(r.source, r.target) for r in analysis.relationships if r.type.value == "imports"}
    graph = built.graph
    graph_imports = {
        (graph.node(edge.source_id).file_path, graph.node(edge.target_id).file_path)
        for edge in graph.edges_of_type(EdgeType.IMPORTS) if edge.resolved
    }
    assert graph_imports == phase1


def test_call_inheritance_and_use_edges(built: GraphBuild) -> None:
    graph = built.graph
    calls = edges_between(graph, EdgeType.CALLS, by_qualified_name(graph, "handle_login"))
    assert calls["AuthService.authenticate"].confidence.value == "inferred"  # AuthService().authenticate
    assert calls["AuthService"].confidence.value == "confirmed"

    inherits = edges_between(graph, EdgeType.INHERITS, by_qualified_name(graph, "AdminUser"))
    assert set(inherits) == {"User"}
    assert "logout" in edges_between(graph, EdgeType.USES, by_qualified_name(graph, "app/routes.py"))
    assert "cached" in edges_between(graph, EdgeType.REFERENCES, by_qualified_name(graph, "handler"))


def test_unresolved_edges_stay_unresolved(built: GraphBuild) -> None:
    graph = built.graph
    calls = edges_between(graph, EdgeType.CALLS, by_qualified_name(graph, "AuthService.validate"))
    unresolved = calls["unresolved:external_function"]

    assert unresolved.target_id is None and unresolved.resolved is False
    assert unresolved.metadata == {"target_name": "external_function", "lines": [14]}
    assert calls["external:bool"].resolution is TargetResolution.EXTERNAL
    # No placeholder nodes are invented for unknown targets.
    assert not graph.nodes_named("external_function")


def test_duplicate_relationships_are_merged(built: GraphBuild) -> None:
    graph = built.graph
    calls = edges_between(graph, EdgeType.CALLS, by_qualified_name(graph, "AuthService.authenticate"))
    validate = calls["AuthService.validate"]
    assert validate.metadata["lines"] == [9, 10]  # two call sites, one edge
    keys = Counter((edge.relationship_type, edge.source_id, edge.target_id, edge.metadata.get("target_name"))
                   for edge in graph.edges())
    assert max(keys.values()) == 1
    assert len({edge.id for edge in graph.edges()}) == graph.edge_count


def test_depends_on_lists_its_evidence(built: GraphBuild) -> None:
    graph = built.graph
    depends = edges_between(graph, EdgeType.DEPENDS_ON, by_qualified_name(graph, "app/routes.py"))
    edge = depends["app/services/auth.py"]
    assert edge.metadata["evidence"] == {"calls": 2}  # AuthService() and AuthService().authenticate
    assert edge.confidence.value == "confirmed"
    # Same-file relationships never create a file dependency on itself.
    assert all(edge.source_id != edge.target_id for edge in graph.edges_of_type(EdgeType.DEPENDS_ON))


def test_every_node_belongs_to_the_repository(built: GraphBuild) -> None:
    graph = built.graph
    assert {node.repository_id for node in graph.nodes()} == {graph.repository_id}


def test_identical_graphs_for_identical_analyses(make_repo: Callable[..., Path], graph_service: GraphService) -> None:
    root = make_repo(GRAPH_REPO)
    first = graph_service.build(str(root)).graph
    second = graph_service.build(str(root)).graph

    assert serialize(first) == serialize(second)
    assert [node.id for node in first.nodes()] == [node.id for node in second.nodes()]
    assert [edge.id for edge in first.edges()] == [edge.id for edge in second.edges()]


def test_file_and_symbol_ids_do_not_depend_on_location(make_repo: Callable[..., Path], graph_service: GraphService) -> None:
    first = graph_service.build(str(make_repo(GRAPH_REPO, name="one"))).graph
    second = graph_service.build(str(make_repo(GRAPH_REPO, name="two"))).graph

    assert first.repository_id != second.repository_id  # a different repository on disk
    assert [n.id for n in first.nodes() if n.node_type is not NodeType.REPOSITORY] == \
        [n.id for n in second.nodes() if n.node_type is not NodeType.REPOSITORY]


def test_ids_are_not_random() -> None:
    assert ids.file_id("a/b.py") == ids.file_id("a/b.py") != ids.file_id("a/c.py")
    assert ids.directory_id("a") != ids.file_id("a")
    assert ids.edge_id(EdgeType.CALLS, "x", None, TargetResolution.UNRESOLVED, "f") != \
        ids.edge_id(EdgeType.CALLS, "x", None, TargetResolution.UNRESOLVED, "g")


def test_graph_rejects_mixed_repositories() -> None:
    repo = GraphNode(id="repo_a", node_type=NodeType.REPOSITORY, name="a", qualified_name="a", repository_id="repo_a")
    foreign = GraphNode(id="file_x", node_type=NodeType.FILE, name="x", qualified_name="x", repository_id="repo_b")
    with pytest.raises(InvalidGraphError, match="belongs to repository"):
        KnowledgeGraph("repo_a", [repo, foreign], [])


def test_graph_rejects_duplicates_and_dangling_edges() -> None:
    repo = GraphNode(id="repo_a", node_type=NodeType.REPOSITORY, name="a", qualified_name="a", repository_id="repo_a")
    with pytest.raises(InvalidGraphError, match="Duplicate node"):
        KnowledgeGraph("repo_a", [repo, repo], [])
    dangling = GraphEdge(id="e", source_id="repo_a", target_id="missing", relationship_type=EdgeType.CONTAINS,
                         resolved=True, resolution=TargetResolution.INTERNAL)
    with pytest.raises(InvalidGraphError, match="unknown node"):
        KnowledgeGraph("repo_a", [repo], [dangling])
    inconsistent = GraphEdge(id="e", source_id="repo_a", target_id=None, relationship_type=EdgeType.CALLS,
                             resolved=True, resolution=TargetResolution.INTERNAL)
    with pytest.raises(InvalidGraphError, match="disagree"):
        KnowledgeGraph("repo_a", [repo], [inconsistent])
    with pytest.raises(InvalidGraphError, match="no repository node"):
        KnowledgeGraph("repo_other", [], [])


def test_empty_repository(make_repo: Callable[..., Path], graph_service: GraphService) -> None:
    graph = graph_service.build(str(make_repo({}))).graph
    assert graph.node_count == 1 and graph.edge_count == 0


def test_store_keeps_the_most_recent_graphs() -> None:
    def graph(repository_id: str) -> KnowledgeGraph:
        node = GraphNode(id=repository_id, node_type=NodeType.REPOSITORY, name=repository_id,
                         qualified_name=repository_id, repository_id=repository_id)
        return KnowledgeGraph(repository_id, [node], [])

    store = GraphStore(capacity=2)
    store.put(graph("repo_a"))
    store.put(graph("repo_b"))
    assert store.get("repo_a") is not None  # now the most recently used
    store.put(graph("repo_c"))
    assert store.repository_ids() == ["repo_a", "repo_c"]  # repo_b was least recently used
    assert store.get("repo_b") is None
    replaced = store.put(graph("repo_a"))
    assert store.get("repo_a") is replaced and store.repository_ids() == ["repo_c", "repo_a"]
    with pytest.raises(ValueError):
        GraphStore(capacity=0)
