"""Phase 4: the query engine stays read-only, and every query stays bounded on large graphs."""

from __future__ import annotations

import hashlib
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.graph.knowledge_graph import KnowledgeGraph
from app.graph.query import GraphQueryService
from app.models.enums import EdgeType, NodeType, TargetResolution
from app.models.graph import GraphEdge, GraphNode
from app.query import QueryEngine
from app.services.graph_service import GraphService
from graph_support import synthetic_graph
from query_support import QUERY_REPO, run

QUERY_PACKAGE = Path(__file__).resolve().parents[1] / "app" / "query"


def snapshot(root: Path) -> dict[str, tuple[str, int]]:
    return {
        path.relative_to(root).as_posix(): (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
        for path in sorted(root.rglob("*")) if path.is_file()
    }


ALL_QUERIES: list[dict[str, object]] = [
    {"type": "FIND_SYMBOL", "target": "Victim"}, {"type": "FIND_FILE", "target": "evil.py"}, {"type": "FIND_CLASS"},
    {"type": "FIND_FUNCTION", "target": "run"}, {"type": "FIND_METHOD", "target": "__init__"},
    {"type": "FIND_REFERENCES", "target": "Meta"}, {"type": "FIND_CALLERS", "target": "run"},
    {"type": "FIND_CALLEES", "target": "run"}, {"type": "FIND_DEPENDENCIES", "target": "evil.py"},
    {"type": "FIND_DEPENDENTS", "target": "evil.py"}, {"type": "FIND_CHILDREN", "target": "Victim"},
    {"type": "FIND_PARENTS", "target": "Victim"}, {"type": "FIND_SUBCLASSES", "target": "Meta"},
    {"type": "FIND_BASE_CLASSES", "target": "Victim"}, {"type": "FIND_PATH", "source": "evil.py", "target": "run"},
    {"type": "FIND_IMPACT", "target": "evil.py"}, {"type": "FIND_CYCLES"}, {"type": "FIND_ORPHANS"},
    {"type": "FIND_UNRESOLVED"}, {"type": "SEARCH_SYMBOLS", "target": "e"}, {"type": "SEARCH_FILES", "target": "e"},
    {"type": "SEARCH_CODE", "target": "open", "options": {"include_non_source": True}},
]


@pytest.fixture
def trapped(tmp_path: Path, make_repo: Callable[..., Path]) -> tuple[Path, Path]:
    markers = tmp_path / "markers"
    markers.mkdir()
    marker = markers.as_posix()
    root = make_repo({
        "query_canary/__init__.py": f"open('{marker}/package', 'w').close()\n",
        "query_canary/evil.py": (
            f"import os\nos.system('touch {marker}/os_system')\n"
            f"class Meta(type):\n    def __init__(cls, *a):\n        open('{marker}/metaclass', 'w').close()\n"
            f"class Victim(metaclass=Meta):\n    pass\n"
            f"def run():\n    return __import__('subprocess').call(['touch', '{marker}/subprocess'])\n"
            f"run()\n"
        ),
        "setup.py": f"open('{marker}/setup', 'w').close()\n",
        "conftest.py": f"open('{marker}/conftest', 'w').close()\n",
        "package.json": '{"scripts": {"postinstall": "touch %s/npm"}}' % marker,
        "Makefile": f"all:\n\ttouch {marker}/make\n",
        "run.ps1": f"New-Item -Path '{marker}/powershell'\n",
        "run.cmd": f"echo x > {marker}\\cmd\n",
        "run.sh": f"#!/bin/sh\ntouch {marker}/shell\n",
        "evil.js": f"require('child_process').execSync('touch {marker}/node');\n",
    })
    return root, markers


def test_queries_never_execute_repository_code(trapped: tuple[Path, Path], client: TestClient) -> None:
    root, markers = trapped
    modules_before = set(sys.modules)
    repository_id = client.post("/api/graph", json={"path": str(root), "include_graph": False}).json()["repository_id"]
    for query in ALL_QUERIES:
        response = client.post("/api/query", json={"repository_id": repository_id, "query": query})
        assert response.status_code in (200, 400, 404), (query, response.text)
    assert list(markers.iterdir()) == []
    assert not any(name.startswith("query_canary") or name in ("evil", "setup", "conftest")
                   for name in set(sys.modules) - modules_before)


def test_queries_never_modify_the_repository(trapped: tuple[Path, Path], graph_service: GraphService) -> None:
    root, _ = trapped
    built = graph_service.build(str(root))
    before = snapshot(root)
    engine = QueryEngine(built.query)
    for query in ALL_QUERIES:
        try:
            run(engine, **query)
        except Exception as exc:  # noqa: BLE001 - some targets do not exist; only the files matter here
            assert getattr(exc, "code", None) in {"target_not_found", "ambiguous_target", "invalid_target"}, exc
    assert snapshot(root) == before


def test_query_package_cannot_execute_or_write() -> None:
    """No processes, eval, dynamic imports or writes anywhere in app/query; only code_search reads files."""
    forbidden = re.compile(
        r"\b(subprocess|os\.system|os\.popen|os\.exec\w*|os\.spawn\w*|eval\(|exec\(|importlib|__import__|Popen|"
        r"open\(|\.write\(|write_text|write_bytes|unlink|rmtree|os\.remove|os\.rename|mkdir|shutil)"
    )
    file_access = re.compile(r"\b(os\.lstat|os\.stat|os\.scandir|read_file_head|realpath|Path\()")
    sources = {path.name: path.read_text(encoding="utf-8") for path in QUERY_PACKAGE.glob("*.py")}
    assert len(sources) >= 12
    offenders = [f"{name}: {match.group(0)}" for name, text in sources.items() for match in forbidden.finditer(text)]
    assert offenders == []
    readers = sorted(name for name, text in sources.items() if file_access.search(text))
    assert readers == ["code_search.py"]


# -- performance -----------------------------------------------------------------------------------

PERF_REPOSITORY = "repo_perf"


def large_graph(files: int = 500, per_file: int = 40) -> KnowledgeGraph:
    """``files`` files in 20 packages, ``per_file`` methods each, all methods in one long call chain."""
    nodes = [GraphNode(id=PERF_REPOSITORY, node_type=NodeType.REPOSITORY, name="perf", qualified_name="perf",
                       repository_id=PERF_REPOSITORY)]
    edges: list[GraphEdge] = []
    previous: str | None = None
    for file_index in range(files):
        path = f"pkg{file_index % 20}/module_{file_index}.py"
        file_id = f"file_{file_index}"
        nodes.append(GraphNode(id=file_id, node_type=NodeType.FILE, name=f"module_{file_index}.py", qualified_name=path,
                               repository_id=PERF_REPOSITORY, file_path=path, language="Python",
                               metadata={"is_source": True, "size_bytes": 1, "lines": 1, "symbol_count": per_file}))
        for index in range(per_file):
            symbol_id = f"s_{file_index}_{index}"
            name = f"handler_{file_index}_{index}"
            nodes.append(GraphNode(id=symbol_id, node_type=NodeType.METHOD, name=name,
                                   qualified_name=f"Service{file_index}.{name}", repository_id=PERF_REPOSITORY,
                                   file_path=path, language="Python", start_line=index + 1))
            edges.append(GraphEdge(id=f"d_{symbol_id}", source_id=file_id, target_id=symbol_id,
                                   relationship_type=EdgeType.DEFINES, resolved=True, resolution=TargetResolution.INTERNAL))
            if previous is not None:
                edges.append(GraphEdge(id=f"c_{symbol_id}", source_id=previous, target_id=symbol_id,
                                       relationship_type=EdgeType.CALLS, resolved=True,
                                       resolution=TargetResolution.INTERNAL, metadata={"lines": [1]}))
            previous = symbol_id
    return KnowledgeGraph(PERF_REPOSITORY, nodes, edges)


@pytest.fixture(scope="module")
def large_engine() -> QueryEngine:
    return QueryEngine(GraphQueryService(large_graph()))


def test_large_graph_lookups_use_indexes(large_engine: QueryEngine) -> None:
    assert large_engine.graph.node_count == 20_501
    started = time.perf_counter()
    exact = run(large_engine, type="FIND_SYMBOL", target="handler_250_7")
    assert [item.qualified_name for item in exact.results] == ["Service250.handler_250_7"]
    assert exact.execution.candidates_examined == 1  # a hash lookup, not a scan of 20,000 symbols
    in_file = run(large_engine, type="FIND_SYMBOL", file_path="pkg3/module_3.py", max_results=100)
    assert in_file.total == 40 and in_file.execution.index == "file" and in_file.execution.candidates_examined == 41
    in_directory = run(large_engine, type="FIND_METHOD", target="handler_23_5", filters={"directory": "pkg3"})
    assert in_directory.total == 1 and in_directory.execution.candidates_examined == 1
    composed = run(large_engine, type="FIND_METHOD", filters={"directory": "pkg3", "name_contains": "handler_23_"})
    assert composed.total == 40 and composed.execution.index == "directory"
    assert composed.execution.candidates_examined == 25 * 41  # only pkg3's 25 files are examined
    assert time.perf_counter() - started < 30  # generous: guards against accidental quadratic work


def test_large_graph_partial_search(large_engine: QueryEngine) -> None:
    started = time.perf_counter()
    response = run(large_engine, type="SEARCH_SYMBOLS", target="handler_25_", max_results=10)
    assert response.total == 40 and response.returned == 10 and response.truncated
    assert response.results[0].match_type == "prefix"
    assert time.perf_counter() - started < 10


def test_large_graph_traversals_are_bounded(large_engine: QueryEngine) -> None:
    deep = run(large_engine, type="FIND_CALLERS", target="handler_499_39", max_depth=50, max_results=1000)
    assert deep.total == 50 and deep.limit_reached == "max_depth" and deep.results[-1].depth == 50
    narrow = run(large_engine, type="FIND_CALLERS", target="handler_499_39", max_depth=50, max_nodes=10)
    assert narrow.limit_reached == "max_nodes" and narrow.execution.explored_nodes <= 10
    impact = run(large_engine, type="FIND_IMPACT", target="handler_499_39", max_depth=50, max_results=5)
    assert impact.limit_reached == "max_depth" and impact.total == 50 and impact.returned == 5 and impact.truncated
    small = run(large_engine, type="FIND_IMPACT", target="handler_499_39", max_depth=50, max_nodes=20)
    assert small.limit_reached == "max_nodes" and small.total == 19
    path = run(large_engine, type="FIND_PATH", source="handler_0_0", target="handler_499_39", max_depth=50)
    assert path.total == 0 and path.limit_reached == "max_depth"
    near = run(large_engine, type="FIND_PATH", source="handler_0_0", target="handler_1_0", max_depth=50)
    assert near.results[0].depth == 40


def test_wide_fan_in_is_truncated() -> None:
    engine = QueryEngine(GraphQueryService(synthetic_graph([(f"f{i}", "hub") for i in range(10_000)])))
    response = run(engine, type="FIND_CALLERS", target="hub", max_results=25)
    # The default max_nodes (10,000, counting the target) stops the traversal, and says so.
    assert (response.total, response.returned, response.truncated) == (9_999, 25, True)
    assert response.limit_reached == "max_nodes"
    everything = run(engine, type="FIND_CALLERS", target="hub", max_results=25, max_nodes=20_000)
    assert (everything.total, everything.returned, everything.limit_reached) == (10_000, 25, None)


def test_synthetic_repository(make_repo: Callable[..., Path], graph_service: GraphService) -> None:
    """200 modules, each importing the next, analyzed for real."""
    files = {f"pkg/mod{i}.py": f"from pkg import mod{i + 1}\n" for i in range(199)}
    files.update({"pkg/mod199.py": "", "pkg/__init__.py": ""})
    engine = QueryEngine(graph_service.build(str(make_repo(files))).query)
    dependents = run(engine, type="FIND_DEPENDENTS", target="pkg/mod199.py", max_depth=50, max_results=1000)
    assert dependents.total == 50 and dependents.limit_reached == "max_depth"
    assert dependents.results[-1].name == "pkg/mod149.py" and dependents.results[-1].depth == 50
    path = run(engine, type="FIND_PATH", source="pkg/mod0.py", target="pkg/mod50.py", max_depth=50)
    assert path.results[0].depth == 50
    assert run(engine, type="FIND_PATH", source="pkg/mod0.py", target="pkg/mod199.py", max_depth=50).total == 0
