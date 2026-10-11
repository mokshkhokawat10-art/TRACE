"""Per-file analysis: read, classify, count lines, extract imports and symbols.

Each file is read and decoded once; the import extractor and the structural
analyzer both work on that text (Python files are also parsed only once).
"""

from __future__ import annotations

import errno
import logging
from dataclasses import dataclass

from app.analyzers.imports import ExtractedImport, extract_imports
from app.analyzers.languages import Language, LanguageRegistry, file_extension
from app.analyzers.scanner import DiscoveredFile
from app.analyzers.symbols import StructureAnalyzer, StructureResult
from app.analyzers.symbols.base import UNSUPPORTED
from app.core.logging import get_logger, log_event
from app.models.analysis import SkippedEntry
from app.models.enums import SkipReason
from app.utils.encoding import decode_text, looks_binary
from app.utils.fs import NotARegularFileError, read_file_head
from app.utils.text import count_lines, first_line

logger = get_logger("file_analyzer")


@dataclass(frozen=True)
class AnalyzedFile:
    rel_path: str
    name: str
    extension: str
    language: Language
    size_bytes: int
    lines: int
    encoding: str
    imports: tuple[ExtractedImport, ...]
    structure: StructureResult = UNSUPPORTED


class FileAnalyzer:
    def __init__(
        self,
        registry: LanguageRegistry,
        *,
        max_file_size_bytes: int,
        structure_analyzer: StructureAnalyzer | None = None,
    ) -> None:
        self._registry = registry
        self._max_file_size = max_file_size_bytes
        self._structure = structure_analyzer

    def analyze(self, file: DiscoveredFile) -> AnalyzedFile | SkippedEntry:
        try:
            data = read_file_head(file.abs_path, self._max_file_size + 1)
        except NotARegularFileError:
            return self._skip(file, SkipReason.SPECIAL_FILE)
        except PermissionError:
            return self._skip(file, SkipReason.PERMISSION_DENIED)
        except OSError as exc:
            if exc.errno == errno.ELOOP:  # O_NOFOLLOW refused a symlink
                return self._skip(file, SkipReason.SYMLINK)
            return self._skip(file, SkipReason.READ_ERROR, detail=type(exc).__name__)

        if len(data) > self._max_file_size:  # the file grew after it was scanned
            return self._skip(file, SkipReason.TOO_LARGE, detail=f"more than {self._max_file_size} bytes")
        if looks_binary(data):
            return self._skip(file, SkipReason.BINARY, detail="content")

        decoded = decode_text(data)
        language = self._registry.detect(file.name, first_line(decoded.text))
        return AnalyzedFile(
            rel_path=file.rel_path,
            name=file.name,
            extension=file_extension(file.name),
            language=language,
            size_bytes=len(data),
            lines=count_lines(decoded.text),
            encoding=decoded.encoding,
            imports=self._extract_imports(file, language, decoded.text),
            structure=self._structure.analyze(language.name, decoded.text, file.rel_path) if self._structure else UNSUPPORTED,
        )

    @staticmethod
    def _extract_imports(file: DiscoveredFile, language: Language, text: str) -> tuple[ExtractedImport, ...]:
        try:
            return tuple(extract_imports(language.name, text))
        except Exception as exc:  # noqa: BLE001 - one malformed file must not abort the whole analysis
            # Log only the exception type: messages can quote source text.
            log_event(
                logger,
                logging.WARNING,
                "import_extraction_failed",
                file_path=file.rel_path,
                language=language.name,
                error_type=type(exc).__name__,
            )
            return ()

    @staticmethod
    def _skip(file: DiscoveredFile, reason: SkipReason, *, detail: str | None = None) -> SkippedEntry:
        log_event(logger, logging.DEBUG, "entry_skipped", entry_path=file.rel_path, reason=reason.value, detail=detail)
        return SkippedEntry(path=file.rel_path, reason=reason, detail=detail)
