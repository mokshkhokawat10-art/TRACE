"""Deterministic node and edge ids.

No random values: the same repository analyzed twice yields the same ids.
File and directory ids depend only on the repository-relative path, so they
survive moving the repository; the repository id depends on its absolute path.
Symbol nodes keep their Phase 2 ids (``symbol_<hash>``).
"""

from __future__ import annotations

import hashlib
import os

from app.models.enums import EdgeType, TargetResolution


def _digest(*parts: str) -> str:
    material = "\x00".join(parts).encode("utf-8")
    return hashlib.sha1(material, usedforsecurity=False).hexdigest()[:16]


def repository_id(absolute_path: str) -> str:
    # normcase: on Windows, C:\Repo and c:\repo are the same directory.
    return f"repo_{_digest('repository', os.path.normcase(absolute_path))}"


def directory_id(path: str) -> str:
    return f"dir_{_digest('directory', path)}"


def file_id(path: str) -> str:
    return f"file_{_digest('file', path)}"


def edge_id(
    relationship: EdgeType,
    source_id: str,
    target_id: str | None,
    resolution: TargetResolution = TargetResolution.INTERNAL,
    target_name: str | None = None,
) -> str:
    """One id per (type, source, target). Unresolved targets are told apart by their name."""
    target = target_id if target_id is not None else f"{resolution.value}:{target_name or ''}"
    return f"edge_{_digest(relationship.value, source_id, target)}"
