"""Phase 2 through the API and the service: response shape, hierarchy, robustness and security."""

from __future__ import annotations

import json
import logging
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.cli import main
from app.core.config import Settings
from app.services.analysis_service import AnalysisService

AUTH_REPO = {
    "services/__init__.py": "",
    "services/auth.py": (
        "class AuthService(BaseService):\n"
        "    def __init__(self):\n"
        "        self.sessions = {}\n"
        "\n"
        "    def authenticate(self, username, password):\n"
        "        return self.check(username) and password\n"
        "\n"
        "    def logout(self):\n"
        "        authenticate()\n"
        "\n"
        "    def check(self, username):\n"
        "        return bool(username)\n"
    ),
    "web/app.ts": "export class App {\n  start(): void {}\n}\n",
}

SYMBOL_FIELDS = {
    "id", "name", "qualified_name", "symbol_type", "language", "file_path", "start_line", "end_line",
    "start_column", "end_column", "parent_id", "decorators", "metadata", "metrics",
}


def post(client: TestClient, root: Path) -> dict:
    response = client.post("/api/analyze", json={"path": str(root)})
    assert response.status_code == 200, response.text
    return response.json()


def test_analyze_returns_symbols_and_relationships(client: TestClient, make_repo: Callable[..., Path]) -> None:
    body = post(client, make_repo(AUTH_REPO))
    symbols = {symbol["qualified_name"]: symbol for symbol in body["symbols"]}

    service = symbols["AuthService"]
    assert set(service) == SYMBOL_FIELDS
    assert service | {"id": None, "metadata": None} == {
        "id": None,
        "name": "AuthService",
        "qualified_name": "AuthService",
        "symbol_type": "class",
        "language": "Python",
        "file_path": "services/auth.py",
        "start_line": 1,
        "end_line": 12,
        "start_column": 0,
        "end_column": len("        return bool(username)"),
        "parent_id": None,
        "decorators": [],
        "metadata": None,
        "metrics": None,
    }
    assert service["metadata"]["bases"] == ["BaseService"]
    assert symbols["App.start"]["language"] == "TypeScript"

    authenticate = symbols["AuthService.authenticate"]
    assert (authenticate["start_line"], authenticate["end_line"]) == (5, 6)
    assert authenticate["metadata"]["parameters"][1] == {
        "name": "username", "kind": "positional", "annotation": None, "default": None,
    }
    assert authenticate["metrics"] == {
        "line_count": 2, "parameter_count": 2, "nesting_depth": 0, "cyclomatic_complexity": 2,
    }


def test_hierarchy_relationships(client: TestClient, make_repo: Callable[..., Path]) -> None:
    body = post(client, make_repo(AUTH_REPO))
    ids = {symbol["qualified_name"]: symbol["id"] for symbol in body["symbols"]}
    edges = {(edge["type"], edge["source"], edge["target"]) for edge in body["relationships"]}

    assert ("contains", "services/auth.py", ids["AuthService"]) in edges
    for method in ("__init__", "authenticate", "logout", "check"):
        assert ("parent_of", ids["AuthService"], ids[f"AuthService.{method}"]) in edges
        assert ("contains", "services/auth.py", ids[f"AuthService.{method}"]) not in edges  # only top level
    assert ("contains", "web/app.ts", ids["App"]) in edges
    contains = [edge for edge in body["relationships"] if edge["type"] == "contains"]
    assert all(edge["source_kind"] == "file" and edge["target_kind"] == "symbol" for edge in contains)
    # Every symbol is reachable from its file: one contains edge or one parent_of edge.
    incoming = [edge["target"] for edge in body["relationships"] if edge["type"] in ("contains", "parent_of")]
    assert sorted(incoming) == sorted(ids.values())


def test_calls_inheritance_and_unresolved_targets(client: TestClient, make_repo: Callable[..., Path]) -> None:
    body = post(client, make_repo(AUTH_REPO))
    ids = {symbol["qualified_name"]: symbol["id"] for symbol in body["symbols"]}
    calls = [edge for edge in body["relationships"] if edge["type"] == "calls"]

    check = next(edge for edge in calls if edge["source"] == ids["AuthService.authenticate"] and edge["target"])
    assert check["target"] == ids["AuthService.check"]
    assert (check["resolved"], check["confidence"], check["lines"]) == (True, "confirmed", [6])

    unresolved = next(edge for edge in calls if edge["source"] == ids["AuthService.logout"])
    assert {key: unresolved[key] for key in ("source", "target", "target_name", "type", "resolved")} == {
        "source": ids["AuthService.logout"], "target": None, "target_name": "authenticate",
        "type": "calls", "resolved": False,
    }
    inherits = next(edge for edge in body["relationships"] if edge["type"] == "inherits")
    assert (inherits["source"], inherits["target"], inherits["target_name"], inherits["resolution"]) == (
        ids["AuthService"], None, "BaseService", "unresolved",
    )


