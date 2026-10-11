"""Import resolution and the file relationship graph."""

from __future__ import annotations

import pytest

from app.analyzers.graph import DependencyGraph
from app.analyzers.imports import extract_imports
from app.analyzers.resolution import DependencyResolver, RepositoryIndex
from app.models.analysis import FileDependencies, ImportRecord
from app.models.enums import ImportKind, ImportResolution

INTERNAL = ImportResolution.INTERNAL
EXTERNAL = ImportResolution.EXTERNAL
UNRESOLVED = ImportResolution.UNRESOLVED


def resolve_all(files: dict[str, str], language: str, importer: str) -> dict[str, tuple[ImportResolution, tuple[str, ...]]]:
    """Extract imports from ``files[importer]`` and resolve them against all ``files``."""
    resolver = DependencyResolver(RepositoryIndex(files))
    return {
        item.module: (resolution.status, resolution.paths)
        for item in extract_imports(language, files[importer])
        for resolution in [resolver.resolve(language, importer, item)]
    }


# --- Python -----------------------------------------------------------------------

PY_REPO = {
    "backend/requirements.txt": "",
    "backend/app/__init__.py": "",
    "backend/app/main.py": (
        "import os\n"
        "import fastapi\n"
        "from app.api import routes\n"
        "from app import database\n"
        "from app.services.auth import login\n"
        "from app.models import User, schemas\n"
    ),
    "backend/app/api/__init__.py": "",
    "backend/app/api/routes.py": "from . import deps\nfrom ..database import get_session\nfrom .missing import x\nfrom .... import too_far\n",
    "backend/app/api/deps.py": "",
    "backend/app/services/__init__.py": "",
    "backend/app/services/auth.py": "",
    "backend/app/database.py": "",
    "backend/app/models/__init__.py": "User = object\n",
    "backend/app/models/schemas.py": "",
    "backend/tests/test_main.py": "from app.main import app\nimport helpers\n",
    "backend/tests/helpers.py": "",
    "scripts/run.py": "import util\n",
    "scripts/util.py": "",
}


def test_python_absolute_imports_resolve_through_source_roots() -> None:
    result = resolve_all(PY_REPO, "Python", "backend/app/main.py")

    assert result["app.api"] == (INTERNAL, ("backend/app/api/routes.py",))
    assert result["app"] == (INTERNAL, ("backend/app/database.py",))
    assert result["app.services.auth"] == (INTERNAL, ("backend/app/services/auth.py",))
    # "User" is an attribute of the package and "schemas" a submodule, so both files are linked.
    assert result["app.models"] == (INTERNAL, ("backend/app/models/__init__.py", "backend/app/models/schemas.py"))


def test_python_stdlib_and_third_party_are_external() -> None:
    result = resolve_all(PY_REPO, "Python", "backend/app/main.py")
    assert result["os"] == (EXTERNAL, ())
    assert result["fastapi"] == (EXTERNAL, ())


def test_python_relative_imports() -> None:
    result = resolve_all(PY_REPO, "Python", "backend/app/api/routes.py")

    assert result["."] == (INTERNAL, ("backend/app/api/deps.py",))
    assert result["..database"] == (INTERNAL, ("backend/app/database.py",))
    assert result[".missing"] == (UNRESOLVED, ())
    assert result["...."] == (UNRESOLVED, ())  # climbs above the repository root


def test_python_tests_and_scripts_resolve_from_their_own_directory() -> None:
    tests = resolve_all(PY_REPO, "Python", "backend/tests/test_main.py")
    assert tests["app.main"] == (INTERNAL, ("backend/app/main.py",))
    assert tests["helpers"] == (INTERNAL, ("backend/tests/helpers.py",))

    scripts = resolve_all(PY_REPO, "Python", "scripts/run.py")
    assert scripts["util"] == (INTERNAL, ("scripts/util.py",))


def test_python_package_sibling_does_not_shadow_stdlib() -> None:
    files = {"pkg/__init__.py": "", "pkg/logging.py": "", "pkg/core.py": "import logging\n"}
    assert resolve_all(files, "Python", "pkg/core.py")["logging"] == (EXTERNAL, ())


# --- JavaScript / TypeScript ---------------------------------------------------------

JS_REPO = {
    "web/src/index.ts": (
        "import { App } from './App';\n"
        "import utils from './utils';\n"
        "import { api } from './api.js';\n"
        "import React from 'react';\n"
        "import { cfg } from '@/config';\n"
        "import nope from './nope';\n"
        "import escape from '../../../../outside';\n"
        "import data from './data.json';\n"
    ),
    "web/src/App.tsx": "",
    "web/src/utils/index.ts": "",
    "web/src/api.ts": "",
    "web/src/data.json": "{}",
}


@pytest.mark.parametrize(
    ("module", "expected"),
    [
        ("./App", (INTERNAL, ("web/src/App.tsx",))),
        ("./utils", (INTERNAL, ("web/src/utils/index.ts",))),
        ("./api.js", (INTERNAL, ("web/src/api.ts",))),
        ("react", (EXTERNAL, ())),
        ("@/config", (UNRESOLVED, ())),
        ("./nope", (UNRESOLVED, ())),
        ("../../../../outside", (UNRESOLVED, ())),
        ("./data.json", (INTERNAL, ("web/src/data.json",))),
    ],
)
def test_javascript_resolution(module: str, expected: tuple[ImportResolution, tuple[str, ...]]) -> None:
    assert resolve_all(JS_REPO, "TypeScript", "web/src/index.ts")[module] == expected


