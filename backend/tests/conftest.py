"""Shared fixtures. Every test repository is built under pytest's ``tmp_path``."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.query import QueryEngine
from app.services.analysis_service import AnalysisService
from app.services.graph_service import GraphBuild, GraphService

FileTree = dict[str, str | bytes]

SAMPLE_REPO: FileTree = {
    # Python backend: main -> routes -> services/auth -> database
    "backend/requirements.txt": "fastapi\n",
    "backend/app/__init__.py": "",
    "backend/app/main.py": "from fastapi import FastAPI\n\nfrom app.api import routes\n\napp = FastAPI()\n",
    "backend/app/api/__init__.py": "",
    "backend/app/api/routes.py": (
        "from app.services.auth import login\n"
        "from ..database import get_session\n"
        "\n"
        "def handle(user):\n"
        "    return login(user), get_session()\n"
    ),
    "backend/app/services/__init__.py": "",
    "backend/app/services/auth.py": (
        "import hashlib\n"
        "from app.database import get_session\n"
        "\n"
        "def login(user):\n"
        "    return hashlib.sha256(user.encode()).hexdigest(), get_session()\n"
    ),
    "backend/app/database.py": "import sqlite3\n\n\ndef get_session():\n    return sqlite3.connect(':memory:')\n",
    # TypeScript frontend
    "frontend/src/index.ts": "import { render } from './app';\nimport React from 'react';\n\nrender();\n",
    "frontend/src/app.tsx": "const helpers = require('./utils/helpers');\nexport const render = () => helpers;\n",
    "frontend/src/utils/helpers.js": "module.exports = {};\n",
    "frontend/styles/main.css": "@import 'theme.css';\nbody { margin: 0; }\n",
    "frontend/styles/theme.css": ":root { --bg: #fff; }\n",
    # C
    "native/main.c": '#include <stdio.h>\n#include "util.h"\n\nint main(void) { return 0; }\n',
    "native/util.h": "int util(void);\n",
    # Java
    "java/src/main/java/com/acme/App.java": (
        "package com.acme;\n\nimport com.acme.service.Greeter;\nimport java.util.List;\n\npublic class App {}\n"
    ),
    "java/src/main/java/com/acme/service/Greeter.java": "package com.acme.service;\n\npublic class Greeter {}\n",
    # Non-source text
    "README.md": "# Sample\n\nA tiny repository used by the tests.\n",
    # Excluded: dependencies, VCS metadata, caches, binaries
    "node_modules/react/index.js": "module.exports = {};\n",
    ".git/HEAD": "ref: refs/heads/main\n",
    "backend/app/__pycache__/main.cpython-311.pyc": b"\x00\x01\x02compiled",
    "assets/logo.png": b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR",
    "data/blob.dat": bytes(range(256)),
}


def write_tree(root: Path, files: FileTree) -> Path:
    for rel_path, content in files.items():
        path = root / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8", newline="")
    root.mkdir(parents=True, exist_ok=True)
    return root


@pytest.fixture
def make_repo(tmp_path: Path) -> Callable[..., Path]:
    def _make(files: FileTree, name: str = "repo") -> Path:
        return write_tree(tmp_path / name, files)

    return _make


@pytest.fixture
def sample_repo(make_repo: Callable[..., Path]) -> Path:
    return make_repo(SAMPLE_REPO, name="sample")


@pytest.fixture
def settings() -> Settings:
    # TestClient sends "Host: testserver".
    return Settings(log_level="WARNING", allowed_hosts=("testserver",))


@pytest.fixture
def service(settings: Settings) -> AnalysisService:
    return AnalysisService(settings)


@pytest.fixture
def graph_service(settings: Settings, service: AnalysisService) -> GraphService:
    return GraphService(settings, service)


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as test_client:
        yield test_client


@pytest.fixture(scope="module")
def query_build(tmp_path_factory: pytest.TempPathFactory) -> GraphBuild:
    """Phase 4: the graph of ``query_support.QUERY_REPO``, built once per test module (read-only use)."""
    from query_support import QUERY_REPO

    root = write_tree(tmp_path_factory.mktemp("query") / "repo", QUERY_REPO)
    settings = Settings(log_level="WARNING")
    return GraphService(settings, AnalysisService(settings)).build(str(root))


@pytest.fixture(scope="module")
def query_engine(query_build: GraphBuild) -> QueryEngine:
    return QueryEngine(query_build.query)


@pytest.fixture(scope="module")
def ai_env(tmp_path_factory: pytest.TempPathFactory):
    """Phase 5: the graph of ``ai_support.AI_REPO`` with its services, built once per test module."""
    from ai_support import AI_REPO, make_env

    return make_env(write_tree(tmp_path_factory.mktemp("ai") / "repo", AI_REPO))
