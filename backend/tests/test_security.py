from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.core.exceptions import (
    InvalidPathError,
    NotADirectoryPathError,
    PathNotAllowedError,
    PathNotFoundError,
)
from app.core.security import validate_repository_path


def test_valid_directory_is_resolved(tmp_path: Path) -> None:
    assert validate_repository_path(str(tmp_path)) == tmp_path.resolve()


def test_forward_slashes_and_whitespace_are_accepted(tmp_path: Path) -> None:
    assert validate_repository_path(f"  {tmp_path.as_posix()}  ") == tmp_path.resolve()


@pytest.mark.parametrize("raw", ["", "   ", "relative/path", "./repo", "repo"])
def test_empty_and_relative_paths_are_rejected(raw: str) -> None:
    with pytest.raises(InvalidPathError):
        validate_repository_path(raw)


def test_parent_segments_are_rejected(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    with pytest.raises(InvalidPathError, match=r"\.\."):
        validate_repository_path(str(tmp_path / "a" / ".." / "a"))


def test_control_characters_are_rejected(tmp_path: Path) -> None:
    with pytest.raises(InvalidPathError, match="control"):
        validate_repository_path(str(tmp_path) + "\x00evil")


@pytest.mark.parametrize("raw", [r"\\attacker\share\repo", "//attacker/share/repo", r"\\?\C:\repo", r"\\.\PhysicalDrive0"])
def test_unc_and_device_paths_are_rejected(raw: str) -> None:
    with pytest.raises(InvalidPathError, match="UNC"):
        validate_repository_path(raw)


def test_nonexistent_path(tmp_path: Path) -> None:
    with pytest.raises(PathNotFoundError):
        validate_repository_path(str(tmp_path / "missing"))


def test_file_is_not_a_directory(tmp_path: Path) -> None:
    file = tmp_path / "file.py"
    file.write_text("")
    with pytest.raises(NotADirectoryPathError):
        validate_repository_path(str(file))


def test_filesystem_root_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(InvalidPathError, match="root"):
        validate_repository_path(tmp_path.anchor)


def test_allowed_roots(tmp_path: Path) -> None:
    allowed = tmp_path / "projects"
    inside = allowed / "repo"
    outside = tmp_path / "elsewhere"
    inside.mkdir(parents=True)
    outside.mkdir()

    assert validate_repository_path(str(inside), allowed_roots=[allowed]) == inside.resolve()
    assert validate_repository_path(str(allowed), allowed_roots=[allowed]) == allowed.resolve()
    with pytest.raises(PathNotAllowedError):
        validate_repository_path(str(outside), allowed_roots=[allowed])
    # A sibling whose name merely starts with the allowed root is still outside it.
    sibling = tmp_path / "projects-evil"
    sibling.mkdir()
    with pytest.raises(PathNotAllowedError):
        validate_repository_path(str(sibling), allowed_roots=[allowed])


def test_symlinks_cannot_escape_allowed_roots(tmp_path: Path) -> None:
    allowed = tmp_path / "projects"
    allowed.mkdir()
    secret = tmp_path / "secret"
    secret.mkdir()
    link = allowed / "innocent"
    try:
        os.symlink(secret, link, target_is_directory=True)
    except OSError:
        pytest.skip("cannot create symlinks on this system")

    with pytest.raises(PathNotAllowedError):
        validate_repository_path(str(link), allowed_roots=[allowed])
