from __future__ import annotations

import pytest

from app.analyzers.exclusions import ExclusionRules

SPEC_IGNORED_DIRS = [
    ".git", "node_modules", "__pycache__", ".venv", "venv", "env", "dist", "build", "target",
    "bin", "obj", "coverage", ".next", ".cache", ".idea", ".vscode",
]


@pytest.mark.parametrize("name", SPEC_IGNORED_DIRS)
def test_default_ignored_directories(name: str) -> None:
    assert ExclusionRules().is_ignored_dir(name, f"some/{name}")


def test_directory_names_are_case_insensitive() -> None:
    assert ExclusionRules().is_ignored_dir("Node_Modules", "Node_Modules")


@pytest.mark.parametrize("name", ["src", "app", "lib", "tests", ".github", "environment"])
def test_regular_directories_are_not_ignored(name: str) -> None:
    assert not ExclusionRules().is_ignored_dir(name, name)


def test_directory_glob_patterns() -> None:
    assert ExclusionRules().is_ignored_dir("trace.egg-info", "trace.egg-info")


@pytest.mark.parametrize("name", ["package-lock.json", "yarn.lock", "app.min.js", "bundle.js.map", "debug.log"])
def test_generated_files_are_ignored(name: str) -> None:
    assert ExclusionRules().is_ignored_file(name, name)


def test_source_files_are_not_ignored() -> None:
    assert not ExclusionRules().is_ignored_file("main.py", "src/main.py")


@pytest.mark.parametrize(
    ("extension", "category"),
    [(".png", "image"), (".JPG", "image"), (".mp4", "video"), (".mp3", "audio"), (".zip", "archive"),
     (".exe", "executable"), (".dll", "executable"), (".pyc", "executable"), (".woff2", "font"),
     (".pdf", "document"), (".sqlite", "data"), (".py", None), ("", None)],
)
def test_binary_extension_categories(extension: str, category: str | None) -> None:
    assert ExclusionRules().binary_category(extension) == category


def test_rules_can_be_extended_with_names_and_patterns() -> None:
    rules = ExclusionRules().extended(dirs=["generated"], patterns=["*.snap", "docs/build_output"])

    assert rules.is_ignored_dir("generated", "src/generated")
    assert rules.is_ignored_file("view.snap", "tests/view.snap")
    assert rules.is_ignored_dir("build_output", "docs/build_output")
    # A pattern containing "/" only matches that path, not every entry with the same name.
    assert not rules.is_ignored_dir("build_output", "other/build_output")
    # Defaults still apply.
    assert rules.is_ignored_dir("node_modules", "node_modules")


def test_extending_does_not_mutate_the_original_rules() -> None:
    base = ExclusionRules()
    base.extended(dirs=["generated"])
    assert not base.is_ignored_dir("generated", "generated")
