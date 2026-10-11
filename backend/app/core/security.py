"""Validation of user-supplied repository paths.

TRACE only reads. This module decides which directories it may read, before
the scanner touches the filesystem.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path, PurePath

from app.core.exceptions import (
    InvalidPathError,
    NotADirectoryPathError,
    PathAccessDeniedError,
    PathNotAllowedError,
    PathNotFoundError,
)

MAX_PATH_LENGTH = 4096

# Device and network namespaces. "\\?\" and "\\.\" can reach raw devices on
# Windows; "\\server\share" makes the OS authenticate to a remote host.
_UNC_PREFIXES = ("\\\\", "//")


def validate_repository_path(
    raw_path: str,
    *,
    allowed_roots: Iterable[Path] = (),
    allow_unc_paths: bool = False,
) -> Path:
    """Check ``raw_path`` and return it as a resolved directory path.

    Rules:
    * the path must be a non-empty absolute path without control characters;
    * ``..`` segments are rejected outright rather than silently normalised;
    * UNC/device paths are rejected unless explicitly enabled;
    * the target must exist, be a readable directory and not be a filesystem root;
    * if ``allowed_roots`` is non-empty, the resolved target must lie inside one of them.
      The check runs after symlinks are resolved, so a link cannot escape the roots.
    """
    candidate = (raw_path or "").strip()
    if not candidate:
        raise InvalidPathError("Path must not be empty.")
    if len(candidate) > MAX_PATH_LENGTH:
        raise InvalidPathError(f"Path exceeds the maximum length of {MAX_PATH_LENGTH} characters.")
    if any(ord(ch) < 32 for ch in candidate):
        raise InvalidPathError("Path contains control characters.")

    if candidate.startswith(_UNC_PREFIXES) and not allow_unc_paths:
        raise InvalidPathError("UNC, network and device paths are not allowed.")

    path = Path(candidate)
    if not path.is_absolute():
        raise InvalidPathError("Path must be absolute (for example C:/Projects/app or /home/me/app).")
    if ".." in PurePath(candidate).parts:
        raise InvalidPathError("Path must not contain '..' segments.")

    try:
        resolved = path.resolve(strict=True)
    except FileNotFoundError:
        raise PathNotFoundError(f"Path does not exist: {candidate}") from None
    except PermissionError:
        raise PathAccessDeniedError(f"Permission denied while resolving path: {candidate}") from None
    except (OSError, RuntimeError) as exc:  # RuntimeError: symlink loop on older Pythons
        raise InvalidPathError(f"Path could not be resolved: {candidate} ({type(exc).__name__})") from None

    # resolve() may have followed a link to a network share.
    if str(resolved).startswith(_UNC_PREFIXES) and not allow_unc_paths:
        raise InvalidPathError("Path resolves to a UNC, network or device location.")

    if not resolved.is_dir():
        raise NotADirectoryPathError(f"Path is not a directory: {candidate}")
    if resolved.parent == resolved:
        raise InvalidPathError("Refusing to analyze a filesystem root; point TRACE at a project directory.")

    roots = [_resolve_root(root) for root in allowed_roots]
    if roots and not any(_is_within(resolved, root) for root in roots):
        raise PathNotAllowedError("Path is outside the directories TRACE is allowed to analyze.")

    if not os.access(resolved, os.R_OK | os.X_OK):
        raise PathAccessDeniedError(f"Directory is not readable: {candidate}")
    try:
        with os.scandir(resolved):
            pass
    except PermissionError:
        raise PathAccessDeniedError(f"Directory is not readable: {candidate}") from None
    except OSError as exc:
        raise InvalidPathError(f"Directory could not be opened: {candidate} ({type(exc).__name__})") from None

    return resolved


def _resolve_root(root: Path) -> Path:
    try:
        return root.resolve(strict=False)
    except OSError:
        return root.absolute()


def _is_within(path: Path, root: Path) -> bool:
    if os.name == "nt":  # Windows paths are case-insensitive.
        return Path(os.path.normcase(path)).is_relative_to(Path(os.path.normcase(root)))
    return path.is_relative_to(root)
