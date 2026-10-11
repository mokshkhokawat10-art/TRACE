from __future__ import annotations

import pytest

from app.analyzers.languages import (
    UNKNOWN_LANGUAGE_NAME,
    Language,
    LanguageRegistry,
    default_registry,
    file_extension,
    parse_shebang,
)
from app.models.enums import LanguageCategory


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("main.py", "Python"),
        ("app.js", "JavaScript"),
        ("component.jsx", "JavaScript"),
        ("server.ts", "TypeScript"),
        ("view.tsx", "TypeScript"),
        ("App.java", "Java"),
        ("util.c", "C"),
        ("util.h", "C"),
        ("engine.cpp", "C++"),
        ("engine.hpp", "C++"),
        ("Program.cs", "C#"),
        ("main.go", "Go"),
        ("lib.rs", "Rust"),
        ("index.php", "PHP"),
        ("app.rb", "Ruby"),
        ("View.swift", "Swift"),
        ("Main.kt", "Kotlin"),
        ("index.html", "HTML"),
        ("site.css", "CSS"),
        ("schema.sql", "SQL"),
        ("deploy.sh", "Shell"),
    ],
)
def test_detects_required_languages_by_extension(filename: str, expected: str) -> None:
    assert default_registry().detect(filename).name == expected


def test_extension_matching_is_case_insensitive() -> None:
    assert default_registry().detect("SCRIPT.PY").name == "Python"


@pytest.mark.parametrize("filename", ["notes.xyz", "LICENSE", "archive.unknownext"])
def test_unknown_files_report_unknown(filename: str) -> None:
    language = default_registry().detect(filename)
    assert language.name == UNKNOWN_LANGUAGE_NAME == "Unknown"
    assert language.is_source is False


@pytest.mark.parametrize(
    ("filename", "expected"),
    [("Dockerfile", "Dockerfile"), ("Makefile", "Makefile"), ("CMakeLists.txt", "CMake"), ("Gemfile", "Ruby")],
)
def test_detects_languages_by_filename(filename: str, expected: str) -> None:
    assert default_registry().detect(filename).name == expected


@pytest.mark.parametrize(
    ("first_line", "expected"),
    [
        ("#!/usr/bin/env python3", "Python"),
        ("#!/usr/bin/python3.11", "Python"),
        ("#!/bin/bash", "Shell"),
        ("#!/usr/bin/env -S node --no-warnings", "JavaScript"),
        ("#!/usr/bin/env ruby", "Ruby"),
        ("echo hi", "Unknown"),
    ],
)
def test_shebang_detection_for_extensionless_files(first_line: str, expected: str) -> None:
    assert default_registry().detect("run", first_line).name == expected


def test_extension_takes_precedence_over_shebang() -> None:
    assert default_registry().detect("notes.txt", "#!/usr/bin/env python").name == "Text"


def test_parse_shebang_strips_versions() -> None:
    assert parse_shebang("#!/usr/bin/env python3") == "python"
    assert parse_shebang("not a shebang") is None


@pytest.mark.parametrize(
    ("filename", "expected"),
    [("main.py", ".py"), ("archive.tar.gz", ".gz"), (".gitignore", ""), ("Makefile", ""), ("trailing.", ""), ("A.PY", ".py")],
)
def test_file_extension(filename: str, expected: str) -> None:
    assert file_extension(filename) == expected


@pytest.mark.parametrize(
    ("filename", "is_source"),
    [("a.py", True), ("a.html", True), ("a.css", True), ("a.sql", True), ("a.md", False), ("a.json", False), ("Dockerfile", False)],
)
def test_source_classification(filename: str, is_source: bool) -> None:
    assert default_registry().detect(filename).is_source is is_source


def test_registry_rejects_duplicate_extensions() -> None:
    with pytest.raises(ValueError, match="Duplicate extension"):
        LanguageRegistry(
            (
                Language("One", LanguageCategory.PROGRAMMING, (".x",)),
                Language("Two", LanguageCategory.PROGRAMMING, (".x",)),
            )
        )
