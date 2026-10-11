"""Deterministic, explainable match classification and ranking.

Each candidate gets exactly one match type: the best one that applies. Every match type has a
fixed score (no machine learning, no fuzzy distances), so a ranking can always be explained by
reading this table. Ties are broken by case-exactness, then shorter names, then source position.

| match_type                         | score | exact | meaning                                      |
|------------------------------------|-------|-------|----------------------------------------------|
| exact_qualified_name / exact_path  | 1.00  | yes   | the whole qualified name / path, same case   |
| exact_name                         | 0.95  | yes   | the name, same case                          |
| qualified_name_suffix / path_suffix| 0.90  | yes   | ends with ``.text`` / ``/text``              |
| exact_*_ignore_case                | 0.85  | yes   | qualified name / path, ignoring case         |
| exact_name_ignore_case             | 0.80  | yes   | name, ignoring case                          |
| exact_stem                         | 0.75  | yes   | file name without its extension              |
| prefix                             | 0.70  | no    | the name starts with the text                |
| component                          | 0.65  | no    | a whole dotted/path component or word        |
| qualified_name_prefix / path_prefix| 0.60  | no    | the qualified name / path starts with it     |
| substring                          | 0.50  | no    | the name contains the text                   |
| qualified_name_substring / path_substring | 0.40 | no | the qualified name / path contains it   |

Partial matches ignore case unless the query asks for case-sensitive matching.
"""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass

from app.models.enums import NodeType
from app.models.graph import GraphNode

SCORES: dict[str, float] = {
    "exact_qualified_name": 1.0,
    "exact_path": 1.0,
    "exact_name": 0.95,
    "qualified_name_suffix": 0.9,
    "path_suffix": 0.9,
    "exact_qualified_name_ignore_case": 0.85,
    "exact_path_ignore_case": 0.85,
    "exact_name_ignore_case": 0.8,
    "exact_stem": 0.75,
    "prefix": 0.7,
    "component": 0.65,
    "qualified_name_prefix": 0.6,
    "path_prefix": 0.6,
    "substring": 0.5,
    "qualified_name_substring": 0.4,
    "path_substring": 0.4,
}
EXACT_SCORE = SCORES["exact_stem"]  # matches scoring at least this are exact lookups (FIND_*)

_REASONS: dict[str, str] = {
    "exact_qualified_name": "qualified name is {text!r}",
    "exact_path": "path is {text!r}",
    "exact_name": "name is {text!r}",
    "qualified_name_suffix": "qualified name ends with {text!r}",
    "path_suffix": "path ends with {text!r}",
    "exact_qualified_name_ignore_case": "qualified name is {text!r}, ignoring case",
    "exact_path_ignore_case": "path is {text!r}, ignoring case",
    "exact_name_ignore_case": "name is {text!r}, ignoring case",
    "exact_stem": "file name without extension is {text!r}",
    "prefix": "name starts with {text!r}",
    "component": "{text!r} is a whole part of the qualified name or a word of the name",
    "qualified_name_prefix": "qualified name starts with {text!r}",
    "path_prefix": "path starts with {text!r}",
    "substring": "name contains {text!r}",
    "qualified_name_substring": "qualified name contains {text!r}",
    "path_substring": "path contains {text!r}",
}

# Words of an identifier: AuthService -> auth, service; HTTPServer -> http, server; auth_routes -> auth, routes.
_WORDS = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+")
_STRUCTURE_TYPES = frozenset({NodeType.REPOSITORY, NodeType.DIRECTORY, NodeType.FILE})


@dataclass(frozen=True)
class Match:
    match_type: str
    matched_field: str
    case_exact: bool = True

    @property
    def score(self) -> float:
        return SCORES[self.match_type]

    @property
    def exact(self) -> bool:
        return self.score >= EXACT_SCORE

    def reason(self, text: str) -> str:
        return _REASONS[self.match_type].format(text=text)


def words(name: str) -> list[str]:
    return [word.casefold() for word in _WORDS.findall(name)]


def normalize_path_text(text: str) -> str:
    """Path queries use forward slashes and are relative to the repository root."""
    text = text.replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text.strip("/") or text


