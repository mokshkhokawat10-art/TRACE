"""Make assistant Markdown safe to render: Markdown yes, executable HTML no.

Answers may contain Markdown (code spans, lists, fenced code blocks). A client renders them, so
TRACE neutralizes what could execute in a browser, whatever the model (or a prompt injection in
repository text) wrote:

* raw HTML tags, comments and declarations outside code are escaped (``<script>`` shows as text);
* links and images keep only ``http``, ``https`` and ``mailto`` URLs or relative ones;
  ``javascript:``, ``data:``, ``vbscript:``, ``file:`` and other schemes are replaced by ``#``.

Code spans and fenced code blocks are left as they are: Markdown renders them as text. Clients
should still render with raw HTML disabled.
"""

from __future__ import annotations

import re

_FENCED = re.compile(r"(?:^|\n)[ \t]{0,3}(`{3,}|~{3,})[^\n]*\n.*?(?:\n[ \t]{0,3}\1[ \t]*(?=\n|$)|\Z)", re.DOTALL)
_CODE_SPAN = re.compile(r"(`+)(?!`).+?(?<!`)\1(?!`)", re.DOTALL)
_TAG = re.compile(r"<(?=[A-Za-z/!?])")
_LINK = re.compile(r"(!?\[[^\]\n]*\]\()\s*(<?)([^)\s>]*)(>?)")
_SCHEME = re.compile(r"^\s*([A-Za-z][A-Za-z0-9+.\-]*):")
_ALLOWED_SCHEMES = frozenset({"http", "https", "mailto"})


def sanitize_markdown(text: str) -> str:
    out: list[str] = []
    position = 0
    for block in _FENCED.finditer(text):
        out.append(_sanitize_prose(text[position:block.start()]))
        out.append(block.group(0))
        position = block.end()
    out.append(_sanitize_prose(text[position:]))
    return "".join(out)


def _sanitize_prose(text: str) -> str:
    out: list[str] = []
    position = 0
    for span in _CODE_SPAN.finditer(text):
        out.append(_sanitize_plain(text[position:span.start()]))
        out.append(span.group(0))
        position = span.end()
    out.append(_sanitize_plain(text[position:]))
    return "".join(out)


def _sanitize_plain(text: str) -> str:
    text = _TAG.sub("&lt;", text)
    return _LINK.sub(_safe_link, text)


def _safe_link(match: re.Match[str]) -> str:
    """Keep relative URLs and http/https/mailto ones; anything else becomes '#'."""
    scheme = _SCHEME.match(match.group(3))
    if scheme is None or scheme.group(1).lower() in _ALLOWED_SCHEMES:
        return match.group(0)
    return match.group(1) + "#"
