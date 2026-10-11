"""Phase 3: the graph layer stays read-only, and traversals stay bounded on large graphs."""

from __future__ import annotations

import hashlib
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path

from fastapi.testclient import TestClient

from app.graph.query import GraphQueryService
from app.models.enums import CycleKind, EdgeType, NodeType
from app.services.graph_service import GraphService
from graph_support import GRAPH_REPO, synthetic_graph

GRAPH_PACKAGE = Path(__file__).resolve().parents[1] / "app" / "graph"


def snapshot(root: Path) -> dict[str, tuple[str, int]]:
    return {
        path.relative_to(root).as_posix(): (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
        for path in sorted(root.rglob("*")) if path.is_file()
    }


def test_building_and_querying_never_execute_repository_code(
    tmp_path: Path, make_repo: Callable[..., Path], client: TestClient
) -> None:
    markers = tmp_path / "markers"
    markers.mkdir()
    marker = markers.as_posix()
    root = make_repo({
        "graph_canary/__init__.py": f"open('{marker}/package', 'w').close()\n",
        "graph_canary/evil.py": (
            f"import os\nos.system('touch {marker}/os_system')\n"
            f"class Meta(type):\n    def __init__(cls, *a):\n        open('{marker}/metaclass', 'w').close()\n"
            f"class Victim(metaclass=Meta):\n    pass\n"
            f"HANDLERS = {{'x': lambda: open('{marker}/lambda', 'w')}}\n"
        ),
        "setup.py": f"open('{marker}/setup', 'w').close()\n",
        "package.json": '{"scripts": {"postinstall": "touch %s/npm"}}' % marker,
        "Makefile": f"all:\n\ttouch {marker}/make\n",
        "run.ps1": f"New-Item -Path '{marker}/powershell'\n",
        "run.cmd": f"echo x > {marker}\\cmd\n",
        "evil.js": f"require('child_process').execSync('touch {marker}/node');\n",
    })
    modules_before = set(sys.modules)

    built = client.post("/api/graph", json={"path": str(root)}).json()
    repository_id = built["repository_id"]
    for endpoint in ("statistics", "cycles", "orphans"):
        assert client.get(f"/api/graph/{endpoint}", params={"repository_id": repository_id}).status_code == 200
    victim = client.get("/api/graph/search", params={"repository_id": repository_id, "name": "Victim"}).json()
    client.get(f"/api/graph/impact/{victim['nodes'][0]['id']}", params={"repository_id": repository_id})

    assert list(markers.iterdir()) == []
    assert not any(name.startswith("graph_canary") for name in set(sys.modules) - modules_before)


def test_graph_building_does_not_modify_the_repository(
    make_repo: Callable[..., Path], graph_service: GraphService
) -> None:
    root = make_repo(GRAPH_REPO)
    before = snapshot(root)
    built = graph_service.build(str(root))
    built.query.get_statistics()
    built.query.find_potential_orphans()
    assert snapshot(root) == before


def test_graph_package_has_no_execution_or_file_access() -> None:
    """The graph layer converts analysis results only: no processes, eval, imports or file reads."""
    forbidden = re.compile(r"\b(subprocess|os\.system|os\.popen|eval\(|exec\(|importlib|__import__|open\(|Popen)")
    sources = list(GRAPH_PACKAGE.glob("*.py"))
    assert len(sources) >= 8
    offenders = [f"{path.name}: {match.group(0)}" for path in sources
                 for match in forbidden.finditer(path.read_text(encoding="utf-8"))]
    assert offenders == []


def test_large_synthetic_graph_queries_are_bounded() -> None:
    # 20,000 functions: a 10,000-long call chain plus a 10,000-wide fan-in on its first node.
    chain = [(f"c{i}", f"c{i + 1}") for i in range(9_999)]
    fan_in = [(f"f{i}", "c0") for i in range(10_000)]
    started = time.perf_counter()
    graph = synthetic_graph(chain + fan_in)
    query = GraphQueryService(graph)
    assert graph.node_count == 20_001 and graph.edge_count == 19_999

    path = query.find_path("c0", "c9999", max_depth=50)
    assert not path.found and path.limit_reached == "max_depth" and path.explored_nodes <= 51
    assert query.find_path("c0", "c40", max_depth=50).length == 40

    impact = query.get_impact("c0", max_nodes=1_000, max_results=10)
    assert impact.limit_reached == "max_nodes" and impact.total_affected == 999 and len(impact.potential_impact) == 10
    callers = query.find_callers("c0", max_results=25)
    assert callers.total == 10_000 and len(callers.results) == 25

    assert query.find_cycles(CycleKind.CALLS).total == 0
    stats = query.get_statistics()
    assert stats.total_nodes == 20_001 and stats.connected_components == 1
    assert time.perf_counter() - started < 60  # generous: guards against accidental quadratic work


def test_indexes_answer_lookups_without_scanning() -> None:
    graph = synthetic_graph([(f"a{i}", f"b{i}") for i in range(5_000)])
    assert graph.node("a4999").name == "a4999"
    assert [node.id for node in graph.nodes_named("b17")] == ["b17"]
    assert len(graph.nodes_in_file("synthetic.py")) == 10_000
    assert len(graph.nodes_of_type(NodeType.FUNCTION)) == 10_000
    assert [edge.target_id for edge in graph.outgoing("a42")] == ["b42"]
    assert [edge.source_id for edge in graph.incoming("b42")] == ["a42"]
    assert len(graph.edges_of_type(EdgeType.CALLS)) == 5_000
    assert graph.edge("edge_42").target_id == "b42" and graph.edge("edge_missing") is None


def test_synthetic_repository(make_repo: Callable[..., Path], graph_service: GraphService) -> None:
    """300 modules, each importing and calling the next."""
    files = {f"pkg/mod{i}.py": f"from pkg import mod{i + 1}\n\n\ndef f{i}():\n    return mod{i + 1}.f{i + 1}()\n"
             for i in range(299)}
    files["pkg/mod299.py"] = "def f299():\n    return 299\n"
    files["pkg/__init__.py"] = ""
    built = graph_service.build(str(make_repo(files)))
    graph, query = built.graph, built.query

    first = graph.nodes_with_qualified_name("pkg/mod0.py")[0]
    last = graph.nodes_with_qualified_name("pkg/mod299.py")[0]
    assert graph.count_of_edges(EdgeType.CALLS) == 299 and graph.count_of_edges(EdgeType.IMPORTS) == 299
    assert not query.find_dependency_path(first.id, last.id, max_depth=50).found
    target = graph.nodes_with_qualified_name("pkg/mod50.py")[0]
    assert query.find_dependency_path(first.id, target.id, max_depth=50).length == 50
    impact = query.get_impact(last.id, max_depth=50, max_results=5)
    assert impact.limit_reached == "max_depth" and impact.truncated
