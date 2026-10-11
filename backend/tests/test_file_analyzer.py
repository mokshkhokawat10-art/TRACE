from __future__ import annotations

from pathlib import Path

import pytest

from app.analyzers import file_analyzer as file_analyzer_module
from app.analyzers.file_analyzer import AnalyzedFile, FileAnalyzer
from app.analyzers.languages import default_registry
from app.analyzers.scanner import DiscoveredFile
from app.models.analysis import SkippedEntry
from app.models.enums import SkipReason


def analyze(path: Path, *, max_size: int = 1_000_000) -> AnalyzedFile | SkippedEntry:
    analyzer = FileAnalyzer(default_registry(), max_file_size_bytes=max_size)
    return analyzer.analyze(DiscoveredFile(path.name, path, path.stat().st_size))


def test_analyzes_a_python_file(tmp_path: Path) -> None:
    path = tmp_path / "main.py"
    path.write_text("import os\nfrom app import db\n\nprint(os.name)\n", newline="")

    result = analyze(path)

    assert isinstance(result, AnalyzedFile)
    assert result.language.name == "Python"
    assert result.extension == ".py"
    assert result.lines == 4
    assert result.size_bytes == path.stat().st_size
    assert result.encoding == "utf-8"
    assert [item.module for item in result.imports] == ["os", "app"]


def test_binary_content_without_binary_extension_is_skipped(tmp_path: Path) -> None:
    path = tmp_path / "data.txt"
    path.write_bytes(b"header\x00\x01\x02\x03binary")

    result = analyze(path)

    assert isinstance(result, SkippedEntry)
    assert result.reason is SkipReason.BINARY
    assert result.detail == "content"


def test_non_utf8_files_are_decoded_with_a_fallback(tmp_path: Path) -> None:
    path = tmp_path / "legacy.py"
    path.write_bytes("# Café\nimport os\n".encode("cp1252"))

    result = analyze(path)

    assert isinstance(result, AnalyzedFile)
    assert result.encoding == "cp1252"
    assert result.lines == 2
    assert [item.module for item in result.imports] == ["os"]


def test_extensionless_script_detected_by_shebang(tmp_path: Path) -> None:
    path = tmp_path / "manage"
    path.write_text("#!/usr/bin/env python3\nimport sys\n")

    result = analyze(path)

    assert isinstance(result, AnalyzedFile)
    assert result.language.name == "Python"
    assert result.extension == ""


def test_malformed_source_is_still_analyzed(tmp_path: Path) -> None:
    path = tmp_path / "broken.py"
    path.write_text("import os\nprint 'python 2 syntax'\ndef broken(:\n")

    result = analyze(path)

    assert isinstance(result, AnalyzedFile)
    assert result.lines == 3
    assert [item.module for item in result.imports] == ["os"]


def test_permission_errors_are_reported_not_raised(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "locked.py"
    path.write_text("x = 1\n")

    def deny(*_args: object, **_kwargs: object) -> bytes:
        raise PermissionError("access denied")

    monkeypatch.setattr(file_analyzer_module, "read_file_head", deny)
    result = analyze(path)

    assert isinstance(result, SkippedEntry)
    assert result.reason is SkipReason.PERMISSION_DENIED


def test_os_errors_are_reported_not_raised(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "flaky.py"
    path.write_text("x = 1\n")

    def fail(*_args: object, **_kwargs: object) -> bytes:
        raise OSError("device not ready")

    monkeypatch.setattr(file_analyzer_module, "read_file_head", fail)
    result = analyze(path)

    assert isinstance(result, SkippedEntry)
    assert result.reason is SkipReason.READ_ERROR


def test_file_that_grew_after_scanning_is_skipped(tmp_path: Path) -> None:
    path = tmp_path / "growing.py"
    path.write_text("x = 1\n" * 100)

    result = analyze(path, max_size=50)

    assert isinstance(result, SkippedEntry)
    assert result.reason is SkipReason.TOO_LARGE


def test_extractor_failure_does_not_abort_analysis(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "main.py"
    path.write_text("import os\n")

    def explode(_language: str, _text: str) -> list[object]:
        raise RuntimeError("extractor bug")

    monkeypatch.setattr(file_analyzer_module, "extract_imports", explode)
    result = analyze(path)

    assert isinstance(result, AnalyzedFile)
    assert result.imports == ()
    assert result.lines == 1


def test_empty_file(tmp_path: Path) -> None:
    path = tmp_path / "__init__.py"
    path.write_text("")

    result = analyze(path)

    assert isinstance(result, AnalyzedFile)
    assert result.lines == 0
    assert result.imports == ()
