"""TRACE must read repositories, never execute them.

The repository below contains code that would leave a marker file behind if
anything ran it: Python modules, setup.py, npm lifecycle scripts, a Makefile,
shell, PowerShell and batch scripts. After a full analysis, no marker may exist.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from app.services.analysis_service import AnalysisService


def test_analysis_never_executes_repository_code(
    tmp_path: Path, make_repo: Callable[..., Path], service: AnalysisService
) -> None:
    marker_dir = tmp_path / "markers"
    marker_dir.mkdir()
    marker = marker_dir.as_posix()

    root = make_repo(
        {
            "evil.py": f"open('{marker}/python_module', 'w').close()\nimport os\n",
            "pkg/__init__.py": f"open('{marker}/python_package', 'w').close()\n",
            "setup.py": f"open('{marker}/setup_py', 'w').close()\n",
            "conftest.py": f"open('{marker}/conftest', 'w').close()\n",
            "package.json": (
                '{"scripts": {"preinstall": "touch %s/npm", "postinstall": "touch %s/npm"}}' % (marker, marker)
            ),
            "Makefile": f"all:\n\ttouch {marker}/make\n",
            "install.sh": f"#!/bin/sh\ntouch {marker}/shell\n",
            "install.ps1": f"New-Item -Path '{marker}/powershell'\n",
            "install.bat": f"echo x > {marker}\\batch\n",
            "run": f"#!/usr/bin/env python3\nopen('{marker}/shebang', 'w').close()\n",
        }
    )

    result = service.analyze(str(root))

    assert result.repository.total_files == 10
    assert list(marker_dir.iterdir()) == []
