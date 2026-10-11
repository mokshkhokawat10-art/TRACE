"""Import extraction, dispatched by language name.

Extractors only read source text. They never resolve, load or execute anything.
To support a new language, write an ``Extractor`` and register it in
``_EXTRACTORS`` under the language's registry name.
"""

from __future__ import annotations

from app.analyzers.imports.base import ExtractedImport, Extractor
from app.analyzers.imports.c_family import extract_c_includes
from app.analyzers.imports.javascript import extract_javascript_imports
from app.analyzers.imports.jvm import extract_java_imports, extract_kotlin_imports, extract_scala_imports
from app.analyzers.imports.python import extract_python_imports
from app.analyzers.imports.scripting import extract_php_imports, extract_ruby_imports, extract_shell_imports
from app.analyzers.imports.systems import (
    extract_csharp_imports,
    extract_go_imports,
    extract_rust_imports,
    extract_swift_imports,
)
from app.analyzers.imports.web import extract_css_imports, extract_html_references

_EXTRACTORS: dict[str, Extractor] = {
    "Python": extract_python_imports,
    "JavaScript": extract_javascript_imports,
    "TypeScript": extract_javascript_imports,
    "Vue": extract_javascript_imports,
    "Svelte": extract_javascript_imports,
    "C": extract_c_includes,
    "C++": extract_c_includes,
    "Objective-C": extract_c_includes,
    "Java": extract_java_imports,
    "Kotlin": extract_kotlin_imports,
    "Scala": extract_scala_imports,
    "C#": extract_csharp_imports,
    "Go": extract_go_imports,
    "Rust": extract_rust_imports,
    "Swift": extract_swift_imports,
    "PHP": extract_php_imports,
    "Ruby": extract_ruby_imports,
    "Shell": extract_shell_imports,
    "HTML": extract_html_references,
    "CSS": extract_css_imports,
    "SCSS": extract_css_imports,
    "Sass": extract_css_imports,
    "Less": extract_css_imports,
}


def supports_imports(language: str) -> bool:
    return language in _EXTRACTORS


def extract_imports(language: str, text: str) -> list[ExtractedImport]:
    """Extract imports from ``text``. Returns an empty list for unsupported languages."""
    extractor = _EXTRACTORS.get(language)
    return extractor(text) if extractor else []


__all__ = ["ExtractedImport", "Extractor", "extract_imports", "supports_imports"]