def classify(node: GraphNode, text: str, *, case_sensitive: bool = False, exact_only: bool = False) -> Match | None:
    """The best match of ``text`` against a node, or None."""
    if node.node_type in _STRUCTURE_TYPES:
        return _classify_path(node, normalize_path_text(text), case_sensitive, exact_only)
    return _classify_symbol(node, text, case_sensitive, exact_only)


def _classify_symbol(node: GraphNode, text: str, case_sensitive: bool, exact_only: bool) -> Match | None:
    name, qualified = node.name, node.qualified_name
    if qualified == text:
        return Match("exact_qualified_name", "qualified_name")
    if name == text:
        return Match("exact_name", "name")
    fold = _identity if case_sensitive else str.casefold
    needle, folded_name, folded_qualified = fold(text), fold(name), fold(qualified)
    if "." in needle and folded_qualified.endswith("." + needle):
        return Match("qualified_name_suffix", "qualified_name", qualified.endswith("." + text))
    if not case_sensitive:
        if folded_qualified == needle:
            return Match("exact_qualified_name_ignore_case", "qualified_name", False)
        if folded_name == needle:
            return Match("exact_name_ignore_case", "name", False)
    if exact_only:
        return None
    if folded_name.startswith(needle):
        return Match("prefix", "name", name.startswith(text))
    components = qualified.split(".")[:-1]
    if needle in (fold(part) for part in components) or (not case_sensitive and needle in words(name)):
        return Match("component", "qualified_name", text in components or text in _WORDS.findall(name))
    if folded_qualified.startswith(needle):
        return Match("qualified_name_prefix", "qualified_name", qualified.startswith(text))
    if needle in folded_name:
        return Match("substring", "name", text in name)
    if needle in folded_qualified:
        return Match("qualified_name_substring", "qualified_name", text in qualified)
    return None


def _classify_path(node: GraphNode, text: str, case_sensitive: bool, exact_only: bool) -> Match | None:
    """Files, directories and the repository: ``qualified_name`` is the path, ``name`` the last segment."""
    path, name = node.qualified_name, node.name
    if path == text:
        return Match("exact_path", "path")
    if name == text:
        return Match("exact_name", "name")
    fold = _identity if case_sensitive else str.casefold
    needle, folded_path, folded_name = fold(text), fold(path), fold(name)
    if "/" in needle and folded_path.endswith("/" + needle):
        return Match("path_suffix", "path", path.endswith("/" + text))
    if not case_sensitive:
        if folded_path == needle:
            return Match("exact_path_ignore_case", "path", False)
        if folded_name == needle:
            return Match("exact_name_ignore_case", "name", False)
    stem = posixpath.splitext(name)[0] if node.node_type is NodeType.FILE else name
    if stem != name and fold(stem) == needle:
        return Match("exact_stem", "name", stem == text)
    if exact_only:
        return None
    if folded_name.startswith(needle):
        return Match("prefix", "name", name.startswith(text))
    directories = path.split("/")[:-1]
    if needle in (fold(part) for part in directories) or (not case_sensitive and needle in words(stem)):
        return Match("component", "path", text in directories or text in _WORDS.findall(stem))
    if folded_path.startswith(needle):
        return Match("path_prefix", "path", path.startswith(text))
    if needle in folded_name:
        return Match("substring", "name", text in name)
    if needle in folded_path:
        return Match("path_substring", "path", text in path)
    return None


def rank_key(node: GraphNode, match: Match) -> tuple[float, bool, int, str, int, str, str]:
    """Best first: higher score, case-exact, shorter name, then source position."""
    return (-match.score, not match.case_exact, len(node.name), node.file_path or node.qualified_name,
            node.start_line or 0, node.qualified_name, node.id)


def position_key(node: GraphNode) -> tuple[str, int, int, str, str]:
    """Source order: file, line, column."""
    return (node.file_path or node.qualified_name, node.start_line or 0, node.start_column or 0,
            node.qualified_name, node.id)


def _identity(value: str) -> str:
    return value
