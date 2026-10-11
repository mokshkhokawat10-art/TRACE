from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.cli import main
from app.core.config import Settings
from app.core.exceptions import PathNotFoundError
from app.core.logging import configure_logging
from app.services.analysis_service import AnalysisService

# --- CLI ---------------------------------------------------------------------------


def test_cli_prints_summary(sample_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["analyze", str(sample_repo)]) == 0

    out = capsys.readouterr().out
    assert "Repository Statistics - sample" in out
    assert "Source Files: 16" in out
    assert "Python" in out


def test_cli_prints_json(sample_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["analyze", str(sample_repo), "--json"]) == 0

    body = json.loads(capsys.readouterr().out)
    assert body["repository"]["total_files"] == 18


def test_cli_reports_errors(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["analyze", str(tmp_path / "missing")]) == 2
    assert "path_not_found" in capsys.readouterr().err


# --- Configuration ---------------------------------------------------------------------


def test_settings_from_environment(tmp_path: Path) -> None:
    settings = Settings.from_env(
        {
            "TRACE_MAX_FILES": "123",
            "TRACE_MAX_FILE_SIZE_BYTES": "2048",
            "TRACE_LOG_LEVEL": "debug",
            "TRACE_ALLOWED_ROOTS": os.pathsep.join([str(tmp_path / "a"), str(tmp_path / "b")]),
            "TRACE_EXTRA_IGNORED_DIRS": "generated, vendor",
            "TRACE_EXTRA_IGNORED_PATTERNS": "*.snap",
        }
    )

    assert settings.max_files == 123
    assert settings.max_file_size_bytes == 2048
    assert settings.log_level == "DEBUG"
    assert settings.allowed_roots == (tmp_path / "a", tmp_path / "b")
    assert settings.extra_ignored_dirs == ("generated", "vendor")
    assert settings.extra_ignored_patterns == ("*.snap",)


def test_settings_defaults() -> None:
    settings = Settings.from_env({})
    assert settings.allowed_roots == ()
    assert settings.allowed_hosts == ("localhost", "127.0.0.1")
    assert settings.allow_unc_paths is False


def test_invalid_settings_fail_fast() -> None:
    with pytest.raises(ValidationError):
        Settings.from_env({"TRACE_MAX_FILES": "lots"})
    with pytest.raises(ValidationError):
        Settings.from_env({"TRACE_MAX_FILES": "0"})


def test_configured_exclusions_apply_to_analysis(make_repo: Callable[..., Path]) -> None:
    root = make_repo({"src/a.py": "", "vendor/lib.py": "", "a.snap": ""})
    service = AnalysisService(Settings(extra_ignored_dirs=("vendor",), extra_ignored_patterns=("*.snap",)))

    assert [file.path for file in service.analyze(str(root)).files] == ["src/a.py"]


def test_file_limit_marks_result_truncated(make_repo: Callable[..., Path]) -> None:
    root = make_repo({f"f{i}.py": "" for i in range(5)})
    result = AnalysisService(Settings(max_files=2)).analyze(str(root))

    assert result.metadata.truncated is True
    assert result.repository.total_files == 2
    assert "File limit" in result.metadata.warnings[0]


# --- Logging ------------------------------------------------------------------------------


def test_structured_logs_record_events_without_file_contents(
    make_repo: Callable[..., Path], capsys: pytest.CaptureFixture[str]
) -> None:
    secret = "SUPER_SECRET_TOKEN_VALUE"
    root = make_repo({"config.py": f"API_KEY = '{secret}'\n", "node_modules/x.js": "", "image.png": b"\x89PNG"})
    settings = Settings(log_level="DEBUG", log_format="json")
    configure_logging(settings)

    AnalysisService(settings).analyze(str(root))

    lines = [json.loads(line) for line in capsys.readouterr().err.splitlines() if line.strip()]
    events = [line["event"] for line in lines]
    for expected in ("analysis_started", "files_discovered", "entry_skipped", "files_skipped", "analysis_completed"):
        assert expected in events
    started = next(line for line in lines if line["event"] == "analysis_started")
    assert started["repository_path"] == str(root.resolve())
    completed = next(line for line in lines if line["event"] == "analysis_completed")
    assert completed["files"] == 1
    assert all(secret not in json.dumps(line) for line in lines)


def test_rejected_analysis_is_logged(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    settings = Settings(log_format="json")
    configure_logging(settings)

    with pytest.raises(PathNotFoundError):
        AnalysisService(settings).analyze(str(tmp_path / "missing"))

    lines = [json.loads(line) for line in capsys.readouterr().err.splitlines() if line.strip()]
    assert any(line["event"] == "analysis_rejected" and line["error_code"] == "path_not_found" for line in lines)