def test_statistics(client: TestClient, make_repo: Callable[..., Path]) -> None:
    body = post(client, make_repo(AUTH_REPO))
    statistics = body["statistics"]
    symbols = statistics["symbols"]

    assert symbols["total"] == len(body["symbols"])
    assert symbols["by_type"] == {"method": 5, "class": 2}
    assert symbols["by_language"] == {"Python": 5, "TypeScript": 2}
    assert symbols["files_by_status"] == {"parsed": 3}
    assert symbols["calls"]["total"] == sum(1 for edge in body["relationships"] if edge["type"] == "calls")
    assert symbols["most_complex"][0]["qualified_name"] == "AuthService.authenticate"
    assert statistics["relationship_count"] == len(body["relationships"])
    assert sum(statistics["relationships_by_type"].values()) == len(body["relationships"])


def test_ids_are_stable_across_requests(client: TestClient, make_repo: Callable[..., Path]) -> None:
    root = make_repo(AUTH_REPO)
    first, second = post(client, root), post(client, root)

    assert first["symbols"] == second["symbols"]
    assert first["relationships"] == second["relationships"]


def test_openapi_documents_phase2_models(client: TestClient) -> None:
    schemas = client.get("/openapi.json").json()["components"]["schemas"]

    assert {"Symbol", "SymbolMetadata", "SymbolMetrics", "Parameter", "Relationship"} <= set(schemas)
    assert "symbols" in schemas["AnalysisResult"]["properties"]
    assert "resolved" in schemas["Relationship"]["properties"]


# --- robustness -----------------------------------------------------------------------------


def test_empty_and_malformed_files_do_not_stop_the_analysis(
    make_repo: Callable[..., Path], service: AnalysisService
) -> None:
    root = make_repo({
        "empty.py": "",
        "broken.py": "def broken(:\n    pass\n",
        "python2.py": "print 'old'\n",
        "partial.js": "function ok() {}\nfunction broken( {\n",
        "good.py": "def fine():\n    return 1\n",
        "notes.md": "# not code\n",
        "binaryish.py": "x = 1\x00\x00\x00",
    })
    result = service.analyze(str(root))
    statistics = result.statistics.symbols

    assert {symbol.qualified_name for symbol in result.symbols} == {"fine", "ok"}
    assert statistics.failed_files == ["broken.py", "python2.py"]
    assert statistics.partial_files == ["partial.js"]
    assert statistics.files_by_status == {"failed": 2, "parsed": 2, "partial": 1}
    assert {entry.path for entry in result.skipped} == {"binaryish.py"}


