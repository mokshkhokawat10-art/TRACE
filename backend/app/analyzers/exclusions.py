"""Configurable rules for deciding what the scanner skips.

The defaults cover dependency, build, cache and version-control directories,
plus binary formats. Extend them with settings (``TRACE_EXTRA_IGNORED_DIRS`` /
``TRACE_EXTRA_IGNORED_PATTERNS``) or per request (``exclude``); see
``ExclusionRules.extended``.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from fnmatch import fnmatchcase

DEFAULT_IGNORED_DIRS: frozenset[str] = frozenset(
    {
        # Version control
        ".git", ".hg", ".svn",
        # Dependencies and virtual environments
        "node_modules", "bower_components", "jspm_packages", ".venv", "venv", "env",
        # Build output
        "dist", "build", "target", "bin", "obj", "out-tsc", ".gradle", ".dart_tool",
        # Framework and tool caches
        "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox", ".nox", ".eggs",
        ".next", ".nuxt", ".svelte-kit", ".turbo", ".parcel-cache", ".angular", ".cache",
        # Coverage output
        "coverage", "htmlcov", ".nyc_output",
        # Editors and IDEs
        ".idea", ".vscode", ".vs",
    }
)

DEFAULT_IGNORED_DIR_PATTERNS: tuple[str, ...] = ("*.egg-info",)

DEFAULT_IGNORED_FILE_PATTERNS: tuple[str, ...] = (
    # Minified bundles and source maps
    "*.min.js", "*.min.css", "*.map",
    # Lock files: large, generated, and not hand-written code
    "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock",
    "Pipfile.lock", "Cargo.lock", "composer.lock", "Gemfile.lock", "go.sum", "*.lock",
    # Logs and OS metadata
    "*.log", ".DS_Store", "Thumbs.db", "desktop.ini",
)

# Extension -> binary category. These files are never opened.
BINARY_EXTENSIONS: dict[str, str] = {
    **dict.fromkeys(
        (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".icns", ".webp", ".tif", ".tiff",
         ".psd", ".heic", ".heif", ".avif", ".raw", ".cr2", ".nef"),
        "image",
    ),
    **dict.fromkeys(
        (".mp4", ".m4v", ".mov", ".avi", ".mkv", ".webm", ".wmv", ".flv", ".mpg", ".mpeg", ".3gp"),
        "video",
    ),
    **dict.fromkeys(
        (".mp3", ".wav", ".flac", ".ogg", ".oga", ".aac", ".m4a", ".wma", ".opus", ".aiff", ".mid", ".midi"),
        "audio",
    ),
    **dict.fromkeys(
        (".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".lz", ".lzma", ".zst", ".7z", ".rar",
         ".jar", ".war", ".ear", ".whl", ".egg", ".nupkg", ".apk", ".aab", ".ipa", ".deb",
         ".rpm", ".dmg", ".iso", ".cab"),
        "archive",
    ),
    **dict.fromkeys(
        (".exe", ".dll", ".so", ".dylib", ".bin", ".o", ".obj", ".a", ".lib", ".pyc", ".pyo",
         ".pyd", ".class", ".wasm", ".msi", ".sys", ".elf", ".ko", ".pdb", ".ilk", ".lockb"),
        "executable",
    ),
    **dict.fromkeys((".ttf", ".otf", ".woff", ".woff2", ".eot"), "font"),
    **dict.fromkeys(
        (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods", ".odp", ".rtf"),
        "document",
    ),
    **dict.fromkeys(
        (".db", ".sqlite", ".sqlite3", ".mdb", ".accdb", ".pkl", ".pickle", ".npy", ".npz",
         ".h5", ".hdf5", ".parquet", ".feather", ".onnx", ".pt", ".pth", ".ckpt",
         ".safetensors", ".tflite", ".pb"),
        "data",
    ),
}


@dataclass(frozen=True)
class ExclusionRules:
    """Name- and path-based exclusion rules.

    Directory names are compared case-insensitively. Patterns are shell globs
    (``fnmatch``). A pattern containing ``/`` is matched against the
    repository-relative POSIX path; any other pattern is matched against the
    entry name.
    """

    ignored_dirs: frozenset[str] = DEFAULT_IGNORED_DIRS
    ignored_dir_patterns: tuple[str, ...] = DEFAULT_IGNORED_DIR_PATTERNS
    ignored_file_patterns: tuple[str, ...] = DEFAULT_IGNORED_FILE_PATTERNS
    binary_extensions: dict[str, str] = field(default_factory=lambda: dict(BINARY_EXTENSIONS))

    def __post_init__(self) -> None:
        object.__setattr__(self, "ignored_dirs", frozenset(name.casefold() for name in self.ignored_dirs))

    def extended(
        self,
        *,
        dirs: Iterable[str] = (),
        patterns: Iterable[str] = (),
    ) -> ExclusionRules:
        """Return new rules with extra directory names and glob patterns.

        Each extra pattern applies to both files and directories.
        """
        extra_patterns = tuple(_normalise_pattern(p) for p in patterns if p.strip())
        return ExclusionRules(
            ignored_dirs=self.ignored_dirs | {d.strip() for d in dirs if d.strip()},
            ignored_dir_patterns=self.ignored_dir_patterns + extra_patterns,
            ignored_file_patterns=self.ignored_file_patterns + extra_patterns,
            binary_extensions=self.binary_extensions,
        )

    def is_ignored_dir(self, name: str, rel_path: str) -> bool:
        if name.casefold() in self.ignored_dirs:
            return True
        return _matches_any(self.ignored_dir_patterns, name, rel_path)

    def is_ignored_file(self, name: str, rel_path: str) -> bool:
        return _matches_any(self.ignored_file_patterns, name, rel_path)

    def binary_category(self, extension: str) -> str | None:
        """Return the binary category for an extension (``'.png'`` -> ``'image'``), if any."""
        return self.binary_extensions.get(extension.lower())


def _normalise_pattern(pattern: str) -> str:
    return pattern.strip().replace("\\", "/").strip("/")


def _matches_any(patterns: tuple[str, ...], name: str, rel_path: str) -> bool:
    folded_name = name.casefold()
    folded_path = rel_path.casefold()
    for pattern in patterns:
        folded = pattern.casefold()
        target = folded_path if "/" in folded else folded_name
        if fnmatchcase(target, folded):
            return True
    return False