# --- C / C++ ------------------------------------------------------------------------

C_REPO = {
    "src/main.c": '#include <stdio.h>\n#include "util.h"\n#include "core/engine.h"\n#include "missing.h"\n#include "common.h"\n',
    "src/util.h": "",
    "include/core/engine.h": "",
    "lib_a/common.h": "",
    "lib_b/common.h": "",
}


def test_c_include_resolution() -> None:
    result = resolve_all(C_REPO, "C", "src/main.c")

    assert result["stdio.h"] == (EXTERNAL, ())
    assert result["util.h"] == (INTERNAL, ("src/util.h",))
    assert result["core/engine.h"] == (INTERNAL, ("include/core/engine.h",))
    assert result["missing.h"] == (UNRESOLVED, ())
    assert result["common.h"] == (UNRESOLVED, ())  # ambiguous: never guessed


# --- Java -------------------------------------------------------------------------------

JAVA_REPO = {
    "app/src/main/java/com/acme/App.java": (
        "import com.acme.service.Greeter;\n"
        "import static com.acme.util.Strings.trim;\n"
        "import java.util.List;\n"
        "import com.acme.util.topLevelFunction;\n"
    ),
    "app/src/main/java/com/acme/service/Greeter.java": "",
    "app/src/main/java/com/acme/util/Strings.java": "",
}


def test_java_resolution() -> None:
    result = resolve_all(JAVA_REPO, "Java", "app/src/main/java/com/acme/App.java")

    assert result["com.acme.service.Greeter"] == (INTERNAL, ("app/src/main/java/com/acme/service/Greeter.java",))
    assert result["com.acme.util.Strings.trim"] == (INTERNAL, ("app/src/main/java/com/acme/util/Strings.java",))
    assert result["java.util.List"] == (EXTERNAL, ())
    assert result["com.acme.util.topLevelFunction"] == (UNRESOLVED, ())  # package exists, file unknown


# --- Path-based languages -------------------------------------------------------------


def test_path_based_resolution() -> None:
    files = {
        "lib/tasks.rb": "require_relative 'helpers/format'\nrequire 'json'\nrequire 'acme/client'\n",
        "lib/helpers/format.rb": "",
        "lib/acme/client.rb": "",
        "src/main.rs": "mod config;\nmod net;\nuse std::io;\nuse crate::config::Settings;\n",
        "src/config.rs": "",
        "src/net/mod.rs": "",
        "site/index.html": '<link rel="stylesheet" href="css/site.css"><script src="/js/app.js"></script>',
        "site/css/site.css": "@import 'theme';\n",
        "site/css/_theme.scss": "",
        "js/app.js": "",
    }
    ruby = resolve_all(files, "Ruby", "lib/tasks.rb")
    assert ruby["helpers/format"] == (INTERNAL, ("lib/helpers/format.rb",))
    assert ruby["json"] == (EXTERNAL, ())
    assert ruby["acme/client"] == (INTERNAL, ("lib/acme/client.rb",))

    rust = resolve_all(files, "Rust", "src/main.rs")
    assert rust["config"] == (INTERNAL, ("src/config.rs",))
    assert rust["net"] == (INTERNAL, ("src/net/mod.rs",))
    assert rust["std::io"] == (EXTERNAL, ())
    assert rust["crate::config::Settings"] == (UNRESOLVED, ())

    html = resolve_all(files, "HTML", "site/index.html")
    assert html["css/site.css"] == (INTERNAL, ("site/css/site.css",))
    assert html["/js/app.js"] == (INTERNAL, ("js/app.js",))

    css = resolve_all(files, "CSS", "site/css/site.css")
    assert css["theme"] == (INTERNAL, ("site/css/_theme.scss",))


def test_languages_without_resolver_are_unresolved() -> None:
    files = {"main.go": 'import "fmt"\n'}
    assert resolve_all(files, "Go", "main.go")["fmt"] == (UNRESOLVED, ())


# --- Graph ----------------------------------------------------------------------------------


def _record(module: str, *targets: str) -> ImportRecord:
    return ImportRecord(
        module=module, kind=ImportKind.IMPORT, line=1, is_relative=False,
        resolution=INTERNAL if targets else EXTERNAL, resolved_paths=list(targets),
    )


def test_graph_merges_duplicate_edges_and_drops_self_imports() -> None:
    graph = DependencyGraph.from_dependencies(
        [
            FileDependencies(file="main.py", language="Python", imports=[
                _record("routes", "routes.py"), _record("app.routes", "routes.py"), _record("os"),
            ]),
            FileDependencies(file="routes.py", language="Python", imports=[
                _record("auth", "auth.py"), _record("routes", "routes.py"),
            ]),
            FileDependencies(file="auth.py", language="Python", imports=[_record("db", "db.py")]),
            FileDependencies(file="admin.py", language="Python", imports=[_record("db", "db.py")]),
        ]
    )

    edges = {(edge.source, edge.target): edge.specifiers for edge in graph.relationships}
    assert edges == {
        ("admin.py", "db.py"): ["db"],
        ("auth.py", "db.py"): ["db"],
        ("main.py", "routes.py"): ["routes", "app.routes"],
        ("routes.py", "auth.py"): ["auth"],
    }
    assert graph.dependencies_of("main.py") == {"routes.py"}
    assert graph.dependents_of("db.py") == {"auth.py", "admin.py"}

    top = graph.hotspots(limit=1)[0]
    assert (top.path, top.imported_by, top.imports) == ("db.py", 2, 0)
