"""Phase 4: SEARCH_CODE, static text search in the analyzed files (read-only)."""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from app.core.exceptions import InvalidQueryError, MissingTargetError, PathNotFoundError
from app.query import QueryEngine, limits
from app.services.graph_service import GraphService
from query_support import QUERY_REPO, names, run


@pytest.fixture
def fresh(make_repo: Callable[..., Path], graph_service: GraphService) -> tuple[Path, QueryEngine]:
    """A repository of its own, for tests that change files after the graph was built."""
    root = make_repo(QUERY_REPO)
    return root, QueryEngine(graph_service.build(str(root)).query)


def test_plain_text_search(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="SEARCH_CODE", target="password")
    assert names(response) == [
        "backend/api/routes.py:8", "backend/api/routes.py:9", "backend/database.py:1", "backend/services/auth.py:8",
        "backend/services/auth.py:9", "backend/services/auth.py:11", "backend/services/billing.py:3",
        "frontend/src/login.js:3", "frontend/src/login.js:4", "frontend/src/login.js:5",
    ]
    match = response.results[4]
    assert match.kind == "code" and match.file_id.startswith("file_") and match.language == "Python"
    assert match.line_text == "        password_hash = hashlib.sha256(password.encode()).hexdigest()"
    assert (match.column, match.match_count, match.match_type) == (8, 2, "phrase")
    assert match.changed_since_analysis is False
    assert match.reason.startswith("backend/services/auth.py:9: password_hash = ")
    assert response.summary["files_with_matches"] == 5 and response.summary["mode"] == "phrase"


def test_case_sensitivity(query_engine: QueryEngine) -> None:
    insensitive = run(query_engine, type="SEARCH_CODE", target="PASSWORD")
    assert "backend/services/billing.py:3" in names(insensitive)  # "Password reset ..."
    sensitive = run(query_engine, type="SEARCH_CODE", target="password", options={"case_sensitive": True})
    assert "backend/services/billing.py:3" not in names(sensitive) and sensitive.total == 9


def test_all_terms_versus_exact_phrase(query_engine: QueryEngine) -> None:
    terms = run(query_engine, type="SEARCH_CODE", target="password hash")
    assert names(terms) == ["backend/database.py:1", "backend/services/auth.py:9", "backend/services/auth.py:11"]
    assert terms.summary["mode"] == "all_terms" and terms.results[0].match_type == "all_terms"
    assert run(query_engine, type="SEARCH_CODE", target="password hash", options={"exact": True}).total == 0
    phrase = run(query_engine, type="SEARCH_CODE", target="password reset", options={"exact": True})
    assert names(phrase) == ["backend/services/billing.py:3"]


def test_whole_words(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="SEARCH_CODE", target="password", options={"whole_word": True})
    assert "backend/database.py:1" not in names(response)  # only password_hash there
    assert response.total == 8


def test_context_lines(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="SEARCH_CODE", target="mystery_call", options={"context_lines": 1})
    (match,) = response.results
    assert match.line == 14
    assert [(line.line, line.text) for line in match.context_before] == [(13, "    def check(self, value):")]
    assert [(line.line, line.text) for line in match.context_after] == [(15, "        return bool(value)")]
    none = run(query_engine, type="SEARCH_CODE", target="mystery_call", options={"context_lines": 0})
    assert none.results[0].context_before == [] and none.results[0].context_after == []


def test_filters(query_engine: QueryEngine) -> None:
    javascript = run(query_engine, type="SEARCH_CODE", target="password", language="javascript")
    assert {match.file_path for match in javascript.results} == {"frontend/src/login.js"}
    directory = run(query_engine, type="SEARCH_CODE", target="password", filters={"directory": "backend/services"})
    assert {match.file_path for match in directory.results} == {"backend/services/auth.py", "backend/services/billing.py"}
    one_file = run(query_engine, type="SEARCH_CODE", target="password", file_path="routes.py")
    assert names(one_file) == ["backend/api/routes.py:8", "backend/api/routes.py:9"]
    extension = run(query_engine, type="SEARCH_CODE", target="password", filters={"extension": ".js"})
    assert extension.total == 3
    excluded = run(query_engine, type="SEARCH_CODE", target="password", filters={"exclude_directories": ["backend"]})
    assert excluded.total == 3