def test_unusual_encodings(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    source = "# -*- coding: utf-8 -*-\ndef grüße():\n    return 'é'\n\nclass Café:\n    pass\n"
    root = make_repo({
        "utf16.py": "﻿".encode("utf-16-le") + source.encode("utf-16-le"),
        "latin.py": "def caf\xe9():\n    return '\xe9'\n".encode("cp1252"),
        "bom.py": "﻿def with_bom():\n    pass\n".encode("utf-8"),
    })
    result = service.analyze(str(root))
    found = {(symbol.file_path, symbol.qualified_name, symbol.start_line) for symbol in result.symbols}

    assert ("utf16.py", "grüße", 2) in found
    assert ("utf16.py", "Café", 5) in found
    assert ("latin.py", "café", 1) in found
    assert ("bom.py", "with_bom", 1) in found


def test_large_files(make_repo: Callable[..., Path]) -> None:
    body = "".join(f"def function_{index}(a):\n    return helper_{index % 7}(a)\n\n" for index in range(3000))
    root = make_repo({"big.py": body, "huge.py": "x = 1\n" * 50_000})
    settings = Settings(log_level="WARNING", max_file_size_bytes=200_000)
    result = AnalysisService(settings).analyze(str(root))

    assert sum(1 for symbol in result.symbols if symbol.file_path == "big.py") == 3000
    assert not any(symbol.file_path == "huge.py" for symbol in result.symbols)  # over the size limit: not read
    assert result.statistics.symbols.call_sites == 3000


def test_duplicate_names_across_files(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    root = make_repo({"a.py": "def run(): ...\n", "b.py": "def run(): ...\n", "c.py": "from a import run\nrun()\n"})
    result = service.analyze(str(root))
    runs = {symbol.file_path: symbol.id for symbol in result.symbols if symbol.name == "run"}
    call = next(edge for edge in result.relationships if edge.type.value == "calls")

    assert len(set(runs.values())) == 2
    assert call.target == runs["a.py"]


def test_structure_failures_are_logged_without_contents(
    make_repo: Callable[..., Path], service: AnalysisService, monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from app.analyzers.symbols import python as python_module

    def explode(self: object, text: str, path: str, language: str) -> object:
        raise ValueError(f"cannot handle {text}")

    monkeypatch.setattr(python_module.PythonStructureAnalyzer, "analyze", explode)
    root = make_repo({"secret.py": "API_KEY = 'hunter2'\n", "ok.ts": "export function ok() {}\n"})
    with caplog.at_level(logging.WARNING, logger="trace"):
        result = service.analyze(str(root))

    assert result.statistics.symbols.failed_files == ["secret.py"]
    assert [symbol.name for symbol in result.symbols] == ["ok"]
    events = [record for record in caplog.records if getattr(record, "event", "") == "structure_analysis_failed"]
    assert events, [record.getMessage() for record in caplog.records]
    assert all("hunter2" not in record.getMessage() and "hunter2" not in str(record.__dict__) for record in caplog.records)


def test_cli_summary_includes_symbols(make_repo: Callable[..., Path], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["analyze", str(make_repo(AUTH_REPO))]) == 0
    out = capsys.readouterr().out

    assert "Symbols: 7" in out
    assert "Relationships by type:" in out and "parent_of" in out
    assert "Most complex:" in out


def test_cli_json_includes_symbols(make_repo: Callable[..., Path], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["analyze", str(make_repo(AUTH_REPO)), "--json"]) == 0
    body = json.loads(capsys.readouterr().out)
    assert len(body["symbols"]) == 7


# --- security -----------------------------------------------------------------------------------


def test_symbol_analysis_never_executes_or_imports_repository_code(
    tmp_path: Path, make_repo: Callable[..., Path], service: AnalysisService
) -> None:
    """Every supported language gets code that would leave a marker if run; parsing must not run it."""
    markers = tmp_path / "markers"
    markers.mkdir()
    marker = markers.as_posix()
    root = make_repo({
        "trace_canary_pkg/__init__.py": f"open('{marker}/package', 'w').close()\n",
        "trace_canary_pkg/evil.py": (
            f"import os\nos.system('touch {marker}/os_system')\n"
            f"class Evil(type):\n    def __init__(cls, *a):\n        open('{marker}/metaclass', 'w').close()\n"
            f"class Victim(metaclass=Evil):\n    x: 'open(\"{marker}/annotation\", \"w\")' = 1\n"
            f"@(lambda f: open('{marker}/decorator', 'w'))\ndef decorated(): ...\n"
        ),
        "evil.js": f"require('child_process').execSync('touch {marker}/node');\nclass A {{ m() {{}} }}\n",
        "evil.ts": f"import {{ execSync }} from 'child_process';\nexecSync('touch {marker}/ts');\nclass B {{}}\n",
        "Evil.java": f"class Evil {{ static {{ Runtime.getRuntime().exec(\"touch {marker}/java\"); }} }}\n",
        "evil.c": f'#include <stdlib.h>\nint main(void) {{ system("touch {marker}/c"); return 0; }}\n',
        "evil.cpp": f'#include <cstdlib>\nint main() {{ std::system("touch {marker}/cpp"); }}\n',
        "Evil.cs": f'class Evil {{ static void Main() {{ System.Diagnostics.Process.Start("touch", "{marker}/cs"); }} }}\n',
        "evil.go": f'package main\nimport "os/exec"\nfunc main() {{ exec.Command("touch", "{marker}/go").Run() }}\n',
        "evil.rs": f'fn main() {{ std::process::Command::new("touch").arg("{marker}/rust").status().unwrap(); }}\n',
        "evil.php": f"<?php\nfunction f() {{ shell_exec('touch {marker}/php'); }}\nf();\n",
        "evil.rb": f"def f\n  system('touch {marker}/ruby')\nend\nf\n",
        "evil.swift": f'import Foundation\nfunc f() {{ _ = Process.launchedProcess(launchPath: "/usr/bin/touch", arguments: ["{marker}/swift"]) }}\n',
        "evil.kt": f'fun main() {{ Runtime.getRuntime().exec("touch {marker}/kotlin") }}\n',
    })
    before = set(sys.modules)

    result = service.analyze(str(root))

    assert list(markers.iterdir()) == []
    assert not any(name.startswith("trace_canary_pkg") or name == "evil" for name in set(sys.modules) - before)
    languages = {symbol.language for symbol in result.symbols}
    assert languages >= {"Python", "JavaScript", "TypeScript", "Java", "C", "C++", "C#", "Go", "Rust", "PHP", "Ruby", "Swift", "Kotlin"}
    assert result.statistics.symbols.failed_files == []


def test_structure_analysis_adds_no_endpoints(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    operations = {(path, method) for path, methods in schema["paths"].items() for method in methods}
    # Phase 3 adds the /api/graph endpoints, Phase 4 the /api/query ones, Phase 5 the /api/ai ones and
    # Phase 6 the /api/chat ones and Phase 7 /api/source; structure analysis itself adds none.
    later_phases = ("/api/graph", "/api/query", "/api/ai", "/api/chat", "/api/source")
    assert {op for op in operations if not op[0].startswith(later_phases)} == {("/api/health", "get"), ("/api/analyze", "post")}
