"""Shared fixtures for the Phase 3 knowledge-graph tests."""

from __future__ import annotations

from collections.abc import Iterable

from app.graph.knowledge_graph import KnowledgeGraph
from app.models.enums import EdgeType, NodeType, TargetResolution
from app.models.graph import GraphEdge, GraphNode

# main.py -> create_app -> register_routes -> handle_login -> AuthService.authenticate -> database_query
GRAPH_REPO = {
    "app/__init__.py": "",
    "app/main.py": (
        "from app.routes import register_routes\n"
        "\n"
        "\n"
        "def create_app():\n"
        "    register_routes()\n"
        "    return 'app'\n"
        "\n"
        "\n"
        "application = create_app()\n"
    ),
    "app/routes.py": (
        "from app.services.auth import AuthService\n"
        "\n"
        "\n"
        "def register_routes():\n"
        "    return handle_login('a', 'b')\n"
        "\n"
        "\n"
        "def handle_login(username, password):\n"
        "    return AuthService().authenticate(username, password)\n"
        "\n"
        "\n"
        "def logout():\n"
        "    return None\n"
        "\n"
        "\n"
        "HANDLERS = {'logout': logout}\n"
    ),
    "app/services/__init__.py": "",
    "app/services/auth.py": (
        "import hashlib\n"
        "\n"
        "from app.database import database_query\n"
        "from app.models import User\n"
        "\n"
        "\n"
        "class AuthService:\n"
        "    def authenticate(self, username, password):\n"
        "        self.validate(username)\n"
        "        self.validate(password)\n"
        "        return database_query(hashlib.sha256(username.encode()).hexdigest())\n"
        "\n"
        "    def validate(self, value):\n"
        "        external_function(value)\n"
        "        return bool(value)\n"
        "\n"
        "\n"
        "def unused_helper():\n"
        "    return User\n"
    ),
    "app/database.py": (
        "def cached(function):\n"
        "    return function\n"
        "\n"
        "\n"
        "@cached\n"
        "def handler():\n"
        "    return 1\n"
        "\n"
        "\n"
        "def database_query(name):\n"
        "    return name\n"
    ),
    "app/models.py": "class User:\n    def save(self):\n        return True\n\n\nclass AdminUser(User):\n    pass\n",
    "app/cycle_a.py": "from app import cycle_b\n\n\ndef ping():\n    return cycle_b.pong()\n",
    "app/cycle_b.py": "from app import cycle_a\n\n\ndef pong():\n    return cycle_a.ping()\n",
    "app/tools/__init__.py": "",
    "app/tools/orphan_tool.py": "def lonely():\n    return 1\n",
    "README.md": "# Graph sample\n",
}

SYNTHETIC_REPOSITORY = "repo_synthetic"


def synthetic_graph(
    edges: Iterable[tuple[str, str] | tuple[str, str, EdgeType]],
    relationship: EdgeType = EdgeType.CALLS,
    extra_nodes: Iterable[str] = (),
) -> KnowledgeGraph:
    """A graph of FUNCTION nodes named by id, joined by ``relationship`` edges (or a per-edge type)."""
    triples = [(edge[0], edge[1], edge[2] if len(edge) == 3 else relationship) for edge in edges]
    names = list(dict.fromkeys([*extra_nodes, *(name for edge in triples for name in edge[:2])]))
    nodes = [GraphNode(id=SYNTHETIC_REPOSITORY, node_type=NodeType.REPOSITORY, name="synthetic",
                       qualified_name="synthetic", repository_id=SYNTHETIC_REPOSITORY)]
    nodes += [
        GraphNode(id=name, node_type=NodeType.FUNCTION, name=name, qualified_name=name,
                  repository_id=SYNTHETIC_REPOSITORY, file_path="synthetic.py", start_line=index + 1)
        for index, name in enumerate(names)
    ]
    graph_edges = [
        GraphEdge(id=f"edge_{index}", source_id=source, target_id=target, relationship_type=edge_type,
                  resolved=True, resolution=TargetResolution.INTERNAL)
        for index, (source, target, edge_type) in enumerate(triples)
    ]
    return KnowledgeGraph(SYNTHETIC_REPOSITORY, nodes, graph_edges)


def by_qualified_name(graph: KnowledgeGraph, qualified_name: str) -> GraphNode:
    matches = graph.nodes_with_qualified_name(qualified_name)
    assert len(matches) == 1, (qualified_name, matches)
    return matches[0]
