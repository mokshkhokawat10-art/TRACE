"""HTML and stylesheet reference extraction."""

from __future__ import annotations

import re

from app.analyzers.imports.base import ExtractedImport, by_line
from app.analyzers.imports.comments import strip_block_comments, strip_html_comments
from app.models.enums import ImportKind
from app.utils.text import LineIndex

_SCRIPT_SRC = re.compile(r"""<script\b[^>]*?\bsrc\s*=\s*(['"])(?P<url>[^'"]+)\1""", re.I)
_LINK_TAG = re.compile(r"<link\b[^>]*>", re.I)
_REL_STYLESHEET = re.compile(r"""\brel\s*=\s*(['"]?)[^'">]*\bstylesheet\b""", re.I)
_HREF = re.compile(r"""\bhref\s*=\s*(['"])(?P<url>[^'"]+)\1""", re.I)

_CSS_IMPORT = re.compile(
    r"""^[ \t]*@(?:import|use|forward)[ \t]+(?:url\([ \t]*)?(['"]?)(?P<url>[^'")\s;]+)\1""",
    re.M | re.I,
)

_TEMPLATE_MARKERS = ("{{", "{%", "<%", "${", "<?")


def _is_static_reference(url: str) -> bool:
    return bool(url) and not url.startswith(("data:", "#", "javascript:")) and not any(
        marker in url for marker in _TEMPLATE_MARKERS
    )


def is_relative_reference(url: str) -> bool:
    return not url.startswith(("/", "http://", "https://")) and ":" not in url


def extract_html_references(text: str) -> list[ExtractedImport]:
    code = strip_html_comments(text)
    lines = LineIndex(code)
    found: list[tuple[str, int]] = [(m.group("url"), m.start("url")) for m in _SCRIPT_SRC.finditer(code)]
    for tag in _LINK_TAG.finditer(code):
        markup = tag.group(0)
        href = _HREF.search(markup)
        if href and _REL_STYLESHEET.search(markup):
            found.append((href.group("url"), tag.start() + href.start("url")))
    return by_line(
        [
            ExtractedImport(url.strip(), ImportKind.REFERENCE, lines.line_of(offset), is_relative=is_relative_reference(url))
            for url, offset in found
            if _is_static_reference(url.strip())
        ]
    )


def extract_css_imports(text: str) -> list[ExtractedImport]:
    code = strip_block_comments(text)
    lines = LineIndex(code)
    return [
        ExtractedImport(url, ImportKind.REFERENCE, lines.line_of(match.start()), is_relative=is_relative_reference(url))
        for match in _CSS_IMPORT.finditer(code)
        if _is_static_reference(url := match.group("url").strip())
    ]
