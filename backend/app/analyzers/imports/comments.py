"""Comment stripping that keeps line numbers.

Comments are replaced by spaces, newlines are kept, so offsets in the stripped
text map to the same lines as in the original. String literals are matched and
kept, so ``"//"`` inside a string is not treated as a comment.
"""

from __future__ import annotations

import re

_STRINGS = r"""
    "(?:\\.|[^"\\\n])*"?           # double-quoted, ends at newline if unterminated
  | '(?:\\.|[^'\\\n])*'?           # single-quoted / char literal
  | `(?:\\.|[^`\\])*`?             # template / raw string, may span lines
"""
_BLOCK_COMMENT = r"/\*.*?(?:\*/|\Z)"

_C_STYLE = re.compile(rf"{_STRINGS} | //[^\n]* | {_BLOCK_COMMENT}", re.S | re.X)
_C_STYLE_AND_HASH = re.compile(rf"{_STRINGS} | //[^\n]* | \#[^\n]* | {_BLOCK_COMMENT}", re.S | re.X)
_BLOCK_ONLY = re.compile(rf"{_STRINGS} | {_BLOCK_COMMENT}", re.S | re.X)
_HTML = re.compile(r"<!--.*?(?:-->|\Z)", re.S)
_NOT_NEWLINE = re.compile(r"[^\n]")


def _blank_comments(match: re.Match[str]) -> str:
    token = match.group(0)
    if token[0] in "\"'`":
        return token
    return _NOT_NEWLINE.sub(" ", token)


def strip_c_style_comments(text: str) -> str:
    """Remove ``//`` and ``/* */`` comments (C, C++, Java, JS/TS, C#, Go, Rust, Swift, Kotlin)."""
    return _C_STYLE.sub(_blank_comments, text)


def strip_c_style_and_hash_comments(text: str) -> str:
    """Remove ``//``, ``#`` and ``/* */`` comments (PHP)."""
    return _C_STYLE_AND_HASH.sub(_blank_comments, text)


def strip_block_comments(text: str) -> str:
    """Remove ``/* */`` comments only (CSS, where ``//`` appears inside ``url(...)``)."""
    return _BLOCK_ONLY.sub(_blank_comments, text)


def strip_html_comments(text: str) -> str:
    return _HTML.sub(lambda m: _NOT_NEWLINE.sub(" ", m.group(0)), text)
