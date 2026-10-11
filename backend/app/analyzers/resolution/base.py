"""Shared types for import resolvers."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

from app.analyzers.imports.base import ExtractedImport
from app.models.enums import ImportResolution


@dataclass(frozen=True)
class Resolution:
    status: ImportResolution
    paths: tuple[str, ...] = ()

    @classmethod
    def internal(cls, paths: Iterable[str] = ()) -> Resolution:
        return cls(ImportResolution.INTERNAL, tuple(dict.fromkeys(paths)))


EXTERNAL = Resolution(ImportResolution.EXTERNAL)
UNRESOLVED = Resolution(ImportResolution.UNRESOLVED)


class Resolver(Protocol):
    def resolve(self, importer: str, imported: ExtractedImport) -> Resolution:
        """Resolve one import of the repository file ``importer``."""
        ...
