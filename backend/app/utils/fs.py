"""Read-only filesystem helpers."""

from __future__ import annotations

import os
import stat
from pathlib import Path

# Windows reparse tags that redirect elsewhere: symlinks, junctions (mount points) and
# app-execution aliases. Other reparse points, such as OneDrive placeholders, are normal files.
_WINDOWS_LINK_TAGS = frozenset(
    {stat.IO_REPARSE_TAG_SYMLINK, stat.IO_REPARSE_TAG_MOUNT_POINT, stat.IO_REPARSE_TAG_APPEXECLINK}
)

_READ_FLAGS = (
    os.O_RDONLY
    | getattr(os, "O_BINARY", 0)  # Windows: no newline translation
    | getattr(os, "O_NOFOLLOW", 0)  # POSIX: refuse a symlink swapped in after the scan
    | getattr(os, "O_NONBLOCK", 0)  # POSIX: never block on a FIFO swapped in after the scan
)


class NotARegularFileError(OSError):
    """The path stopped being a regular file between scanning and reading."""


def is_link(entry: os.DirEntry[str], entry_stat: os.stat_result) -> bool:
    """True for symlinks and, on Windows, junctions. Python < 3.12 does not report junctions as links."""
    if entry.is_symlink():
        return True
    return getattr(entry_stat, "st_reparse_tag", 0) in _WINDOWS_LINK_TAGS


def is_link_stat(path_stat: os.stat_result) -> bool:
    """``is_link`` for an ``os.lstat`` result: symlinks and, on Windows, junctions and other links."""
    return stat.S_ISLNK(path_stat.st_mode) or getattr(path_stat, "st_reparse_tag", 0) in _WINDOWS_LINK_TAGS


def read_file_head(path: Path, limit: int) -> bytes:
    """Read at most ``limit`` bytes of a regular file. The file is opened read-only and never executed."""
    fd = os.open(path, _READ_FLAGS)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise NotARegularFileError(f"Not a regular file: {path}")
        with os.fdopen(fd, "rb", closefd=True) as handle:
            fd = -1  # ownership moved to the file object
            return handle.read(limit)
    finally:
        if fd != -1:
            os.close(fd)