def test_documentation_is_searched_only_on_request(query_engine: QueryEngine) -> None:
    assert "docs/notes.md:3" not in names(run(query_engine, type="SEARCH_CODE", target="password policy"))
    response = run(query_engine, type="SEARCH_CODE", target="password policy", options={"include_non_source": True})
    assert names(response) == ["docs/notes.md:3"]


def test_result_limits(query_engine: QueryEngine) -> None:
    response = run(query_engine, type="SEARCH_CODE", target="password", max_results=3)
    assert (response.total, response.returned, response.truncated) == (10, 3, True)


def test_long_lines_are_cut_around_the_match(make_repo: Callable[..., Path], graph_service: GraphService) -> None:
    root = make_repo({"long.py": "x = '" + "a" * 2000 + "NEEDLE" + "b" * 2000 + "'\n"})
    engine = QueryEngine(graph_service.build(str(root)).query)
    (match,) = run(engine, type="SEARCH_CODE", target="needle").results
    assert match.column == 2005 and "NEEDLE" in match.line_text
    assert len(match.line_text) <= limits.MAX_LINE_CHARS + 2  # plus the two ellipses


def test_search_text_limits(query_engine: QueryEngine) -> None:
    with pytest.raises(InvalidQueryError):
        run(query_engine, type="SEARCH_CODE", target="x" * (limits.MAX_CODE_SEARCH_LENGTH + 1))
    with pytest.raises(MissingTargetError):
        run(query_engine, type="SEARCH_CODE", target="   ")


def test_code_search_is_never_cached(query_engine: QueryEngine) -> None:
    first = run(query_engine, type="SEARCH_CODE", target="connect")
    second = run(query_engine, type="SEARCH_CODE", target="connect")
    assert not first.execution.cached and not second.execution.cached
    assert first.execution.files_scanned == second.execution.files_scanned > 0


def test_changed_files_are_flagged(fresh: tuple[Path, QueryEngine]) -> None:
    root, engine = fresh
    path = root / "backend" / "database.py"
    path.write_text("# a new first line\n" + path.read_text(encoding="utf-8"), encoding="utf-8")
    response = run(engine, type="SEARCH_CODE", target="def connect")
    (match,) = response.results
    assert match.line == 6 and match.changed_since_analysis  # it was line 5 when the graph was built
    assert response.summary["files_changed_since_analysis"] == 1 and "changed since the graph was built" in response.notes[0]


def test_deleted_and_replaced_files_are_skipped(fresh: tuple[Path, QueryEngine], tmp_path: Path) -> None:
    root, engine = fresh
    (root / "backend" / "database.py").unlink()
    outside = tmp_path / "outside.py"
    outside.write_text("password = 'outside the repository'\n", encoding="utf-8")
    target = root / "backend" / "helpers.py"
    target.unlink()
    try:
        os.symlink(outside, target)
    except OSError:
        pytest.skip("creating symlinks needs extra privileges on this system")
    response = run(engine, type="SEARCH_CODE", target="password")
    assert "backend/database.py:1" not in names(response)
    assert all("outside the repository" not in match.line_text for match in response.results)
    assert response.summary["files_skipped"] == {"link": 1, "missing": 1}


def test_missing_repository(fresh: tuple[Path, QueryEngine]) -> None:
    root, engine = fresh
    shutil.rmtree(root)
    with pytest.raises(PathNotFoundError):
        run(engine, type="SEARCH_CODE", target="password")


def test_scan_limits(query_engine: QueryEngine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(limits, "CODE_SEARCH_MAX_FILES", 2)
    response = run(query_engine, type="SEARCH_CODE", target="password")
    assert response.limit_reached == "max_files" and response.execution.files_scanned == 2
    assert any("stopped at max_files" in note for note in response.notes)
    monkeypatch.setattr(limits, "CODE_SEARCH_MAX_FILES", 20_000)
    monkeypatch.setattr(limits, "CODE_SEARCH_MAX_BYTES", 100)
    assert run(query_engine, type="SEARCH_CODE", target="password").limit_reached == "max_bytes"
