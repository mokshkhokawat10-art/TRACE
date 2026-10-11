from __future__ import annotations

import os
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from app.analyzers.exclusions import ExclusionRules
from app.analyzers.scanner import RepositoryScanner, ScanResult
from app.models.enums import SkipReason


def scan(root: Path, *, rules: ExclusionRules | None = None, max_size: int = 1_000_000, max_files: int = 10_000) -> ScanResult:
    scanner = RepositoryScanner(rules or ExclusionRules(), max_file_size_bytes=max_size, max_files=max_files)
    return scanner.scan(root)


def skipped(result: ScanResult) -> dict[str, tuple[SkipReason, str | None]]:
    return {entry.path: (entry.reason, entry.detail) for entry in result.skipped}


def test_discovers_files_recursively_with_relative_posix_paths(sample_repo: Path) -> None:
    paths = {file.rel_path for file in scan(sample_repo).files}

    assert "backend/app/main.py" in paths
    assert "frontend/src/utils/helpers.js" in paths
    assert "java/src/main/java/com/acme/service/Greeter.java" in paths
    assert "README.md" in paths
    assert all("\\" not in path for path in paths)


def test_ignored_directories_are_recorded_but_not_entered(sample_repo: Path) -> None:
    result = scan(sample_repo)
    paths = {file.rel_path for file in result.files}

    assert not any(path.startswith(("node_modules/", ".git/")) or "__pycache__" in path for path in paths)
    reasons = skipped(result)
    assert reasons["node_modules"][0] is SkipReason.IGNORED_DIRECTORY
    assert reasons[".git"][0] is SkipReason.IGNORED_DIRECTORY
    assert reasons["backend/app/__pycache__"][0] is SkipReason.IGNORED_DIRECTORY
    # Nothing inside an ignored directory is listed individually.
    assert "node_modules/react/index.js" not in reasons


def test_binary_extensions_are_skipped_without_reading(sample_repo: Path) -> None:
    result = scan(sample_repo)
    assert skipped(result)["assets/logo.png"] == (SkipReason.BINARY, "image")
    assert "assets/logo.png" not in {file.rel_path for file in result.files}


def test_large_files_are_skipped(make_repo: Callable[..., Path]) -> None:
    root = make_repo({"small.py": "x = 1\n", "huge.py": "x = 1\n" * 1000})
    result = scan(root, max_size=100)

    assert [file.rel_path for file in result.files] == ["small.py"]
    assert skipped(result)["huge.py"][0] is SkipReason.TOO_LARGE


def test_ignored_file_patterns(make_repo: Callable[..., Path]) -> None:
    root = make_repo({"package-lock.json": "{}", "app.min.js": "x", "app.js": "x"})
    result = scan(root)

    assert [file.rel_path for file in result.files] == ["app.js"]
    assert skipped(result)["package-lock.json"][0] is SkipReason.IGNORED_FILE


def test_extra_exclusions(make_repo: Callable[..., Path]) -> None:
    root = make_repo({"src/a.py": "", "src/generated/b.py": "", "docs/out/c.md": "", "docs/d.md": ""})
    rules = ExclusionRules().extended(dirs=["generated"], patterns=["docs/out"])

    assert {file.rel_path for file in scan(root, rules=rules).files} == {"src/a.py", "docs/d.md"}


def test_file_limit_truncates_the_scan(make_repo: Callable[..., Path]) -> None:
    root = make_repo({f"file{i:02}.py": "" for i in range(10)})
    result = scan(root, max_files=4)

    assert result.truncated is True
    assert len(result.files) == 4


def test_empty_directory(make_repo: Callable[..., Path]) -> None:
    result = scan(make_repo({}))
    assert result.files == [] and result.skipped == [] and not result.truncated


def _link_directory(link: Path, target: Path) -> None:
    """Create a directory symlink, or a junction on Windows when symlinks are not permitted."""
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            pytest.skip("cannot create symlinks on this system")
        import _winapi

        _winapi.CreateJunction(str(target), str(link))


def test_directory_links_are_not_followed(tmp_path: Path, make_repo: Callable[..., Path]) -> None:
    outside = tmp_path / "outside"
    (outside / "secret").mkdir(parents=True)
    (outside / "secret" / "data.py").write_text("SECRET = 1\n")
    root = make_repo({"main.py": "print(1)\n"})
    _link_directory(root / "linked", outside)

    result = scan(root)

    assert {file.rel_path for file in result.files} == {"main.py"}
    assert skipped(result)["linked"][0] is SkipReason.SYMLINK


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are Windows-only")
def test_windows_junctions_are_not_followed(tmp_path: Path, make_repo: Callable[..., Path]) -> None:
    import _winapi

    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "data.py").write_text("SECRET = 1\n")
    root = make_repo({"main.py": ""})
    _winapi.CreateJunction(str(outside), str(root / "junction"))

    result = scan(root)

    assert {file.rel_path for file in result.files} == {"main.py"}
    assert skipped(result)["junction"][0] is SkipReason.SYMLINK


def test_file_symlinks_are_not_followed(tmp_path: Path, make_repo: Callable[..., Path]) -> None:
    secret = tmp_path / "secret.py"
    secret.write_text("TOKEN = 'x'\n")
    root = make_repo({"main.py": ""})
    try:
        os.symlink(secret, root / "link.py")
    except OSError:
        pytest.skip("cannot create symlinks on this system")

    result = scan(root)

    assert {file.rel_path for file in result.files} == {"main.py"}
    assert skipped(result)["link.py"][0] is SkipReason.SYMLINK
