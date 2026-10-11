"""Basic secret redaction for everything TRACE sends to a model.

Repository text (source excerpts, matching lines, signatures) and the question pass through a
``Redactor`` before they reach a provider. It replaces the *value* of obvious secrets with
``[REDACTED]`` and keeps the rest of the line, and it never adds or removes lines, so line
numbers stay valid. It catches:

* private key blocks (``-----BEGIN ... PRIVATE KEY-----`` to the matching END line), also when an
  excerpt starts inside one (``redact_lines(..., in_private_key=True)``);
* well-known token formats: Anthropic/OpenAI ``sk-`` keys, GitHub, AWS access key ids, Slack,
  Google API keys, Stripe, JWTs, ``Bearer`` tokens, and passwords in URLs (``scheme://user:pw@``);
* long base64 runs with mixed case and digits (key material, opaque tokens);
* quoted values assigned to secret-looking names (``password = "..."``, ``"api_key": "..."``);
* unquoted values of upper-case secret variables (``API_KEY=...``, ``export GITHUB_TOKEN=...``)
  and ``secret_name: value`` lines (YAML, INI).

It is a safety net, not a guarantee: a secret in an unusual shape can pass. It errs towards
over-redaction (a variable name assigned to ``SECRET_KEY`` may be hidden too).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence

REDACTED = "[REDACTED]"
REDACTED_KEY_LINE = "[REDACTED PRIVATE KEY]"
MAX_SCANNED_LINE_CHARS = 2_000  # longer lines are cut (bounds regex work on minified files)

PEM_BEGIN = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
PEM_END = re.compile(r"-----END [A-Z0-9 ]*PRIVATE KEY-----")

_TOKENS = tuple(re.compile(pattern) for pattern in (
    r"\bsk-ant-[A-Za-z0-9_\-]{8,}",
    r"\bsk-(?:proj-|live-|test-)?[A-Za-z0-9_\-]{20,}",
    r"\bgh[pousr]_[A-Za-z0-9]{20,}",
    r"\bgithub_pat_[A-Za-z0-9_]{20,}",
    r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
    r"\bxox[abprs]-[A-Za-z0-9\-]{10,}",
    r"\bAIza[0-9A-Za-z_\-]{35}",
    r"\b[rs]k_(?:live|test)_[0-9A-Za-z]{10,}",
    r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}",
    r"(?i)\bbearer\s+[A-Za-z0-9\-._~+/]{16,}=*",
    # 40+ base64 characters with upper case, lower case and digits: key material or an opaque token.
    # Only tried where a run starts, so the lookaheads stay linear.
    r"(?<![A-Za-z0-9+/])(?=[A-Za-z0-9+/]*[0-9])(?=[A-Za-z0-9+/]*[a-z])(?=[A-Za-z0-9+/]*[A-Z])"
    r"[A-Za-z0-9+/]{40,}={0,2}(?![A-Za-z0-9+/=])",
))
_URL_PASSWORD = re.compile(r"(?i)\b([a-z][a-z0-9+.\-]*://[^/\s:@]+:)([^/\s@]+)(@)")

_NAME = (r"[A-Za-z0-9_.\-]*(?:api[_\-]?key|apikey|secret|passw(?:or)?d|pwd|token|access[_\-]?key|"
         r"private[_\-]?key|client[_\-]?secret|credentials?|auth[_\-]?key)[A-Za-z0-9_.\-]*")
# name ["']  [: annotation]  =|:|=>|:=  "value"
_QUOTED = re.compile(
    rf"(?i)(\b{_NAME}[\"']?\s*(?::\s*[\w\[\]., |]+?\s*)?(?:=|:=|=>|:)\s*)([\"'])([^\"'\r\n]{{3,}})(\2)"
)
_UPPER_NAME = (r"[A-Z0-9_]*(?:API_?KEY|SECRET|PASSWORD|PASSWD|TOKEN|ACCESS_KEY|PRIVATE_KEY|CREDENTIALS?|"
               r"AUTH_KEY)[A-Z0-9_]*")
# API_KEY=value, unquoted (quoted values are handled above; values made of digits only are kept)
_UNQUOTED = re.compile(rf"(\b{_UPPER_NAME}\s*[=:]\s*)([A-Za-z0-9_\-+/=~]{{3,}})(?=\s|$|[#,;])")
# secret_name: value   alone on a line (YAML, INI). A value with dots, brackets or parentheses is
# code (password_hash = hashlib.sha256(...)), not a literal, and is left alone.
_KEY_VALUE_LINE = re.compile(rf"(?i)^(\s*{_NAME}\s*[:=]\s*)([A-Za-z0-9_\-+/=~!@$%^&*]{{3,}})\s*$")
_NOT_SECRETS = frozenset({"str", "int", "bool", "bytes", "float", "none", "true", "false", "null", "dict", "list"})


def inside_private_key(lines: Sequence[str], index: int) -> bool:
    """Whether line ``index`` (0-based) lies inside a private key block that begins above it."""
    for position in range(index - 1, -1, -1):
        line = lines[position]
        if "-----" not in line:
            continue
        if PEM_END.search(line):
            return False
        if PEM_BEGIN.search(line):
            return True
    return False


class Redactor:
    """Redacts text and counts the secrets it replaced. One instance per answer."""

    def __init__(self) -> None:
        self.count = 0

    def redact(self, text: str) -> str:
        """Redact a piece of text (one or more lines). Line breaks are kept as they are."""
        if not text:
            return text
        pieces = text.splitlines(keepends=True)
        bodies = [piece.rstrip("\r\n") for piece in pieces]
        redacted = self.redact_lines(bodies)
        return "".join(body + piece[len(original):] for body, piece, original in zip(redacted, pieces, bodies))

    def redact_lines(self, lines: Sequence[str], *, in_private_key: bool = False) -> list[str]:
        """Redact consecutive lines (without line breaks). ``in_private_key``: the first line is inside a
        private key block that started earlier (see ``inside_private_key``)."""
        in_key = in_private_key
        out: list[str] = []
        for line in lines:
            if in_key:
                out.append(REDACTED_KEY_LINE)
                in_key = PEM_END.search(line) is None
            elif PEM_BEGIN.search(line):
                self.count += 1
                out.append(REDACTED_KEY_LINE)
                in_key = PEM_END.search(line) is None  # a one-line key ends where it begins
            else:
                # A longer line is cut: text that was not scanned is never passed on.
                out.append(self._redact_line(line[:MAX_SCANNED_LINE_CHARS]))
        return out

    def _redact_line(self, line: str) -> str:
        for pattern in _TOKENS:
            line = self._sub(pattern, lambda match: REDACTED, line)
        line = self._sub(_URL_PASSWORD, lambda match: match.group(1) + REDACTED + match.group(3), line)
        line = self._sub(_QUOTED, lambda match: match.group(1) + match.group(2) + REDACTED + match.group(4), line)
        line = self._sub(_UNQUOTED, self._value, line)
        return self._sub(_KEY_VALUE_LINE, self._value, line)

    @staticmethod
    def _value(match: re.Match[str]) -> str:
        value = match.group(2)
        if value.isdigit() or value.lower() in _NOT_SECRETS:
            return match.group(0)
        return match.group(1) + REDACTED

    def _sub(self, pattern: re.Pattern[str], replace: Callable[[re.Match[str]], str], line: str) -> str:
        def apply(match: re.Match[str]) -> str:
            if REDACTED in match.group(0):
                return match.group(0)
            replaced = replace(match)
            self.count += replaced != match.group(0)
            return replaced

        return pattern.sub(apply, line)
